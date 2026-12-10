# Frodo Wi-Fi

[![CI](https://github.com/ndx-au/frodo-wifi/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/ndx-au/frodo-wifi/actions/workflows/check.yml) [![Release candidate](https://img.shields.io/github/v/release/ndx-au/frodo-wifi?include_prereleases&label=release)](https://github.com/ndx-au/frodo-wifi/releases) [![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<!-- ndx-ste-mode: description -->

Frodo Wi-Fi helps you connect a headless Linux computer to Wi-Fi from a terminal. You can use the menu at a local console or over SSH. The menu shows the network name, the radio and its signal strength. It also shows the IPv4 address, its default gateway and recent connection events.

The optional recovery timer keeps a working radio selected. After a short interruption, the recovery timer waits for DHCP to restore the address and route.

| Release candidate | Release notes | License |
| --- | --- | --- |
| [v0.1.0-rc.1](https://github.com/ndx-au/frodo-wifi/releases/tag/v0.1.0-rc.1) | [Release notes](CHANGELOG.md) | [MIT license](LICENSE) |

**Topics** · [Linux](https://github.com/topics/linux) · [Headless](https://github.com/topics/headless) · [Wi-Fi](https://github.com/topics/wifi) · [Terminal UI](https://github.com/topics/tui) · [systemd](https://github.com/topics/systemd)

## Install with a local agent

Give your local agent this repository URL and ask it to install Frodo Wi-Fi. The [agent entry point](AGENTS.md) links to an [optional setup skill](.agents/skills/frodo-wifi-setup/SKILL.md). The skill checks the target host and reports the expected changes. To get a report alone, ask “Will this work here? Show me what would change.”

## Install on Linux

<!-- ndx-ste-mode: procedure -->

1. Make sure that a standalone `wpa_supplicant` manages the Wi-Fi adapter. Use your existing DHCP client for IPv4. If NetworkManager or iwd manages the adapter, keep that network manager.
2. Choose the installation mode. For automatic recovery on Debian or Ubuntu, install the packages and start the timer:

   ```sh
   curl -fsSL https://raw.githubusercontent.com/ndx-au/frodo-wifi/v0.1.0-rc.1/install.sh | sudo sh -s -- --install-deps --enable
   ```

   To install the menu alone, omit `--enable`. If your host has the required packages, omit `--install-deps`.

   ```sh
   curl -fsSL https://raw.githubusercontent.com/ndx-au/frodo-wifi/v0.1.0-rc.1/install.sh | sudo sh
   ```

3. Open the menu.

   ```sh
   frodo-wifi
   ```

<!-- ndx-ste-mode: description -->

With `--install-deps`, the installer uses APT to install the required packages. It downloads the release archive from GitHub Releases. It compares the SHA-256 digest of the archive with the published checksum. The menu uses `sudo`.

On Linux, the release uses systemd, iproute2 and Python 3. It uses a control socket for the supplicant in `/run/wpa_supplicant`. Other distributions can supply the same tools through their package manager.

| Required tool | Debian package |
| --- | --- |
| `python3` | `python3` |
| `ip` | `iproute2` |
| `wpa_supplicant`, `wpa_cli` | `wpasupplicant` |
| `whiptail` | `whiptail` |
| `systemctl`, `journalctl` | `systemd` |
| `curl` with trusted HTTPS certificates | `curl`, `ca-certificates` |

## Connect to a network

<!-- ndx-ste-mode: procedure -->

1. For first setup, use the local console. A network change can interrupt an SSH session.
2. Select `Show nearby radios` to find the network name.
3. To add a WPA-Personal network, use `Add or update a network`.
4. Enter the network name and the passphrase at the prompts.
5. Select `Connect to a saved network`.
6. Select the network and accept the connection request.
7. Select `Connection status`. Make sure that the display shows the expected network, the IPv4 address and its default gateway.

<!-- ndx-ste-mode: description -->

The profile helper uses the local control socket to send credentials to the supplicant. Passwords stay out of command arguments and logs. To keep profiles after a reboot, the supplicant needs a writable configuration file with `update_config=1`. The profile form accepts a WPA-Personal passphrase of 8 to 63 bytes.

## Read a report

| Command | Output |
| --- | --- |
| `frodo-wifi status` | Current association, radio frequency, signal strength, IPv4 address, gateway and timer status |
| `frodo-wifi scan` | Nearby radios with signal strength, frequency, radio address and network name |
| `frodo-wifi logs` | Recent connection and recovery events from the system journal for this boot |

## Configure automatic recovery

<!-- ndx-ste-mode: description -->

The network name is the SSID. The radio address is the BSSID. Two radios can share one network name, such as one radio at 2.4 GHz and another at 5 GHz.

The default configuration selects a wireless adapter automatically. The timer holds the current radio while the connection has an IPv4 address and a default route. When the radio detects the preferred network, the recovery timer can return to it from a fallback network.

<!-- ndx-ste-mode: procedure -->

1. To specify a network or adapter, create the directory and open the configuration file:

   ```sh
   sudo install -d -m 0755 /etc/frodo-wifi
   sudoedit /etc/frodo-wifi/config.json
   ```

2. Use this example. Replace the network and interface names with your own values.

   ```json
   {
     "interface": "wlan0",
     "ethernet": "eth0",
     "preferred_ssid": "Workshop",
     "grace_seconds": 30
   }
   ```

3. Test the backend before you start recovery:

   ```sh
   sudo /usr/local/lib/frodo-wifi/check-backend
   ```

4. Enable the timer:

   ```sh
   sudo systemctl daemon-reload
   sudo systemctl enable --now frodo-wifi-recovery.timer
   ```

<!-- ndx-ste-mode: description -->

| Configuration key | Default | Meaning |
| --- | --- | --- |
| `interface` | Automatic | Wireless interface. Set this on hosts with multiple adapters. |
| `ethernet` | None | Wired interface. A usable wired route pauses Wi-Fi selection. |
| `preferred_ssid` | Empty | Saved network to prefer. An empty value keeps any healthy network. |
| `grace_seconds` | `30` | Minimum time after the first failed observation before recovery can switch radios. |

The release candidate specifies an interval of 15 seconds for the recovery timer. The switch can occur after the grace period ends. The host authenticates the Wi-Fi connection. It also supplies DHCP and DNS. A healthy IPv4 route does not prove Internet access.

## Troubleshoot a connection

| Symptom | Action |
| --- | --- |
| The menu reports no wireless interface. | Use `ip -brief link` to find the interface name. Set `interface` in the configuration. |
| The controller does not respond. | Make sure that the standalone supplicant runs on the selected interface. |
| The profile does not persist. | Make sure that the supplicant can write its configuration and that `update_config=1` is active. |
| The network associates without a gateway. | Inspect the host DHCP client and the IPv4 default route. |
| SSH disconnects during a radio change. | Open `frodo-wifi logs` at the local console. Compare the disconnect time with the radio events. |

## Upgrade or remove

<!-- ndx-ste-mode: procedure -->

To upgrade, use the installer from the desired release tag. Keep `/etc/frodo-wifi/config.json` for the new release.

To remove the release:

1. Disable the timer:

   ```sh
   sudo systemctl disable --now frodo-wifi-recovery.timer
   sudo systemctl stop frodo-wifi-recovery.service
   ```

2. Remove the installed program and units:

   ```sh
   sudo rm -f /usr/local/bin/frodo-wifi /etc/systemd/system/frodo-wifi-recovery.timer /etc/systemd/system/frodo-wifi-recovery.service
   sudo rm -rf /usr/local/lib/frodo-wifi
   sudo systemctl daemon-reload
   ```

<!-- ndx-ste-mode: description -->

The supplicant keeps its saved networks. Frodo Wi-Fi keeps its configuration in `/etc/frodo-wifi`.

## Develop and test

<!-- ndx-ste-mode: procedure -->

1. Clone the repository.
2. Run the tests from its root:

   ```sh
   python3 -m unittest discover -s tests -p 'test_*.py' -v
   sh tests/test-install.sh
   ```

3. Build the release archive and checksum:

   ```sh
   sh scripts/build-release.sh v0.1.0-rc.1 dist
   ```

<!-- ndx-ste-mode: description -->

The development CLI is in `app/frodo-wifi`. The recovery policy is in `app/recover`. The staged installer test uses a temporary directory.

For development workflow, roadmap, and progress history, see [AGENTS.md](AGENTS.md), [ROADMAP.md](ROADMAP.md), and [.progress/README.md](.progress/README.md). This repository uses [dotProgress](https://github.com/ndx-au/dotProgress) (MIT License, see [.progress/LICENSE](.progress/LICENSE)).

## glossary candidates

| term | pos | meaning | do_not_write | surfaces | reason |
|---|---|---|---|---|---|
| network name | noun | The SSID of a Wi-Fi network. | — | product | User-facing term for SSID. |
| radio address | noun | The BSSID of an access point radio. | — | product | User-facing term for BSSID. |
| recovery timer | noun | The systemd timer that schedules a connection test. | — | product | Missing term for the optional timer. |

Owner: Librarian at <librarian@ndx.au>
