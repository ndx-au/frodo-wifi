#!/bin/sh
set -eu
umask 022
root=$(CDPATH='' cd "$(dirname "$0")/.." && pwd)
IFS= read -r default_version < "$root/VERSION"
version=${1:-$default_version}
case "$version" in v[0-9]*) ;; *) exit 2 ;; esac
case "$version" in *[!A-Za-z0-9._-]*) exit 2 ;; esac
out=${2:-dist}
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
printf '%s\n' "$version" > "$tmp/tree/VERSION"
chmod 644 "$tmp/tree/VERSION"
install -m 644 "$root/LICENSE" "$root/README.md" "$root/CHANGELOG.md" "$tmp/tree/"
if [ -d "$root/docs" ]; then
    cp -R "$root/docs" "$tmp/tree/"
fi
sed "s/^    default_version=.*/    default_version=$version/" "$root/install.sh" > "$tmp/install.sh"
grep -qx "    default_version=$version" "$tmp/install.sh"
chmod 755 "$tmp/install.sh"
asset=frodo-wifi-$version.tar.gz
set -- app systemd VERSION LICENSE README.md CHANGELOG.md
[ ! -d "$tmp/tree/docs" ] || set -- "$@" docs
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -C "$tmp/tree" -czf "$tmp/$asset" "$@"
(cd "$tmp" && sha256sum "$asset" > "$asset.sha256")
mv "$tmp/install.sh" "$tmp/$asset" "$tmp/$asset.sha256" "$out/"
