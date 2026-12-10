---
name: frodo-wifi-setup
description: Assess a target Linux host for Frodo Wi-Fi, report installation and connection impact, and perform an authorized install or upgrade. Use for a Frodo Wi-Fi repository URL, installation request, compatibility question, or change-impact review.
---

# Set up Frodo Wi-Fi

## 1. Identify the request and the machine

- **Assessment only** (“compatible?”, “what changes?”, “dry run”): inspect the target, return the report in section 3, and stop.
- **Install** (“install this”): assess first. Default to the CLI and terminal menu. Enable the recovery timer when the user requests automatic recovery. A request to install covers the ordinary files for that installation.
- **Upgrade**: identify the installed files, prior release and timer state before replacement. An active timer can execute the new code on its next tick even during a CLI-only upgrade.
- Run host checks in the target OS. A container, a CI runner or the agent's workstation can have different interfaces and service managers. If you cannot run commands on the target, supply the assessment command and ask for its JSON.
- This procedure targets the MIT-licensed **ndx-au/frodo-wifi** release `v0.1.0-rc.1`. Identify it as a prerelease in the report. If the user asks for another release, inspect that tag's installer and units before describing its effects.

## 2. Collect evidence without changing the network

From a trusted checkout on the target:

```sh
python3 -I -B .agents/skills/frodo-wifi-setup/scripts/assess.py
```

For a URL-only session, use the following commands on the target in the same shell. They fetch one helper into a private temporary directory. The helper needs no checkout, Python packages, or administrator rights to start.

```sh
work=$(mktemp -d) || exit 1
revision=$(git ls-remote https://github.com/ndx-au/frodo-wifi.git refs/heads/main | cut -f1)
case "$revision" in ''|*[!0-9a-f]*) exit 1 ;; esac
[ "${#revision}" -eq 40 ] || exit 1
curl -fsSL "https://raw.githubusercontent.com/ndx-au/frodo-wifi/$revision/.agents/skills/frodo-wifi-setup/scripts/assess.py" -o "$work/assess.py" || exit 1
python3 -I -B "$work/assess.py"
```

If Git is unavailable, obtain the full commit SHA from GitHub's `repos/ndx-au/frodo-wifi/commits/main` API and use it as `revision`. If Python 3 is unavailable, report that missing prerequisite. Keep the downloaded helper unprivileged. Record the revision and the result locally. Exclude SSIDs, IP addresses, MAC addresses, passphrases and private configuration from shared reports.

Read the JSON even when the command returns nonzero. Exit 0 means `ready`, 1 means `blocked`, and 2 means `unknown`. A download or interpreter failure with no JSON is an incomplete assessment. A matching host name, an existing binary, or a running supplicant process alone cannot establish compatibility.

Use the observed evidence as follows:

| Observation | Agent action |
| --- | --- |
| Linux, systemd available, selected adapter available, standalone supplicant answers `PING`, no competing manager or file conflict | Report the compatible scope and the install mode the user requested. |
| NetworkManager, iwd, or Frodo's legacy retry timer active | Report the ownership conflict. Preserve the working manager. Changing managers is a separate migration. |
| No adapter, multiple possible adapters without a confirmed target, inaccessible control socket, or unreadable service state | Identify the missing fact. Ask for the intended adapter or the specific permitted read-only check. Preserve “unknown” until resolved. |
| A required package is absent | List it. On APT systems, estimate the transaction with the simulation below. On other systems, use the distribution's package metadata. Reassess after authorized dependency installation. |
| An unrelated CLI, symlink, unit, or library already occupies an install destination | Identify the exact conflict. Do not delete, rename or overwrite it as part of a routine install. |
| Existing Frodo Wi-Fi files | Compare installed bytes with the relevant release archive. A matching symlink alone does not establish provenance. Record local modifications, prior configuration and timer state. |
| Assessment over SSH | Identify whether changing Wi-Fi can sever the agent's own transport. The CLI-only install does not select a radio. Before a radio switch or migration, establish how the operator can regain access. |

Resolve an unknown with the smallest applicable probe. Keep these probes separate from installation:

- **Privilege:** run `command -v sudo` and, where available, `sudo -n -l /usr/bin/sh`. The latter queries sudo policy. Only after that query succeeds for this user on this host, the original user can rerun the helper with `--sudo-verified`. That flag resolves the privilege question alone. If authentication is required, report that the operator must enter it locally. A non-root assessment alone is not a reason to migrate or reject a compatible host.
- **Socket permissions:** if the unprivileged ping is denied and a privileged host check is authorized, use the system binary: `sudo -n /usr/sbin/wpa_cli -i "$interface" ping`. Use the validated interface from the report and require `PONG`. Record this observation separately.
- **SSH path:** in the original SSH shell, take the peer address from the first field of `SSH_CONNECTION`. Inspect `ip route get "$peer"` locally. Record only the interface and whether a fallback console is available. A tunnel route (for example Tailscale) leaves its physical uplink unknown until separately identified.
- **Timer baseline:** run `systemctl is-enabled frodo-wifi-recovery.timer` as well as `systemctl is-active frodo-wifi-recovery.timer`. An enabled, stopped timer can start at boot.
- **Upgrade:** compare the installed library and unit files with the archive from the previously installed tag. Use `readlink /usr/local/bin/frodo-wifi` to verify its target. If the prior release or ownership is unknown, report a collision and request the operator's migration decision. Do not label it an ordinary upgrade.
- **Mode:** the helper verdict applies to a fresh installation with automatic recovery. An offline CLI-only installation has a smaller impact, but an unavailable or competing backend can still prevent the menu from managing Wi-Fi. State that limitation before proposing CLI-only mode.

APT simulation uses the existing local package indexes. It does not refresh them:

```sh
apt-get -s --no-install-recommends install ca-certificates curl python3 iproute2 wpasupplicant whiptail
```

Summarize additions, upgrades and removals. If the simulation fails, report the transaction as unknown. A subsequent index refresh can change the plan. A successful local control-socket ping does not test the password, a radio switch, Internet access, or future behavior after reboot.

## 3. Report the impact

Use this short form **before** making changes. Replace each field with observations for this target.

| Field | Required detail |
| --- | --- |
| Target and verdict | Target OS, local or SSH session, release, `ready` / `blocked` / `unknown`, evidence and unresolved reasons. |
| Network ownership | Selected interface, service manager states, control-socket result, existing timer and ambiguity about the active route. |
| Files and configuration | Create or replace `/usr/local/lib/frodo-wifi`, symlink `/usr/local/bin/frodo-wifi`, and install both `frodo-wifi-recovery` units under `/etc/systemd/system`. List collisions or changes to existing files. The installer does not create the optional `/etc/frodo-wifi/config.json`. |
| Packages and services | List missing tools. State whether APT will refresh indexes and install packages. State whether systemd will reload and enable/start the timer. |
| Connectivity and credentials | Describe the effect on this session. With recovery enabled, later ticks can pin or change radios following the configured grace period. Adding a profile later changes the supplicant's configuration. Neither step needs the operator to disclose a password to the agent. |
| Recovery plan | For an upgrade, privately preserve the prior files, symlink target, units and timer state. For a new install, identify the newly created paths. Keep the management route available. |
| Next action | Give the selected command, one specific missing check, or the required migration decision. |

For example, an SSH session with active NetworkManager and a successful supplicant ping is **blocked for recovery**. The running manager still owns the radio. An agent must not disable NetworkManager to turn this result green.

## 4. Apply the authorized scope

Use the exact release URL below. For an ordinary compatible target, honor an existing installation request. Ask only about a material scope change, such as replacing another manager, removing conflicting files, or enabling recovery when the requested mode is unclear.

Download the installer before running it with privilege. Use an existing private temporary directory or create one.

```sh
work=$(mktemp -d) || exit 1
curl -fsSL https://raw.githubusercontent.com/ndx-au/frodo-wifi/v0.1.0-rc.1/install.sh -o "$work/install.sh" || exit 1
sudo sh "$work/install.sh"
```

- For requested automatic recovery on a compatible host, append `--enable` to the final command.
- If dependencies are missing on a supported APT system, append `--install-deps` only for the agreed package transaction. For a host awaiting reassessment, install dependencies separately before enabling recovery.
- Without APT, use the host's package manager for approved prerequisites. Do not pass `--install-deps`.
- The installer checks a SHA-256 file downloaded from the same GitHub release. This detects corruption. Use signed Git tag verification separately if the operator requires independent provenance.
- The installer copies files before its activation preflight. If it fails, inspect installed files and timer state before retrying. Keep any pre-existing local modifications available for restoration.

## 5. Verify or restore

1. Run `frodo-wifi --help` and `frodo-wifi status`. Report the observed association and routing state. Redact network identifiers in shared output.
2. Inspect `systemctl is-enabled frodo-wifi-recovery.timer` and `systemctl is-active frodo-wifi-recovery.timer`. For CLI-only mode, compare these states with the baseline. For automatic mode, verify both states and observe a timer invocation with `systemctl status frodo-wifi-recovery.service` and the journal. A skipped preflight is not a successful recovery tick.
3. Report the installed release, changed files, package transaction, timer state, verification results, and any remaining limitation. An installation test does not require switching networks.
4. If restoration is needed, stop the timer and any in-progress recovery invocation before restoring files. For a fresh install, remove only the paths created by the installer. For an upgrade, restore the previous bytes and unit state. Reload systemd and verify the original management route. Package removal, deleting profiles, and disconnecting the radio require their own scope.
