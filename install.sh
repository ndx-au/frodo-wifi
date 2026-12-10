#!/bin/sh
# Keep all side effects inside main so a truncated curl | sh cannot run a partial installer.
main() {
    set -eu
    enable=no
    deps=no
    uninstall=no
    for option in "$@"; do
        case "$option" in
            --enable) enable=yes ;;
            --install-deps) deps=yes ;;
            --uninstall) uninstall=yes ;;
            *) echo "Usage: sh install.sh [--install-deps] [--enable] [--uninstall]" >&2; exit 2 ;;
        esac
    done
    if [ "$uninstall" = yes ] && { [ "$enable" = yes ] || [ "$deps" = yes ]; }; then
        echo "--uninstall cannot be combined with --enable or --install-deps." >&2
        exit 2
    fi
    if [ -n "${DESTDIR:-}" ] && { [ "$enable" = yes ] || [ "$deps" = yes ]; }; then
        echo "--enable and --install-deps require a live installation." >&2
        exit 2
    fi
    root=${DESTDIR:-}
    case "$root" in ""|/*) ;; *) echo "DESTDIR must be absolute" >&2; exit 2 ;; esac
    lib=$root/usr/local/lib/frodo-wifi
    bin=$root/usr/local/bin/frodo-wifi
    units=$root/etc/systemd/system
    if [ -z "$root" ]; then
        [ "$(id -u)" = 0 ] || { echo "Run the installer with sudo sh, or set DESTDIR to stage it." >&2; exit 1; }
    fi
    if [ "$uninstall" = yes ]; then
        for cmd in readlink rm; do
            command -v "$cmd" >/dev/null || { echo "Missing installer prerequisite: $cmd" >&2; exit 1; }
        done
        if [ -e "$bin" ] || [ -L "$bin" ]; then
            target=$(readlink "$bin" 2>/dev/null || true)
            [ "$target" = /usr/local/lib/frodo-wifi/frodo-wifi ] || {
                echo "Existing command conflicts with $bin; refusing to remove it." >&2; exit 1;
            }
        fi
        if [ -z "$root" ] && command -v systemctl >/dev/null 2>&1; then
            systemctl disable --now frodo-wifi-recovery.timer >/dev/null 2>&1 || true
            systemctl stop frodo-wifi-recovery.service >/dev/null 2>&1 || true
        fi
        if [ -L "$bin" ]; then
            rm -f "$bin"
        fi
        rm -f "$units/frodo-wifi-recovery.timer" "$units/frodo-wifi-recovery.service"
        rm -rf "$lib"
        if [ -z "$root" ] && command -v systemctl >/dev/null 2>&1; then
            systemctl daemon-reload >/dev/null 2>&1 || true
        fi
        echo "Uninstalled frodo-wifi. Preserved configuration in $root/etc/frodo-wifi."
        exit 0
    fi
    if [ "$deps" = yes ]; then
        [ "$(id -u)" = 0 ] || { echo "Use sudo sh for package installation." >&2; exit 1; }
        command -v apt-get >/dev/null || { echo "--install-deps requires APT. Install dependencies with your package manager." >&2; exit 1; }
        apt-get update
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl python3 iproute2 wpasupplicant whiptail
    fi
    for cmd in cat cp install ln mkdir mktemp mv readlink rm sha256sum tar; do
        command -v "$cmd" >/dev/null || { echo "Missing installer prerequisite: $cmd" >&2; exit 1; }
    done
    if [ -z "${FRODO_WIFI_RELEASE_DIR:-}" ]; then
        command -v curl >/dev/null || { echo "Install curl to download the release." >&2; exit 1; }
    fi
    umask 022
    default_version=v0.1.0-rc.1
    version=$default_version
    if [ -f "$0" ] && [ "${0##*/}" = install.sh ]; then
        script_dir=$(CDPATH='' cd "$(dirname "$0")" 2>/dev/null && pwd || true)
        if [ -n "$script_dir" ] && [ -f "$script_dir/VERSION" ]; then
            IFS= read -r version < "$script_dir/VERSION"
        fi
    fi
    asset=frodo-wifi-$version.tar.gz
    if [ -z "$root" ]; then
        [ -x /usr/bin/python3 ] || { echo "Install python3 before installing frodo-wifi." >&2; exit 1; }
    fi
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    trap 'exit 1' HUP INT TERM
    if [ -n "${FRODO_WIFI_RELEASE_DIR:-}" ]; then
        cp "$FRODO_WIFI_RELEASE_DIR/$asset" "$FRODO_WIFI_RELEASE_DIR/$asset.sha256" "$tmp/"
    else
        url=https://github.com/ndx-au/frodo-wifi/releases/download/$version
        for file in "$asset" "$asset.sha256"; do
            curl --proto '=https' --proto-redir '=https' -fsSL --retry 3 -o "$tmp/$file" "$url/$file"
        done
    fi
    expected=$(cat "$tmp/$asset.sha256")
    actual=$(cd "$tmp" && sha256sum "$asset")
    [ "$actual" = "$expected" ] || { echo "Release checksum mismatch" >&2; exit 1; }
    files='app/frodo-wifi app/frodo-wifi-add app/recover app/settings.py app/check-backend systemd/frodo-wifi-recovery.service systemd/frodo-wifi-recovery.timer'
    for file in $files; do
        tar -xzOf "$tmp/$asset" "$file" > "$tmp/${file##*/}"
        [ -s "$tmp/${file##*/}" ] || { echo "Empty release member $file" >&2; exit 1; }
    done
    if [ -e "$bin" ] || [ -L "$bin" ]; then
        target=$(readlink "$bin" 2>/dev/null || true)
        [ "$target" = /usr/local/lib/frodo-wifi/frodo-wifi ] || {
            echo "Existing command conflicts with $bin" >&2; exit 1;
        }
    fi
    mkdir -p "$lib" "${bin%/*}" "$units"
    for file in $files; do
        name=${file##*/}
        case "$file" in systemd/*) dest=$units ;; *) dest=$lib ;; esac
        [ ! -d "$dest/$name" ] || { echo "Destination is a directory: $dest/$name" >&2; exit 1; }
    done
    for file in $files; do
        name=${file##*/}
        case "$file" in
            systemd/*) dest=$units; mode=644 ;;
            app/settings.py) dest=$lib; mode=644 ;;
            app/*) dest=$lib; mode=755 ;;
        esac
        part=$(mktemp "$dest/.install.XXXXXXXX")
        if ! install -m "$mode" "$tmp/$name" "$part" || ! mv -f "$part" "$dest/$name"; then
            rm -f "$part"
            exit 1
        fi
    done
    [ -L "$bin" ] || ln -s /usr/local/lib/frodo-wifi/frodo-wifi "$bin"
    if [ "$enable" = yes ]; then
        "$lib/check-backend"
        systemctl daemon-reload
        systemctl enable --now frodo-wifi-recovery.timer
        echo "Installed frodo-wifi $version and enabled periodic recovery."
        exit 0
    fi
    echo "Installed frodo-wifi $version."
    echo "On the target, install python3, wpasupplicant, iproute2 and whiptail (Debian package names)."
    echo "Use an existing standalone wpa_supplicant interface. Run sudo frodo-wifi to add a profile."
    echo "Enable periodic recovery with:"
    echo "sudo /usr/local/lib/frodo-wifi/check-backend && sudo systemctl daemon-reload && sudo systemctl enable --now frodo-wifi-recovery.timer"
}
main "$@"
