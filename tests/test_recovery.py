import json
import runpy
import socket
import subprocess
import tempfile
import threading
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
        self.ctrl_calls = []
        self.status = ""
        self.ping = "PONG"
        self.networks = "header\n0\tother\tany\n1\tpref\tany"
        self.scan = "header\naa\t2412\t-10\t[]\tother\nbb\t2412\t-70\t[]\tpref\ncc\t2412\t-40\t[]\tpref"
        self.bss = {}
        self.default_bss = "age=10"
        self.ctrl_dir = self.root / "wpa_ctrl"
        self.ctrl_dir.mkdir()
        self._start_mock_supplicant()
        self.configure()

    def _start_mock_supplicant(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.bind(str(self.ctrl_dir / "wifi0"))
        sock.settimeout(0.1)
        stop = threading.Event()

        def serve():
            while not stop.is_set():
                try:
                    data, addr = sock.recvfrom(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                self.ctrl_calls.append((addr, data))
                if data.startswith(b"BSS "):
                    radio = data[4:].decode("ascii", "replace").strip()
                    reply = self.bss.get(radio, self.default_bss)
                    if reply is None:
                        continue  # Simulate silent timeout for this BSSID
                    sock.sendto(reply.encode("utf-8"), addr)
                else:
                    sock.sendto(b"UNKNOWN COMMAND\n", addr)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()

        def cleanup():
            stop.set()
            thread.join(timeout=2)
            sock.close()

        self.addCleanup(cleanup)

    def configure(self, **kwargs):
        self.config.write_text(json.dumps(dict(runtime_dir=str(self.root / "run"), **kwargs)))

    def command(self, args):
        self.calls.append(tuple(args))
        if args[0] == "ip":
            if "address" in args:
                return '[{"addr_info":[{"scope":"global","local":"192.0.2.1"}]}]'
            return '[{"gateway":"192.0.2.2"}]'
        self.assertEqual(args[:3], ["wpa_cli", "-i", "wifi0"])
        self.assertNotEqual(args[3], "bss", "per-BSSID wpa_cli bss subprocess must not be spawned")
        return {"ping": self.ping, "status": self.status, "scan_results": self.scan,
                "list_networks": self.networks}.get(args[3], "OK")

    def tick(self, now, ctrl_dir=None):
        self.calls.clear()
        self.ctrl_calls.clear()
        with patch.dict(main.__globals__, run=self.command,
                        WPA_CTRL_DIR=self.ctrl_dir if ctrl_dir is None else ctrl_dir), \
             patch("time.monotonic", return_value=now):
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

    def test_single_control_socket_session_and_cleanup(self):
        self.configure(preferred_ssid="pref", grace_seconds=0)
        self.scan = (
            "header\n"
            "bb\t2412\t-70\t[]\tpref\n"
            "cc\t2412\t-45\t[]\tpref\n"
            "dd\t2412\t-35\t[]\tpref\n"
            "ee\t2412\t-55\t[]\tpref\n"
        )
        self.bss = {
            "bb": "bssid=bb\nage=10",
            "cc": "bssid=cc\nage=60",
            "dd": "bssid=dd\nage=5",
            "ee": "bssid=ee\nage=25",
        }
        calls = self.tick(100)
        self.assertIn(("bssid", "1", "dd"), calls)
        self.assertIn(("select_network", "1"), calls)
        self.assertFalse(any(c[0] == "bss" for c in calls))
        # All 4 BSS queries used a single bound client socket address in one session.
        self.assertEqual([cmd for _, cmd in self.ctrl_calls], [b"BSS bb", b"BSS cc", b"BSS dd", b"BSS ee"])
        addrs = {addr for addr, _ in self.ctrl_calls}
        self.assertEqual(len(addrs), 1)
        # Temporary client socket directory under runtime_dir was cleaned up.
        run_entries = {p.name for p in (self.root / "run").iterdir()}
        self.assertEqual(run_entries, {"lock", "state.json"})

        # Boundary check: age=60 is fresh and selected over weaker age=5 when dd is absent.
        self.scan = "header\nbb\t2412\t-70\t[]\tpref\ncc\t2412\t-45\t[]\tpref\n"
        (self.root / "run/state.json").unlink()
        calls = self.tick(200)
        self.assertIn(("bssid", "1", "cc"), calls)

    def test_known_bad_stale_missing_and_non_numeric_bss_age_excluded(self):
        self.configure(preferred_ssid="pref", grace_seconds=0)
        self.scan = (
            "header\n"
            "cc\t2412\t-20\t[]\tpref\n"
            "dd\t2412\t-30\t[]\tpref\n"
            "ee\t2412\t-35\t[]\tpref\n"
            "ff\t2412\t-38\t[]\tpref\n"
            "gg\t2412\t-39\t[]\tpref\n"
            "bb\t2412\t-70\t[]\tpref\n"
        )
        self.bss = {
            "cc": "bssid=cc\nage=61",
            "dd": "bssid=dd\nage=120",
            "ee": "bssid=ee\nlevel=-35",
            "ff": "bssid=ff\nage=unknown",
            "gg": "bssid=gg\nage=-1",
            "bb": "bssid=bb\nage=15",
        }
        calls = self.tick(100)
        self.assertIn(("bssid", "1", "bb"), calls)
        self.assertNotIn(("bssid", "1", "cc"), calls)
        self.assertNotIn(("bssid", "1", "dd"), calls)

        # Known-bad control when healthy on fallback: all preferred candidates stale -> no switch.
        self.status = "id=0\nbssid=aa\nwpa_state=COMPLETED"
        (self.net / "wifi0/carrier").write_text("1")
        self.scan = "header\naa\t2412\t-50\t[]\tother\ncc\t2412\t-20\t[]\tpref\ndd\t2412\t-30\t[]\tpref\n"
        (self.root / "run/state.json").unlink()
        calls = self.tick(200)
        self.assertFalse(any(c[0] == "select_network" for c in calls))

    def test_control_socket_unavailable_timeout_and_msg_trunc_safety(self):
        self.configure(preferred_ssid="pref", grace_seconds=0)
        statefile = self.root / "run/state.json"

        # 1. Missing control socket reports control-unavailable without crashing.
        missing_dir = self.root / "missing_ctrl"
        missing_dir.mkdir()
        self.tick(100, ctrl_dir=missing_dir)
        saved = json.loads(statefile.read_text())
        self.assertEqual(saved["mode"], "control-unavailable")
        self.assertEqual({p.name for p in (self.root / "run").iterdir()}, {"lock", "state.json"})

        # 2. Failed ping also preserves control-unavailable mode.
        statefile.unlink()
        self.ping = ""
        self.tick(100)
        self.assertEqual(json.loads(statefile.read_text())["mode"], "control-unavailable")
        self.ping = "PONG"

        # 3. Socket timeout on one BSSID skips it safely and picks fresh candidate.
        statefile.unlink()
        self.bss = {"cc": None, "bb": "bssid=bb\nage=10"}
        with patch.dict(main.__globals__, CTRL_TIMEOUT=0.05):
            calls = self.tick(100)
        self.assertIn(("bssid", "1", "bb"), calls)
        self.assertIn(("select_network", "1"), calls)

        # 4. MSG_TRUNC on one BSSID skips it safely and cleans up temp socket dir.
        statefile.unlink()
        self.bss = {"cc": "bssid=cc\nage=5", "bb": "bssid=bb\nage=10"}
        orig_request = settings.ControlSocket.request

        def trunc_cc(ctrl_self, cmd):
            if cmd == b"BSS cc":
                raise RuntimeError("Incomplete controller response.")
            return orig_request(ctrl_self, cmd)

        with patch.object(settings.ControlSocket, "request", trunc_cc):
            calls = self.tick(100)
        self.assertIn(("bssid", "1", "bb"), calls)
        self.assertEqual({p.name for p in (self.root / "run").iterdir()}, {"lock", "state.json"})

    def test_isolated_executable(self):
        # Copy the real entry point beside a fixture config with no adapter.
        entry = self.root / "recover"
        entry.write_bytes((APP / "recover").read_bytes())
        entry.chmod(0o755)
        (self.root / "settings.py").write_text(
            "import sys\ndef load():\n    assert sys.flags.isolated\n    return {'interface': None}\n")
        subprocess.run([entry], cwd="/", check=True)
