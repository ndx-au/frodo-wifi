# Project Overhaul Audit — Frodo Wi-Fi

- **Audited UTC:** 2026-12-10T11:48:00Z · **Revision:** `ed77176` (`main`)
- **Viability verdict:** `Pivot / Narrow Scope`

## Executive critique

Frodo Wi-Fi is a clean, lightweight, zero-third-party-dependency Python 3 + `whiptail` + systemd tool for headless Linux hosts running standalone `wpa_supplicant`. Its current test suite is fast and green (23/23 unit tests + staged offline install test passing in 0.12s), and its credential handling (direct Unix datagram socket to `wpa_supplicant`, PBKDF2-HMAC-SHA1 PSK derivation, no secrets in argv/logs) is thoughtfully engineered.

**The blunt viability reality:** As a general-purpose Linux Wi-Fi TUI, Frodo Wi-Fi cannot compete with `nmtui`, `impala` (`iwd`), `wlctl` (NetworkManager), or `wifitui`. Building out a richer `whiptail` menu would be wasted effort. **However**, Frodo Wi-Fi has one real, narrow differentiator: its **sticky BSSID-pinning + DHCP/default-route-aware recovery timer (`app/recover`)** that prevents SSH drops caused by aggressive roaming on headless `wpa_supplicant` hosts, plus a read-only agent host-assessment script.

**Recommended direction:** Keep the scope narrow and surgical. Fix the concrete protocol/reliability bugs (WPA3/SAE support, `journalctl --grep` empty-match error, non-ASCII SSID escaping, `failed_until` pruning & monotonic-clock safety, `frodo-network-retry.timer` homelab leakage), harden the systemd unit, and stop expanding the `whiptail` TUI. If target hosts ever standardize on `NetworkManager` or `iwd`, retire and archive this repository in favor of `wlctl` or `impala`.

## Required fixes (prioritized)

- **Major — `app/frodo-wifi-add:52` — WPA2-only (`WPA-PSK`) breaks WPA3-Personal (SAE) networks:**
  - *Observed:* `ok(prefix + b'key_mgmt WPA-PSK')` hardcodes WPA2-PSK. Modern routers defaulting to WPA3-only (SAE) cannot be added.
  - *Fix:* Support `WPA-PSK SAE` (or selectable security mode / `sae_password`) when the supplicant supports SAE, while keeping WPA-PSK fallback.
- **Major — `app/frodo-wifi:73-78` — `frodo-wifi logs` fails when no matching events exist:**
  - *Observed:* `journalctl --grep ...` exits with code `1` when zero log entries match. `command()` (`app/frodo-wifi:22-23`) treats any non-zero exit code as a `RuntimeError`, showing an error instead of an empty state on a freshly booted host.
  - *Fix:* Handle empty stdout + exit code 1 from `journalctl --grep` gracefully and return `"No recent Wi-Fi events for this boot."`.
- **Major — `app/recover:80-85`, `app/recover:101-102` — C-escaped SSIDs break non-ASCII / special-char matching:**
  - *Observed:* `app/frodo-wifi-add:51` writes SSIDs as hex, but `wpa_cli list_networks` and `scan_results` emit C-escaped strings (`\xNN`, `\"`, `\\`). `app/recover:102` compares raw strings against `PREFERRED` from `config.json`, causing mismatches for non-ASCII SSIDs.
  - *Fix:* Decode `wpa_cli` C-escaped SSIDs consistently before comparing against `preferred_ssid` and `profiles`.
- **Major — `app/recover:94,140-147` — `time.monotonic()` persisted in `state.json` + unbounded `failed_until` growth:**
  - *Observed:* `state.json` stores `time.monotonic()` values (`loss_since`, `attempt_started`, `scan_at`, `failed_until`). If `runtime_dir` is pointed at persistent storage (allowed by `app/settings.py:28`), a reboot resets `time.monotonic()` to 0, locking out radios and suppressing scans. Additionally, expired `failed_until` BSSIDs are never pruned.
  - *Fix:* Prune expired `failed_until` entries on every tick; detect clock regression (`saved_ts > now`) and reset stale monotonic fields (or record boot ID alongside monotonic timestamps).
- **Major — `app/recover:106-108` — N+1 `wpa_cli bss` subprocesses per timer tick:**
  - *Observed:* `choose()` spawns a separate `wpa_cli -i <iface> bss <radio>` process for every matching BSSID in `scan_results` (8s timeout each). Dense multi-AP environments can stall the 15s timer.
  - *Fix:* Query `bss` over a single Unix control socket connection (reusing the pattern in `app/frodo-wifi-add:87-100`) or cap/batch lookups.
- **Minor — `scripts/check-backend:16-21` — Homelab-specific unit `frodo-network-retry.timer` hardcoded in public release:**
  - *Observed:* `check-backend` checks `frodo-network-retry.timer` and prints `"the legacy Frodo retry timer"`, leaking private homelab naming into a public tool.
  - *Fix:* Remove the hardcoded legacy timer check or make extra conflicting units configurable.
- **Minor — `app/frodo-wifi:64` — Missing timeout on `systemctl is-active`:**
  - *Observed:* `subprocess.run(['systemctl', 'is-active', '--quiet', 'frodo-wifi-recovery.timer'])` has no `timeout`, unlike all other subprocess calls (`timeout=10`).
  - *Fix:* Add `timeout=10` and handle `subprocess.TimeoutExpired` / `OSError`.
- **Minor — `README.md:194-202` — Internal STE glossary metadata left in public `README.md`:**
  - *Observed:* `## glossary candidates` table and `Owner: Librarian at <librarian@ndx.au>` appear at the bottom of the public README.
  - *Fix:* Remove the internal STE drafting footer from `README.md`.
- **Minor — `systemd/frodo-wifi-recovery.service:1-9` — No systemd sandboxing directives:**
  - *Observed:* Service runs as root with unrestricted filesystem/privilege access.
  - *Fix:* Add `NoNewPrivileges=yes`, `ProtectHome=yes`, `PrivateTmp=yes`, `ProtectSystem=strict`, `ReadWritePaths=/run/frodo-wifi`.

## Viability & external ecosystem research

| Tool | Backend | Language | Strengths | Headless BSSID-pinning recovery? | Fit vs Frodo Wi-Fi |
| --- | --- | --- | --- | --- | --- |
| **`nmtui`** | NetworkManager | C (ncurses) | Pre-installed on most distros; zero extra deps | No | Superior if NM is already running |
| **`impala`** | `iwd` | Rust | Fast modern TUI, Vim keys, WPA-Enterprise, QR codes | No | Superior if host uses `iwd` |
| **`wlctl`** | NetworkManager | Rust | Impala-style TUI on NM + VPN/WireGuard + `wlctl doctor` | No | Superior TUI + diagnostics on NM |
| **`wifitui`** | NetworkManager | Go | Fuzzy search, Bubbletea TUI, QR codes | No | Superior TUI on NM |
| **Frodo Wi-Fi** | Standalone `wpa_supplicant` | Python 3 stdlib + `whiptail` | Zero third-party deps, sticky BSSID pinning + DHCP/route-aware recovery timer, read-only agent assessment | **Yes (core differentiator)** | Best fit *only* for standalone `wpa_supplicant` headless hosts with roaming drops |

**Build vs adopt recommendation:** Do **not** build a general Wi-Fi TUI; adopt `nmtui`/`wlctl` (NetworkManager) or `impala` (`iwd`) for any host not tied to standalone `wpa_supplicant`. Keep Frodo Wi-Fi narrowly scoped to its differentiator: reliable headless `wpa_supplicant` BSSID-pinning recovery + minimal console management.

**Opportunities drawn from peers:**
- `wlctl doctor` pattern: expose a first-class `frodo-wifi doctor` subcommand (wrapping `check-backend` + `rfkill`, DHCP/route, DNS, and `update_config=1` checks) so headless troubleshooting is one command.
- Single-version source of truth: eliminate duplicated `v0.1.0-rc.1` strings across `install.sh:31`, `scripts/build-release.sh:4`, and `README.md`.

## Capability & quality gaps

1. **Protocol coverage:** No WPA3-Personal (SAE) or open-network profile support in `app/frodo-wifi-add`.
2. **Observability & diagnostics:** No `frodo-wifi doctor` command; no JSON output mode (`--json`) for `status`/`scan` (useful for scripts and agents).
3. **Lifecycle / Ops:** No `--uninstall` flag in `install.sh`; no systemd sandboxing on `frodo-wifi-recovery.service`.
4. **Testing & CI:** CI runs unit tests and staged install, but lacks linting (`ruff`/`flake8`, `shellcheck` on `install.sh` and `scripts/build-release.sh`) and has no test for `journalctl --grep` exit-code-1 empty output or non-ASCII SSIDs.

## Low-hanging fruit (highest ROI first)

1. **Fix `frodo-wifi logs` empty-journal crash (`app/frodo-wifi:73-78`)** — 15 min, prevents broken UX on fresh boots.
2. **Prune `failed_until` and guard monotonic clock regression (`app/recover:94,140-147`)** — 30 min, eliminates long-running state leak and post-reboot lockout bug.
3. **Remove `frodo-network-retry.timer` homelab artifact (`scripts/check-backend:18`) & STE footer (`README.md:194-202`)** — 15 min, cleans up public release hygiene.
4. **Harden `systemd/frodo-wifi-recovery.service` + add `timeout=10` to `systemctl is-active`** — 20 min, improves security posture and prevents hangs.
5. **Add `shellcheck` + `ruff` to `.github/workflows/check.yml`** — 20 min, catches shell/Python regressions automatically in CI.

## Proposed upgrade themes (for roadmap planning)

- **M0 — Public Release Hardening (v0.1.0 GA):** Fix all Major/Minor defects above (`logs` empty-match, monotonic/pruning state safety, non-ASCII SSID decoding, `check-backend` cleanup, README cleanup, systemd hardening, CI linting).
- **M1 — Modern Wi-Fi & Diagnostics (v0.2.0):** Add WPA3-Personal (SAE) support in `frodo-wifi-add`, replace N+1 `wpa_cli bss` calls with direct control-socket queries, add `frodo-wifi doctor` and `--json` output for `status`/`scan`, and add `install.sh --uninstall`.
