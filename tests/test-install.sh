#!/bin/sh
set -eu
repo=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
export DESTDIR="$scratch/root" FRODO_WIFI_RELEASE_DIR="$scratch/assets"
mkdir "$scratch/bin"
for cmd in systemctl curl; do
    # shellcheck disable=SC2016
    printf '#!/bin/sh\necho %s >> "$DESTDIR.unexpected"\nexit 90\n' "$cmd" > "$scratch/bin/$cmd"
    chmod +x "$scratch/bin/$cmd"
done
export PATH="$scratch/bin:$PATH"
"$repo/scripts/build-release.sh" v0.1.0-rc.1 "$FRODO_WIFI_RELEASE_DIR"
for doc in LICENSE README.md CHANGELOG.md; do
    tar -xzOf "$FRODO_WIFI_RELEASE_DIR/frodo-wifi-v0.1.0-rc.1.tar.gz" "$doc" > "$scratch/doc"
    cmp "$repo/$doc" "$scratch/doc"
done
if sh "$repo/install.sh" --enable; then exit 1; fi
if sh "$repo/install.sh" --install-deps; then exit 1; fi
if sh "$repo/install.sh" --unknown; then exit 1; fi
test ! -e "$DESTDIR"
install_release() {
    (cd "$scratch" && sh < "$repo/install.sh")
}
install_release
install_release
lib=$DESTDIR/usr/local/lib/frodo-wifi
bin=$DESTDIR/usr/local/bin/frodo-wifi
units=$DESTDIR/etc/systemd/system
for name in frodo-wifi frodo-wifi-add recover settings.py; do
    cmp "$repo/app/$name" "$lib/$name"
done
for name in frodo-wifi frodo-wifi-add recover check-backend; do test -x "$lib/$name"; done
test "$(readlink "$bin")" = /usr/local/lib/frodo-wifi/frodo-wifi
"$DESTDIR$(readlink "$bin")" --help >/dev/null
for unit in service timer; do
    cmp "$repo/systemd/frodo-wifi-recovery.$unit" "$units/frodo-wifi-recovery.$unit"
done
test ! -e "$units/timers.target.wants"
# Exercise the installed preflight with a synthetic interface and command outputs.
python3 -I - "$lib" <<'PYTEST'
from pathlib import Path
import runpy
import subprocess
import sys
from unittest.mock import patch

probe = runpy.run_path(str(Path(sys.argv[1]) / "check-backend"))["check"]
for states, pong, passes in [
    ("inactive\ninactive", "PONG", True),
    ("inactive\nfailed", "PONG", True),
    ("active\ninactive", "PONG", False),
    ("inactive\nactive", "PONG", False),
    ("inactive", "PONG", False),
    ("", "PONG", False),
    ("inactive\ninactive", "FAIL", False),
]:
    with patch.dict(probe.__globals__, load=lambda: {"interface": "test0"}), \
         patch("shutil.which", return_value="/fake/tool"), \
         patch.object(subprocess, "check_output", side_effect=[states, pong]):
        try:
            probe()
        except SystemExit:
            assert not passes, (states, pong)
        else:
            assert passes, (states, pong)
PYTEST
rm "$bin"
echo preserve > "$bin"
if install_release; then exit 1; fi
test "$(cat "$bin")" = preserve
export DESTDIR="$scratch/rejected"
printf damage >> "$FRODO_WIFI_RELEASE_DIR/frodo-wifi-v0.1.0-rc.1.tar.gz"
if install_release; then exit 1; fi
test ! -e "$DESTDIR"
test ! -e "$scratch/root.unexpected"
test ! -e "$scratch/rejected.unexpected"
echo 'Offline staged install passed'
