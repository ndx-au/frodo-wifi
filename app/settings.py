"""Shared configuration for the recovery timer."""
import json
from pathlib import Path

CONFIG = Path("/etc/frodo-wifi/config.json")
SYS_NET = Path("/sys/class/net")

_C_ESCAPES = {
    "\\": b"\\",
    '"': b'"',
    "'": b"'",
    "?": b"?",
    "a": b"\a",
    "b": b"\b",
    "e": b"\x1b",
    "f": b"\f",
    "n": b"\n",
    "r": b"\r",
    "t": b"\t",
    "v": b"\v",
}
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")
_OCT_DIGITS = frozenset("01234567")


def decode_ssid(text):
    """Decode wpa_cli C-escaped SSID text (printf_encode) into a UTF-8 string."""
    if "\\" not in text:
        return text
    out = bytearray()
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch != "\\" or i + 1 >= n:
            out.extend(ch.encode("utf-8"))
            i += 1
            continue
        nxt = text[i + 1]
        if nxt in _C_ESCAPES:
            out.extend(_C_ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            end = i + 2
            while end < min(i + 4, n) and text[end] in _HEX_DIGITS:
                end += 1
            if end > i + 2:
                out.append(int(text[i + 2:end], 16))
                i = end
            else:
                out.extend(b"\\x")
                i += 2
        elif nxt in _OCT_DIGITS:
            end = i + 2
            while end < min(i + 4, n) and text[end] in _OCT_DIGITS and int(text[i + 1:end + 1], 8) <= 255:
                end += 1
            out.append(int(text[i + 1:end], 8))
            i = end
        else:
            out.extend(b"\\")
            out.extend(nxt.encode("utf-8"))
            i += 2
    return bytes(out).decode("utf-8", errors="replace")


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
