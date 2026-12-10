import json
import os
import tempfile
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).resolve().parents[1] / ".agents/skills/frodo-wifi-setup/scripts/assess.py"
api = runpy.run_path(str(SCRIPT))
collect = api["collect"]
decide = api["decide"]


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        ns = collect.__globals__
        self.addCleanup(patch.stopall)
        for target, value in (("platform.system", "Linux"), ("os.geteuid", 0),
                              ("os.access", True), ("shutil.which", "/usr/bin/tool"),
                              ("pathlib.Path.is_dir", True)):
            patch(target, return_value=value).start()
        patch.dict("os.environ", {}, clear=True).start()
        self.ping = Mock(return_value="pong")
        patch.dict(ns, selected=Mock(return_value=("wifi2", True, False)),
                   timer_enablement=Mock(return_value="not-found"), ping=self.ping,
                   unit_state=Mock(return_value="inactive"), path_state=Mock(return_value="absent")).start()

    def test_ready_and_selected_ping(self):
        self.assertEqual(decide(collect())["verdict"], "ready")
        self.ping.assert_called_once_with("wifi2")

    def test_uncertain_privilege_and_ssh_redaction(self):
        with patch("os.geteuid", return_value=1000), patch.dict("os.environ", SSH_CLIENT="private-address"):
            report = decide(collect())
        self.assertEqual(report["verdict"], "unknown")
        self.assertNotIn("private-address", json.dumps(report))

    def test_ssh_route_reports_device_without_peer(self):
        with patch.dict("os.environ", SSH_CONNECTION="192.0.2.1 123 192.0.2.2 22"), \
             patch("subprocess.run", return_value=Mock(stdout=b'[{"dev":"wifi2"}]')):
            report = decide(collect())
        self.assertIn("ssh-uses-selected-wifi", report["reasons"])
        self.assertNotIn("192.0.2.1", json.dumps(report))

    def test_conflicts(self):
        for unit in api["UNITS"]:
            evidence = collect()
            evidence["units"][unit] = "active"
            self.assertEqual(decide(evidence)["verdict"], "blocked", unit)
        for path in api["DESTINATIONS"]:
            evidence = collect()
            evidence["destinations"][path] = "symlink"
            self.assertEqual(decide(evidence)["verdict"], "blocked", path)

    def test_uncertain_and_missing(self):
        evidence = collect()
        evidence["units"][api["TIMER"]] = "unknown"
        self.assertEqual(decide(evidence)["verdict"], "unknown")
        evidence["tools"]["ip"] = False
        self.assertEqual(decide(evidence)["verdict"], "blocked")
        self.ping.return_value = "unknown"
        self.assertEqual(decide(collect())["verdict"], "unknown")

    def test_runtime_and_adapter_requirements(self):
        for key, value in (("linux", False), ("systemd_runtime", False), ("python3", False),
                           ("adapter", "absent"), ("wpa_ping", "unavailable")):
            with self.subTest(key=key):
                evidence = collect()
                evidence[key] = value
                self.assertEqual(decide(evidence)["verdict"], "blocked")

    def test_apt_is_optional_for_a_provisioned_host(self):
        evidence = collect()
        evidence["apt_get"] = False
        self.assertEqual(decide(evidence)["verdict"], "ready")

    def test_probe_failure_does_not_expose_command_output(self):
        raw = b"host-specific error with private details"
        with patch("subprocess.run", return_value=Mock(returncode=1, stdout=raw)):
            self.assertEqual(api["unit_state"]("iwd.service"), "unknown")

    def test_caller_verified_privilege(self):
        with patch("os.geteuid", return_value=1000):
            self.assertEqual(decide(collect())["verdict"], "unknown")
            self.assertEqual(decide(collect(sudo_verified=True))["verdict"], "ready")

    def test_ambiguous_is_unknown_and_skips_ping(self):
        with patch.dict(collect.__globals__, selected=Mock(return_value=("wifi0", True, True))):
            evidence = collect()
        self.assertEqual(evidence["interface"], "wifi0")
        self.assertTrue(evidence["interface_auto"])
        self.assertEqual(decide(evidence)["verdict"], "unknown")
        self.ping.assert_not_called()

    def test_enabled_but_inactive_blocks(self):
        for timer in collect()["timer_enablement"]:
            evidence = collect()
            evidence["timer_enablement"][timer] = "enabled"
            self.assertIn("timer-enabled:" + timer, decide(evidence)["reasons"])
            self.assertEqual(decide(evidence)["verdict"], "blocked")


class ConfigTests(unittest.TestCase):
    def test_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.json"
            for name in ("wifi1", "wifi0"):
                (root / name / "wireless").mkdir(parents=True)
            self.assertEqual(api["selected"](config, root), ("wifi0", True, True))
            config.write_text('{"interface":"wifi1"}')
            self.assertEqual(api["selected"](config, root), ("wifi1", False, False))

    def test_unsafe_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            os.mkfifo(config)
            with self.assertRaises(ValueError):
                api["read_config"](config)
            config.unlink()
            config.symlink_to("missing")
            with self.assertRaises(ValueError):
                api["read_config"](config)
            config.unlink()
            config.write_bytes(b" " * (api["MAX_CONFIG_BYTES"] + 1))
            with self.assertRaises(ValueError):
                api["read_config"](config)
