import configparser
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

UNIT_PATH = Path(__file__).resolve().parents[1] / "systemd" / "frodo-wifi-recovery.service"

REQUIRED_SERVICE_DIRECTIVES = {
    "NoNewPrivileges": "yes",
    "ProtectHome": "yes",
    "PrivateTmp": "yes",
    "ProtectSystem": "strict",
    "ReadWritePaths": "/run/frodo-wifi",
}


def verify_service_unit(unit_path: Path) -> None:
    """Validate required sandboxing directives in the [Service] section."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    read_files = parser.read(unit_path, encoding="utf-8")
    if not read_files:
        raise ValueError(f"Could not read unit file: {unit_path}")
    if "Service" not in parser:
        raise ValueError(f"Missing [Service] section in {unit_path}")
    service = parser["Service"]
    for key, expected in REQUIRED_SERVICE_DIRECTIVES.items():
        actual = service.get(key)
        if actual != expected:
            raise ValueError(
                f"{unit_path}: required directive {key}={expected} missing or mismatched (got {actual!r})"
            )


class SystemdUnitTests(unittest.TestCase):
    def test_recovery_service_hardening_directives(self):
        verify_service_unit(UNIT_PATH)

    def test_missing_protect_system_fails_directive_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_unit = Path(tmp) / "frodo-wifi-recovery.service"
            lines = [
                line
                for line in UNIT_PATH.read_text(encoding="utf-8").splitlines()
                if not line.startswith("ProtectSystem=")
            ]
            bad_unit.write_text("\n".join(lines) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ProtectSystem=strict"):
                verify_service_unit(bad_unit)

    def test_systemd_analyze_verify_syntax(self):
        analyzer = shutil.which("systemd-analyze")
        if not analyzer:
            self.skipTest("systemd-analyze not available")
        proc = subprocess.run(
            [analyzer, "verify", "--recursive-errors=no", str(UNIT_PATH)],
            text=True,
            capture_output=True,
            timeout=15,
        )
        # On a build host where /usr/local/lib/frodo-wifi is not installed, systemd-analyze
        # reports missing ExecCondition/ExecStart targets while still validating all unit syntax.
        # Ignore unrelated host unit notices (for example /usr/lib/systemd/system/* on CI runners).
        allowed_missing = (
            "/usr/local/lib/frodo-wifi/check-backend",
            "/usr/local/lib/frodo-wifi/recover",
        )
        unexpected = [
            line
            for line in (proc.stdout + "\n" + proc.stderr).splitlines()
            if UNIT_PATH.name in line
            and not (
                "is not executable: No such file or directory" in line
                and any(path in line for path in allowed_missing)
            )
        ]
        self.assertEqual(unexpected, [], "\n".join(unexpected))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--unit":
        try:
            verify_service_unit(Path(sys.argv[2]))
        except ValueError as exc:
            sys.exit(str(exc))
        print(f"OK: {sys.argv[2]} passed systemd hardening directive checks")
        sys.exit(0)
    unittest.main()
