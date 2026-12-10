# Roadmap — Frodo Wi-Fi

- **Authoritative audit & intent:** [docs/overhaul-audit.md](docs/overhaul-audit.md) (audited at `ed77176`), [README.md](README.md)
- **Strategic scope:** Narrow, hardened headless Linux Wi-Fi stability & recovery tool for standalone `wpa_supplicant` hosts (sticky BSSID pinning + DHCP/default-route-aware failover/return + minimal console UI).
- **Explicit exclusions:** Do **not** expand the `whiptail` TUI to compete with `impala` (`iwd`), `wlctl`, or `nmtui` (`NetworkManager`); do **not** add `NetworkManager` or `iwd` backend support; do **not** introduce third-party Python runtime dependencies.

## Milestones

### M0 — v0.1.0 GA Hardening
- **User outcome:** A clean, reliable, public-ready `v0.1.0` release with zero homelab/drafting leakage, safe recovery state persistence across reboots, working empty-journal log viewing, non-ASCII SSID support, hardened systemd execution, and automated shell/Python linting in CI.
- **Contributing phases:** `P00`, `P01`
- **Dependencies:** None (green baseline at `ed77176`).
- **Release criteria:** All `P00` and `P01` exit gates pass with known-bad controls verified; `python3 -m unittest discover -s tests -p 'test_*.py' -v`, `sh tests/test-install.sh`, `shellcheck`, and `ruff` pass on CI (`ubuntu-latest`).
- **External qualification:** Staged install + live recovery timer smoke test on a standalone `wpa_supplicant` Linux host (recorded on the `P01` gate issue).

### M1 — v0.2.0 Modern Wi-Fi, Diagnostics & Lifecycle
- **User outcome:** Support modern WPA3-Personal (SAE) networks, eliminate N+1 `wpa_cli` subprocess overhead in recovery, provide one-command diagnostics (`frodo-wifi doctor`) and machine-readable output (`--json`), and offer clean uninstallation (`install.sh --uninstall`).
- **Contributing phases:** `P02`, `P03`
- **Dependencies:** `M0` complete (`P01` exited).
- **Release criteria:** All `P02` and `P03` exit gates pass with known-bad controls verified; release artifact builds reproducibly from a single version source of truth.
- **External qualification:** WPA3-Personal (SAE) association and `frodo-wifi doctor` verification on a real Linux Wi-Fi adapter (recorded on the `P03` gate issue).

---

## Phases

### P00 — Public Release Hygiene, CI Linting & Systemd Hardening

- **Milestone and entry conditions:** `M0`. Entry requires clean `main` with `ndx-dev` workflow normalized.
- **Outcome and scope:** Remove homelab and internal drafting artifacts, harden the systemd recovery unit, add missing subprocess timeouts, and enforce `shellcheck` + `ruff` in CI. Covers audit items: `scripts/check-backend:16-21`, `README.md:194-202`, `app/frodo-wifi:64`, `systemd/frodo-wifi-recovery.service:1-9`, and CI linting gap. Excludes protocol or state-machine changes (`P01`/`P02`).
- **Exit gates:**
  1. `scripts/check-backend` contains no hardcoded `frodo-network-retry.timer` reference; `README.md` contains no internal STE glossary footer. *Known-bad control:* verify grep check fails when `frodo-network-retry.timer` is present.
  2. `systemd/frodo-wifi-recovery.service` includes `NoNewPrivileges=yes`, `ProtectHome=yes`, `PrivateTmp=yes`, `ProtectSystem=strict`, and `ReadWritePaths=/run/frodo-wifi` and passes `systemd-analyze verify` (or unit parser check) in CI. *Known-bad control:* verify unit check fails if `ProtectSystem=` is removed.
  3. `.github/workflows/check.yml` runs `ruff check` and `shellcheck` alongside unit and staged-install tests and passes on `ubuntu-latest`. *Known-bad control:* confirm introducing an unquoted shell variable or unused import fails CI locally.
- **Workslice mappings:**
  - `P00-S01`: [Clean public release hygiene and add systemctl timeout](https://github.com/ndx-au/frodo-wifi/issues/3) — Dependencies: none — Owns: Exit Gate 1 (`scripts/check-backend`, `README.md`, `app/frodo-wifi:64`)
  - `P00-S02`: [Harden systemd recovery service unit and verify directives](https://github.com/ndx-au/frodo-wifi/issues/4) — Dependencies: none — Owns: Exit Gate 2 (`systemd/frodo-wifi-recovery.service`)
  - `P00-S03`: [Enforce ruff, shellcheck, and systemd checks in CI workflow](https://github.com/ndx-au/frodo-wifi/issues/5) — Dependencies: `P00-S01`, `P00-S02` — Owns: Exit Gate 3 (`.github/workflows/check.yml`)
  - `P00-S04`: [Independent P00 phase-exit verification and gate audit](https://github.com/ndx-au/frodo-wifi/issues/6) — Dependencies: `P00-S01`, `P00-S02`, `P00-S03` — Owns: Integrated Phase-Exit Gate (independent verification of Gates 1–3 & known-bad controls)

### P01 — Core Reliability & Recovery State Safety

- **Milestone and entry conditions:** `M0`. Entry requires `P00` complete.
- **Outcome and scope:** Fix concrete runtime defects in `frodo-wifi` and `recover`: graceful empty-journal handling for `frodo-wifi logs` (`app/frodo-wifi:73-78`), C-escaped non-ASCII SSID decoding (`app/recover:80-102`), pruning expired `failed_until` entries and guarding `time.monotonic()` regression across reboots (`app/recover:94,140-147`). Excludes WPA3/SAE and socket refactoring (`P02`).
- **Exit gates:**
  1. `frodo-wifi logs` returns a clean empty-state message when `journalctl --grep` exits with code `1` and empty stdout. *Known-bad control:* verify genuine `journalctl` failure (non-empty stderr or exit code `2`) still raises an error.
  2. `app/recover` matches C-escaped non-ASCII SSIDs (e.g. `Café Wi-Fi`) against `preferred_ssid` and `scan_results`. *Known-bad control:* verify mismatched SSIDs are not selected.
  3. `app/recover` prunes expired `failed_until` entries and resets stale monotonic timestamps when `saved_ts > now` (simulated reboot with persistent `runtime_dir`). *Known-bad control:* verify an active unexpired `failed_until` entry (same boot) still skips the failed BSSID.
  4. Full unit test suite + staged install test pass with new regression tests for all three fixes.
- **Workslice mappings:**
  - `P01-S01`: [Handle empty journalctl matches gracefully in frodo-wifi logs](https://github.com/ndx-au/frodo-wifi/issues/7) — Dependencies: none — Owns: Exit Gate 1 (`app/frodo-wifi`, `tests/test_cli.py`)
  - `P01-S02`: [Decode C-escaped non-ASCII SSIDs in recover and verify frodo-wifi](https://github.com/ndx-au/frodo-wifi/issues/8) — Dependencies: none — Owns: Exit Gate 2 (`app/recover`, `app/frodo-wifi`, `tests/test_recovery.py`)
  - `P01-S03`: [Prune expired failed_until entries and guard monotonic clock regression across reboots](https://github.com/ndx-au/frodo-wifi/issues/9) — Dependencies: none — Owns: Exit Gate 3 (`app/recover`, `tests/test_recovery.py`)
  - `P01-S04`: [Independent P01 software verification and Exit Gate 4 audit](https://github.com/ndx-au/frodo-wifi/issues/10) — Dependencies: `P01-S01`, `P01-S02`, `P01-S03` — Owns: Exit Gate 4 & Integrated Software Phase-Exit Audit (independent verification of Gates 1–4, regression tests, CI, & known-bad controls)
  - `P01-S05`: [M0 external qualification: live recovery timer smoke test on standalone wpa_supplicant host](https://github.com/ndx-au/frodo-wifi/issues/11) — Dependencies: `P01-S04` — Owns: `M0` External Qualification (`P01` live-host gate)

### P02 — WPA3-Personal (SAE) & Control-Socket Recovery Efficiency

- **Milestone and entry conditions:** `M1`. Entry requires `M0` (`P01`) complete.
- **Entry caveat (`P01-S05`):** `P01` software gates (`P01-S01`–`P01-S04`, `#7`–`#10`) are `closed` (`completed`), while `P01-S05` ([issue #11](https://github.com/ndx-au/frodo-wifi/issues/11)) external live-host qualification remains `open`. Pure-code, socket, and unit-test slices for `P02` are unblocked; `P01-S05` and physical WPA3 adapter qualification (`P03`) remain required for final hardware milestone sign-off.
- **Outcome and scope:** Add WPA3-Personal (`SAE` / `WPA-PSK SAE`) support in `app/frodo-wifi-add` (`app/frodo-wifi-add:52`) with safe rollback error preservation (`app/frodo-wifi-add:58-63`), and replace the N+1 `wpa_cli bss` subprocess loop in `app/recover:106-108` with a single Unix control-socket session.
- **Exit gates:**
  1. `app/frodo-wifi-add` configures WPA2/WPA3-Personal profiles cleanly and preserves the original `SAVE_CONFIG` error if rollback `REMOVE_NETWORK` also fails. *Known-bad control:* verify invalid passphrase length or declined `SET_NETWORK` still aborts without leaving an orphaned network ID.
  2. `app/recover` queries `bss` metadata over a single control-socket session with zero per-BSSID `wpa_cli` subprocess spawns. *Known-bad control:* verify stale BSS entries (`age > 60`) are still excluded from selection.
- **Workslice mappings:**
  - `P02-S01`: [Add WPA3-Personal (SAE) support and safe rollback error preservation in frodo-wifi-add](https://github.com/ndx-au/frodo-wifi/issues/12) — Dependencies: none — Owns: Exit Gate 1 (`app/frodo-wifi-add`, `tests/test_cli.py`)
  - `P02-S02`: [Replace N+1 wpa_cli bss subprocesses in app/recover with a single Unix control-socket session](https://github.com/ndx-au/frodo-wifi/issues/13) — Dependencies: none — Owns: Exit Gate 2 (`app/recover`, `tests/test_recovery.py`)
  - `P02-S03`: [Independent P02 phase-exit verification and gate audit](https://github.com/ndx-au/frodo-wifi/issues/14) — Dependencies: `P02-S01`, `P02-S02` — Owns: Integrated Phase-Exit Gate (independent verification of Gates 1–2 & known-bad controls)

### P03 — Diagnostics (`doctor`), `--json` Output & Lifecycle Tooling

- **Milestone and entry conditions:** `M1`. Entry requires `P02` complete.
- **Entry caveat (`P01-S05`):** `P00` (`#3`–`#6`), `P01` software gates (`P01-S01`–`P01-S04`, `#7`–`#10`), and `P02` (`P02-S01`–`P02-S03`, `#12`–`#14`) are `closed` (`completed`), while `P01-S05` ([issue #11](https://github.com/ndx-au/frodo-wifi/issues/11)) external live-host qualification remains `open`. Pure-code, CLI, and staged-install slices (`P03-S01`–`P03-S04`) are unblocked; `P01-S05` and `P03-S05` remain required for final hardware milestone sign-off.
- **Outcome and scope:** Add `frodo-wifi doctor` (wrapping `check-backend`, `rfkill`, DHCP/route, and `update_config=1` checks), `--json` output for `status` and `scan`, a single version source of truth across `install.sh` and `scripts/build-release.sh`, and `install.sh --uninstall`.
- **Exit gates:**
  1. `frodo-wifi doctor` reports pass/fail per check and exits non-zero when a prerequisite or backend check fails. *Known-bad control:* verify simulated missing control socket causes `doctor` to exit non-zero with actionable remediation.
  2. `frodo-wifi status --json` and `frodo-wifi scan --json` emit valid, schema-consistent JSON. *Known-bad control:* verify invalid flags still fail cleanly with non-zero exit code.
  3. `DESTDIR=... sh install.sh --uninstall` removes installed binaries, libraries, and systemd units while preserving `/etc/frodo-wifi/config.json`. *Known-bad control:* verify uninstall does not delete an unrelated conflicting `/usr/local/bin/frodo-wifi`.
- **Workslice mappings:**
  - `P03-S01`: [Add frodo-wifi doctor diagnostics subcommand](https://github.com/ndx-au/frodo-wifi/issues/15) — Dependencies: none — Owns: Exit Gate 1 (`app/frodo-wifi`, `tests/test_cli.py`)
  - `P03-S02`: [Add --json output mode for frodo-wifi status and scan](https://github.com/ndx-au/frodo-wifi/issues/16) — Dependencies: none — Owns: Exit Gate 2 (`app/frodo-wifi`, `tests/test_cli.py`)
  - `P03-S03`: [Unify release version source of truth and add install.sh --uninstall](https://github.com/ndx-au/frodo-wifi/issues/17) — Dependencies: none — Owns: Exit Gate 3 & `M1` reproducible single-version release criterion (`install.sh`, `scripts/build-release.sh`, `tests/test-install.sh`, `README.md`)
  - `P03-S04`: [Independent P03 software phase-exit verification and gate audit](https://github.com/ndx-au/frodo-wifi/issues/18) — Dependencies: `P03-S01`, `P03-S02`, `P03-S03` — Owns: Integrated `P03` Software Phase-Exit Gate (independent verification of Gates 1–3, reproducible build check, & known-bad controls)
  - `P03-S05`: [M1 external qualification: WPA3-Personal (SAE) association and frodo-wifi doctor on real Linux Wi-Fi adapter](https://github.com/ndx-au/frodo-wifi/issues/19) — Dependencies: `P03-S04` — Owns: `M1` External Qualification (`P03` real-hardware gate)
