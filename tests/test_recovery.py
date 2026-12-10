import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "app"
main = runpy.run_path(str(APP / "recover"))["main"]
settings = main.__globals__["settings"]


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "config.json"
        self.net = self.root / "net"
        (self.net / "wifi0/wireless").mkdir(parents=True)
        for name, value in (("CONFIG", self.config), ("SYS_NET", self.net)):
            mock = patch.object(settings, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.calls = []
        self.status = ""
        self.networks = "header\n0\tother\tany\n1\tpref\tany"
        self.scan = "header\naa\t2412\t-10\t[]\tother\nbb\t2412\t-70\t[]\tpref\ncc\t2412\t-40\t[]\tpref"
        self.configure()

    def configure(self, **kwargs):
        self.config.write_text(json.dumps(dict(runtime_dir=str(self.root / "run"), **kwargs)))

    def command(self, args):
        self.calls.append(tuple(args))
        if args[0] == "ip":
            if "address" in args:
                return '[{"addr_info":[{"scope":"global","local":"192.0.2.1"}]}]'
            return '[{"gateway":"192.0.2.2"}]'
        self.assertEqual(args[:3], ["wpa_cli", "-i", "wifi0"])
        return {"ping": "PONG", "status": self.status, "scan_results": self.scan,
                "bss": "age=10", "list_networks": self.networks}.get(args[3], "OK")

    def tick(self, now):
        self.calls.clear()
        with patch.dict(main.__globals__, run=self.command), patch("time.monotonic", return_value=now):
            main()
        return [c[3:] for c in self.calls if c[0] == "wpa_cli"]

    def test_defaults(self):
        self.config.unlink()
        self.assertEqual(settings.load(), dict(interface="wifi0", ethernet=None, preferred_ssid="",
                                               grace_seconds=30, runtime_dir="/run/frodo-wifi"))

    def test_grace_ranking_retry_and_failed_radio(self):
        self.configure(preferred_ssid="pref")
        self.assertNotIn(("select_network", "1"), self.tick(100))
        self.assertIn(("bssid", "1", "cc"), self.tick(130))
        self.assertNotIn(("select_network", "1"), self.tick(174))
        self.assertIn(("bssid", "1", "bb"), self.tick(175))

    def test_sticky_and_ethernet(self):
        self.status = "id=0\nbssid=aa\nwpa_state=COMPLETED"
        (self.net / "wifi0/carrier").write_text("1")
        calls = self.tick(100)
        self.assertIn(("bssid", "0", "aa"), calls)
        self.assertNotIn(("scan",), calls)
        self.configure(ethernet="wired0", preferred_ssid="pref")
        (self.net / "wired0").mkdir()
        (self.net / "wired0/carrier").write_text("1")
        self.assertFalse(any(c[0] in ("bssid", "scan", "select_network") for c in self.tick(110)))

    def test_decode_escaped_ssids(self):
        self.assertEqual(settings.decode_ssid(r"Caf\xc3\xa9 Wi-Fi"), "Café Wi-Fi")
        self.assertEqual(settings.decode_ssid(r'My \"Wi\\Fi\"\t\n\r\e'), 'My "Wi\\Fi"\t\n\r\x1b')
        self.assertEqual(settings.decode_ssid(r"\303\251\040\400"), "é  0")
        self.assertEqual(settings.decode_ssid(r"bad\xff\xfeutf8"), "bad\ufffd\ufffdutf8")
        self.assertEqual(settings.decode_ssid(r"plain\xz\q\\"), "plain\\xz\\q\\")

    def test_non_ascii_escaped_ssid_matching_and_rejection(self):
        self.configure(preferred_ssid="Café Wi-Fi")
        self.networks = "header\n0\tother\tany\n1\tCaf\\xc3\\xa9 Wi-Fi\tany\n2\tMy \\\"Wi\\\\Fi\\\"\tany"
        self.scan = (
            "header\n"
            "aa\t2412\t-20\t[]\tother\n"
            "dd\t2412\t-50\t[]\tCaf\\xc3\\xa9 Wi-Fi\n"
            "ee\t2412\t-30\t[]\tMy \\\"Wi\\\\Fi\\\"\n"
        )
        self.tick(100)
        calls = self.tick(130)
        self.assertIn(("bssid", "1", "dd"), calls)
        self.assertIn(("select_network", "1"), calls)

        # Known-bad control: when healthy on another profile, mismatched SSIDs
        # (missing accent / different UTF-8 / escaped prefix) are never selected.
        self.status = "id=0\nbssid=aa\nwpa_state=COMPLETED"
        (self.net / "wifi0/carrier").write_text("1")
        self.networks = "header\n0\tother\tany\n1\tCaf\\xc3\\xa9 Wi-Fi\tany"
        self.scan = (
            "header\n"
            "aa\t2412\t-20\t[]\tother\n"
            "bb\t2412\t-25\t[]\tCafe Wi-Fi\n"
            "cc\t2412\t-30\t[]\tOther\\xc3\\xa9\n"
            "ff\t2412\t-30\t[]\tCaf\\xc3\\xa9 Wi-Fi 2\n"
        )
        calls = self.tick(200)
        self.assertFalse(any(c[0] == "select_network" for c in calls))

    def test_failed_until_pruning_and_reboot_monotonic_guard(self):
        self.configure(preferred_ssid="pref", grace_seconds=0)
        run_dir = self.root / "run"
        run_dir.mkdir(exist_ok=True)
        statefile = run_dir / "state.json"

        # 1. Expired failed_until entries are pruned on every tick while active same-boot entries stay.
        statefile.write_text(json.dumps({
            "monotonic_at": 1000,
            "loss_since": 950,
            "scan_at": 990,
            "failed_until": {"aa": 999, "bb": 1000, "cc": 1050, "bad": "nan"},
        }))
        self.status = "id=1\nbssid=cc\nwpa_state=COMPLETED"
        (self.net / "wifi0/carrier").write_text("1")
        self.tick(1000)
        saved = json.loads(statefile.read_text())
        self.assertEqual(saved["failed_until"], {"cc": 1050})

        # 2. Simulated reboot (saved_ts > now) clears stale monotonic timestamps and lockouts
        # so scans and radio selection recover instead of remaining locked out.
        self.status = ""
        statefile.write_text(json.dumps({
            "loss_since": 10000,
            "attempt_started": 10000,
            "scan_at": 10000,
            "failed_until": {"cc": 10090},
        }))
        calls = self.tick(10)
        self.assertIn(("scan",), calls)
        self.assertIn(("bssid", "1", "cc"), calls)
        self.assertIn(("select_network", "1"), calls)
        saved = json.loads(statefile.read_text())
        self.assertEqual(saved.get("failed_until", {}), {})
        self.assertEqual(saved["scan_at"], 10)

        # 3. Boot-id mismatch also resets stale monotonic state even if uptime > saved_ts.
        statefile.write_text(json.dumps({
            "boot_id": "prior-boot-uuid",
            "monotonic_at": 5,
            "scan_at": 5,
            "attempt_started": 5,
            "failed_until": {"cc": 95},
        }))
        calls = self.tick(50)
        self.assertIn(("scan",), calls)
        self.assertIn(("bssid", "1", "cc"), calls)
        self.assertIn(("select_network", "1"), calls)

        # 4. Known-bad control: on the same boot (no clock regression), an active unexpired
        # failed_until entry still skips the failed BSSID (cc skipped in favor of bb).
        self.configure(preferred_ssid="pref")
        statefile.unlink()
        self.tick(100)
        self.tick(130)
        calls = self.tick(175)
        self.assertIn(("bssid", "1", "bb"), calls)
        self.assertNotIn(("bssid", "1", "cc"), calls)

    def test_isolated_executable(self):
        # Copy the real entry point beside a fixture config with no adapter.
        entry = self.root / "recover"
        entry.write_bytes((APP / "recover").read_bytes())
        entry.chmod(0o755)
        (self.root / "settings.py").write_text(
            "import sys\ndef load():\n    assert sys.flags.isolated\n    return {'interface': None}\n")
        subprocess.run([entry], cwd="/", check=True)
