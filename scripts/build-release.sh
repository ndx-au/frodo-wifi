#!/bin/sh
set -eu
umask 022
version=${1:-v0.1.0-rc.1}
case "$version" in v[0-9]*) ;; *) exit 2 ;; esac
case "$version" in *[!A-Za-z0-9._-]*) exit 2 ;; esac
out=${2:-dist}
root=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
mkdir -p "$out"
tmp=$(mktemp -d "$out/.build.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
mkdir -p "$tmp/tree/app" "$tmp/tree/systemd"
for name in frodo-wifi frodo-wifi-add recover settings.py; do
    mode=755
    [ "$name" != settings.py ] || mode=644
    install -m "$mode" "$root/app/$name" "$tmp/tree/app/$name"
done
install -m 755 "$root/scripts/check-backend" "$tmp/tree/app/check-backend"
for unit in service timer; do
    install -m 644 "$root/systemd/frodo-wifi-recovery.$unit" "$tmp/tree/systemd/"
done
install -m 644 "$root/LICENSE" "$root/README.md" "$root/CHANGELOG.md" "$tmp/tree/"
if [ -d "$root/docs" ]; then
    cp -R "$root/docs" "$tmp/tree/"
fi
install -m 755 "$root/install.sh" "$tmp/install.sh"
asset=frodo-wifi-$version.tar.gz
set -- app systemd LICENSE README.md CHANGELOG.md
[ ! -d "$tmp/tree/docs" ] || set -- "$@" docs
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$tmp/tree" -czf "$tmp/$asset" "$@"
(cd "$tmp" && sha256sum "$asset" > "$asset.sha256")
mv "$tmp/install.sh" "$tmp/$asset" "$tmp/$asset.sha256" "$out/"
