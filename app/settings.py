"""Shared configuration for the recovery timer."""
import json
from pathlib import Path

CONFIG = Path("/etc/frodo-wifi/config.json")
SYS_NET = Path("/sys/class/net")


def load():
    try:
        config = json.loads(CONFIG.read_text())
    except FileNotFoundError:
        config = {}
    if not isinstance(config, dict):
        raise ValueError("config.json must contain an object")
    result = dict(interface=None, ethernet=None, preferred_ssid="",
                  grace_seconds=30, runtime_dir="/run/frodo-wifi")
    result.update((key, config[key]) for key in result if key in config)
    if not result["interface"]:
        result["interface"] = next((p.name for p in sorted(SYS_NET.iterdir())
                                    if (p / "wireless").is_dir() or (p / "phy80211").exists()), None)
    for key in ("interface", "ethernet"):
        name = result[key]
        if name and (not isinstance(name, str) or "/" in name or name in (".", "..")):
            raise ValueError(f"invalid {key}")
    if type(result["grace_seconds"]) is not int or result["grace_seconds"] < 0:
        raise ValueError("grace_seconds must be a nonnegative integer")
    if not isinstance(result["preferred_ssid"], str) or not Path(result["runtime_dir"]).is_absolute():
        raise ValueError("expected preferred_ssid string and absolute runtime_dir")
    return result
