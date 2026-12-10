#!/bin/sh
set -eu
repo=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
IFS= read -r version < "$repo/VERSION"
grep -qx "    default_version=$version" "$repo/install.sh"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
mkdir "$scratch/bin" "$scratch/build1" "$scratch/build2"
for cmd in systemctl curl; do
    # shellcheck disable=SC2016
    printf '#!/bin/sh\necho %s >> "$DESTDIR.unexpected"\nexit 90\n' "$cmd" > "$scratch/bin/$cmd"
    chmod +x "$scratch/bin/$cmd"
done
export PATH="$scratch/bin:$PATH"
(cd "$scratch/build1" && "$repo/scripts/build-release.sh")
(cd "$scratch/build2" && "$repo/scripts/build-release.sh")
export FRODO_WIFI_RELEASE_DIR="$scratch/build1/dist"
asset="frodo-wifi-$version.tar.gz"
cmp "$scratch/build1/dist/$asset.sha256" "$scratch/build2/dist/$asset.sha256"
grep -qx "    default_version=$version" "$FRODO_WIFI_RELEASE_DIR/install.sh"
"$repo/scripts/build-release.sh" v9.9.9-test "$scratch/custom"
grep -qx "    default_version=v9.9.9-test" "$scratch/custom/install.sh"
for doc in VERSION LICENSE README.md CHANGELOG.md; do
    tar -xzOf "$FRODO_WIFI_RELEASE_DIR/$asset" "$doc" > "$scratch/doc"
    cmp "$repo/$doc" "$scratch/doc"
done
export DESTDIR="$scratch/root"
if sh "$repo/install.sh" --enable; then exit 1; fi
if sh "$repo/install.sh" --install-deps; then exit 1; fi
if sh "$repo/install.sh" --uninstall --enable; then exit 1; fi
if sh "$repo/install.sh" --uninstall --install-deps; then exit 1; fi
if sh "$repo/install.sh" --unknown; then exit 1; fi
test ! -e "$DESTDIR"
install_release() {
    (cd "$scratch" && sh < "$FRODO_WIFI_RELEASE_DIR/install.sh")
}
uninstall_release() {
    (cd "$scratch" && sh -s -- --uninstall < "$FRODO_WIFI_RELEASE_DIR/install.sh")
}
sh "$repo/install.sh"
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
mkdir -p "$DESTDIR/etc/frodo-wifi"
printf '{"interface":"wlan0"}\n' > "$DESTDIR/etc/frodo-wifi/config.json"
# Known-bad control: uninstall must refuse to remove an unrelated regular file or foreign symlink.
rm "$bin"
echo conflict > "$bin"
if uninstall_release; then exit 1; fi
test "$(cat "$bin")" = conflict
test -d "$lib"
test -f "$DESTDIR/etc/frodo-wifi/config.json"
rm "$bin"
ln -s /tmp/unrelated-frodo-wifi "$bin"
if uninstall_release; then exit 1; fi
test "$(readlink "$bin")" = /tmp/unrelated-frodo-wifi
# Restore expected symlink and verify clean + idempotent uninstall preserving config.json.
rm "$bin"
ln -s /usr/local/lib/frodo-wifi/frodo-wifi "$bin"
uninstall_release
test ! -e "$bin"
test ! -L "$bin"
test ! -e "$lib"
test ! -e "$units/frodo-wifi-recovery.service"
test ! -e "$units/frodo-wifi-recovery.timer"
test "$(cat "$DESTDIR/etc/frodo-wifi/config.json")" = '{"interface":"wlan0"}'
uninstall_release
# Verify install refuses to overwrite a conflicting bin entry and rejects damaged checksums.
install_release
rm "$bin"
echo preserve > "$bin"
if install_release; then exit 1; fi
test "$(cat "$bin")" = preserve
export DESTDIR="$scratch/rejected"
printf damage >> "$FRODO_WIFI_RELEASE_DIR/$asset"
if install_release; then exit 1; fi
test ! -e "$DESTDIR"
test ! -e "$scratch/root.unexpected"
test ! -e "$scratch/rejected.unexpected"
echo 'Offline staged install and uninstall passed'
