#!/usr/bin/python3 -IB
"""Read-only, local preflight for a fresh frodo-wifi installation."""
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys

SEARCH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
TOOLS = ("cat", "cp", "install", "ln", "mkdir", "mktemp", "mv", "readlink", "rm",
         "sha256sum", "tar", "curl", "systemctl", "journalctl", "ip", "wpa_cli",
         "wpa_supplicant", "whiptail")
TIMER = "frodo-wifi-recovery.timer"
UNITS = ("NetworkManager.service", "iwd.service", "frodo-network-retry.timer", TIMER)
DESTINATIONS = ("/usr/local/bin/frodo-wifi", "/usr/local/lib/frodo-wifi",
                "/etc/systemd/system/frodo-wifi-recovery.service",
                "/etc/systemd/system/" + TIMER)


def path_state(path):
    """Inspect ancestors too, since the installer would follow a symlink there."""
    path = Path(path)
    try:
        for parent in reversed(path.parents):
            mode = parent.lstat().st_mode
            if not stat.S_ISDIR(mode):
                return "unsafe-parent"
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unknown"
    if stat.S_ISLNK(mode):
        return "symlink"
    return "directory" if stat.S_ISDIR(mode) else "present"


MAX_CONFIG_BYTES = 65536
INTERFACE_NAME = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,14}")


def read_config(config_path):
    try:
        mode = config_path.lstat().st_mode
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(mode):
        raise ValueError("unsafe config file")
    fd = os.open(config_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CONFIG_BYTES:
            raise ValueError("unsafe config file")
        raw = stream.read(MAX_CONFIG_BYTES + 1)
    if len(raw) > MAX_CONFIG_BYTES:
        raise ValueError("oversized config file")
    return json.loads(raw)


def selected(config_path, net):
    config = read_config(config_path)
    if not isinstance(config, dict):
        raise ValueError()
    for key in ("interface", "ethernet"):
        name = config.get(key)
        if name is not None and (not isinstance(name, str) or
                                 (name and not INTERFACE_NAME.fullmatch(name))):
            raise ValueError()
    grace = config.get("grace_seconds", 30)
    if (type(grace) is not int or grace < 0 or not isinstance(config.get("preferred_ssid", ""), str)
            or not Path(config.get("runtime_dir", "/run/frodo-wifi")).is_absolute()):
        raise ValueError()
    def wireless(p):
        return (p / "wireless").is_dir() or (p / "phy80211").exists()
    name = config.get("interface")
    if name:
        return (name if wireless(net / name) else None), False, False
    names = [p.name for p in sorted(net.iterdir()) if wireless(p)]
    if names and not INTERFACE_NAME.fullmatch(names[0]):
        raise ValueError("unsupported interface name")
    return (names[0] if names else None), True, len(names) > 1


def ping(interface):
    # Linux autobinds an abstract local reply socket. No temporary socket file.
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2)
            sock.bind("")
            sock.connect("/run/wpa_supplicant/" + interface)
            sock.send(b"PING")
            return "pong" if sock.recv(64).strip() == b"PONG" else "unexpected"
    except PermissionError:
        return "permission-denied"
    except socket.timeout:
        return "timeout"
    except (FileNotFoundError, ConnectionRefusedError):
        return "unavailable"
    except OSError:
        return "unknown"


def unit_state(unit):
    try:
        proc = subprocess.run(["systemctl", "--system", "show", "-p", "ActiveState",
                               "--value", unit], capture_output=True, timeout=3,
                              env={"PATH": SEARCH, "LC_ALL": "C"}, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    value = proc.stdout.strip()
    if proc.returncode == 0 and value in (b"active", b"inactive", b"failed", b"activating",
                                          b"deactivating", b"reloading", b"maintenance"):
        return value.decode("ascii")
    return "unknown"


def timer_enablement(unit):
    try:
        proc = subprocess.run(["systemctl", "--system", "is-enabled", unit],
                              capture_output=True, timeout=3,
                              env={"PATH": SEARCH, "LC_ALL": "C"}, check=False)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    value = proc.stdout.strip()
    if proc.returncode == 4 and value == b"not-found":
        return "not-found"
    if proc.returncode == 0 and value in (b"enabled", b"enabled-runtime", b"static", b"indirect",
                                          b"alias", b"generated", b"transient"):
        return value.decode("ascii")
    if proc.returncode == 1 and value in (b"disabled", b"masked", b"masked-runtime",
                                          b"linked", b"linked-runtime"):
        return value.decode("ascii")
    return "unknown"


def ssh_route():
    """Ask the local routing table; never print the SSH peer address."""
    fields = (os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_CLIENT") or "").split()
    if not fields:
        return None
    try:
        peer = str(ipaddress.ip_address(fields[0]))
        proc = subprocess.run(["ip", "-j", "route", "get", peer], capture_output=True,
                              timeout=3, env={"PATH": SEARCH, "LC_ALL": "C"}, check=True)
        dev = json.loads(proc.stdout)[0]["dev"]
        return dev if isinstance(dev, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", dev) else None
    except (ValueError, IndexError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        return None


def collect(sudo_verified=False):
    try:
        distro = platform.freedesktop_os_release().get("ID", "")
    except (OSError, AttributeError):
        distro = ""
    evidence = {
        "linux": platform.system() == "Linux",
        "distribution": distro if re.fullmatch(r"[a-z0-9._-]{1,64}", distro) else None,
        "systemd_runtime": Path("/run/systemd/system").is_dir(),
        "root": os.geteuid() == 0,
        "sudo_verified_by_caller": sudo_verified,
        "ssh_context": any(os.environ.get(k) for k in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")),
        "ssh_route_interface": ssh_route(),
        "apt_get": bool(shutil.which("apt-get", path=SEARCH)),
        "tools": {cmd: bool(shutil.which(cmd, path=SEARCH)) for cmd in TOOLS},
        "python3": os.access("/usr/bin/python3", os.X_OK),
        "destinations": {path: path_state(path) for path in DESTINATIONS},
        "timer_enablement": {u: timer_enablement(u) for u in UNITS if u.endswith(".timer")},
        "units": {unit: unit_state(unit) for unit in UNITS},
    }
    try:
        interface, auto, ambiguous = selected(Path("/etc/frodo-wifi/config.json"), Path("/sys/class/net"))
        evidence.update(interface=interface, interface_auto=auto, interface_ambiguous=ambiguous)
        evidence["adapter"] = "selected" if interface else "absent"
        evidence["wpa_ping"] = ping(interface) if interface and not ambiguous else "unprobed"
    except (OSError, TypeError, ValueError):
        evidence.update(interface=None, interface_auto=None, interface_ambiguous=None, adapter="unknown", wpa_ping="unprobed")
    return evidence


def decide(e):
    blocked = []
    unknown = []
    for key in ("linux", "systemd_runtime", "python3"):
        if not e[key]:
            blocked.append(key + "-required")
    blocked.extend("missing-tool:" + cmd for cmd, available in e["tools"].items() if not available)
    if not e["root"] and not e["sudo_verified_by_caller"]:
        unknown.append("installer-privilege-unverified")
    if e["ssh_context"]:
        unknown.append("ssh-uses-selected-wifi" if e.get("interface") and e.get("ssh_route_interface") == e["interface"]
                       else "ssh-network-dependency-unverified")
    for unit, state in e["units"].items():
        if state == "unknown":
            unknown.append("unit-state-unknown:" + unit)
        elif state not in ("inactive", "failed"):
            blocked.append("unit-in-use:" + unit)
    for unit, state in e["timer_enablement"].items():
        if state in ("enabled", "enabled-runtime"):
            blocked.append("timer-" + state + ":" + unit)
        elif state.startswith("masked") and unit == TIMER:
            blocked.append("timer-masked:" + unit)
        elif state not in ("disabled", "not-found", "masked", "masked-runtime"):
            unknown.append("timer-activation-unverified:" + unit)
    for path, state in e["destinations"].items():
        if state == "unknown":
            unknown.append("destination-unknown:" + path)
        elif state != "absent":
            blocked.append("destination-conflict:" + path)
    if e["interface_ambiguous"]:
        unknown.append("wireless-selection-ambiguous")
    elif e["adapter"] == "absent":
        blocked.append("wireless-adapter-absent")
    elif e["adapter"] == "unknown":
        unknown.append("wireless-selection-unknown")
    elif e["wpa_ping"] != "pong":
        if e["wpa_ping"] in ("unknown", "timeout", "permission-denied"):
            unknown.append("wpa-control-unverified")
        else:
            blocked.append("wpa-control-unavailable")
    return {"verdict": "blocked" if blocked else "unknown" if unknown else "ready",
            "reasons": blocked + unknown, "evidence": e}


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--sudo-verified"]):
            raise ValueError("unsupported arguments")
        result = decide(collect(bool(sys.argv[1:])))
    except Exception:
        result = {"verdict": "unknown", "reasons": ["assessment-incomplete"], "evidence": {}}
    print(json.dumps(result, sort_keys=True))
    sys.exit({"ready": 0, "blocked": 1, "unknown": 2}[result["verdict"]])
