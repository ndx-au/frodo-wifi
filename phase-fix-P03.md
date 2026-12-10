# Phase Fix Ledger — P03

- **Phase:** `P03` — Diagnostics (`doctor`), `--json` Output & Lifecycle Tooling
- **Pass:** 1
- **Reviewed UTC:** 2026-12-10T12:49:27Z
- **Reviewed revision:** `67e7443f3ba7490a2f843f934f645117dd7338c2` (`main`, code at `13e57e00af2fe4601d3b44398aaf45e8d7f588c1`)
- **Verdict:** `NEEDS_FIXES`
- **Summary:** `software_findings: 0` · `external_qualification_open: #19 (P03-S05)` · 1 open · 0 verified fixed · 0 regressed

## Slice audit

| Slice | Issue | GitHub state | Tested rev | Status | Notes |
| --- | --- | --- | --- | --- | --- |
| `P03-S01` | `#15` | CLOSED (`completed`) | `1ab251e` / `67e7443` | PASS | `app/frodo-wifi` `doctor` subcommand (`check-backend`, `rfkill`, `ipv4-route`, `update_config`), secret hygiene, and `sudo` re-exec forwarding verified |
| `P03-S02` | `#16` | CLOSED (`completed`) | `f8cdafc` / `67e7443` | PASS | `status_data()`, `scan_data()`, `--json` for `status`/`scan`/`doctor`, text-mode parity, and invalid-flag rejection verified |
| `P03-S03` | `#17` | CLOSED (`completed`) | `13e57e0` / `67e7443` | PASS | Root `VERSION` (`v0.1.0-rc.1`), reproducible `scripts/build-release.sh`, and `install.sh --uninstall` with conflict guard and `config.json` preservation verified |
| `P03-S04` | `#18` | CLOSED (`completed`) | `67e7443` (`13e57e0` code) | PASS | Independent `P03` software phase-exit verification, reproducible build, CI, and Exit Gate 1–3 known-bad controls passed; closed as `completed` |
| `P03-S05` | `#19` | OPEN | — | BLOCKED (`External qualification`) | Requires real Linux Wi-Fi adapter WPA3-Personal (SAE) association & `frodo-wifi doctor` verification on an authorized standalone `wpa_supplicant` host |

## Open findings

- [ ] **F01** (`Blocker`) — **Slice:** `P03-S05` (`#19`) · **Ref:** `ROADMAP.md:21,84` (`M1` External Qualification)
  - **blocker_type:** `External qualification`
  - **First seen:** Pass 1 (`67e7443`) · **Last checked:** Pass 1 (`67e7443`)
  - **Defect:** `P03-S05` (`M1` external qualification: WPA3-Personal (SAE) association and `frodo-wifi doctor` verification on a real Linux Wi-Fi adapter) has not been executed yet. All `P03` software slices (`P03-S01`..`P03-S04`) have zero software defects (`software_findings: 0`) and are closed as `completed`, so this is strictly an external hardware gate (do not run code-fix passes against this item).
  - **Reproduce:** On the local development host, `python3 -I .agents/skills/frodo-wifi-setup/scripts/assess.py` returns `verdict: "blocked"` (`reasons: ['unit-in-use:frodo-network-retry.timer', 'timer-enabled:frodo-network-retry.timer', 'destination-conflict:/usr/local/bin/frodo-wifi', 'installer-privilege-unverified', 'ssh-uses-selected-wifi', 'wpa-control-unverified']`). No authorized standalone `wpa_supplicant` host with a physical WPA3-Personal (SAE) adapter and test AP is available from this session.
  - **Expected vs observed:** Expected: authorized live install, WPA3-Personal (SAE) association via `frodo-wifi` / `frodo-wifi-add`, `sudo frodo-wifi doctor` exit `0`, `status --json`, `scan --json`, and real-host negative control recorded on `#19` with redacted evidence. Observed: `#19` remains `OPEN` awaiting target-host hardware execution (alongside `P01-S05`, `#11`).
  - **Required to close:** Execute the `P03-S05` verification procedure on an authorized standalone `wpa_supplicant` Linux host with a real WPA3-Personal (SAE) adapter and AP, post redacted evidence on `#19`, close `#19` as `completed`, and re-run `$ndx-verify-phase P03` to clear `P03` and delete `phase-fix-P03.md`.

## Verified fixed (awaiting full phase clearance)

None.

## Exit gate & known-bad control log (Pass 1)

| Gate | Passing check | Known-bad control | Expected vs observed failure | Result |
| --- | --- | --- | --- | --- |
| Gate 1 (`P03-S01`, `#15`) | `frodo-wifi doctor` reported `[PASS]` across `check-backend`, `rfkill`, `ipv4-route`, and `update_config` and exited `0` | Simulated missing `wpa_supplicant` control socket (`check-backend` exit `1` on `wlan0`) | Expected: exit non-zero with `[FAIL] check-backend` and `/run/wpa_supplicant/wlan0` remediation. Observed: exit `1` with `[FAIL] check-backend` and actionable remediation. | PASS |
| Gate 2 (`P03-S02`, `#16`) | `frodo-wifi status --json` and `frodo-wifi scan --json` emitted valid JSON with decoded UTF-8 SSIDs (`"Café Wi-Fi"`) and consistent schema | Invalid flags & unsupported `--json` combos (`status --unknown-flag`, `--bad-option`, `menu --json`, `logs --json`) | Expected: exit `2`, empty stdout, clean usage/error stderr, no traceback. Observed: all 4 exited `2` with clean usage stderr and empty stdout. | PASS |
| Gate 3 (`P03-S03`, `#17`) + Reproducible Build | Consecutive `scripts/build-release.sh` runs produced identical SHA-256 `4ac3782eb8d5b55571395e8487e968e3476c42fa9ee7e8b87af43f7224005df8` from `VERSION=v0.1.0-rc.1`; staged `install.sh --uninstall` removed bin/lib/units and preserved `config.json` | Conflicting regular file at `$DESTDIR/usr/local/bin/frodo-wifi` during `DESTDIR=... sh install.sh --uninstall` | Expected: exit non-zero and leave conflicting file untouched. Observed: exited `1` (`Existing command conflicts ... refusing to remove it.`) with `custom-binary` preserved verbatim. | PASS |
| Software Audit (`P03-S04`, `#18`) | `unittest` (`47 tests OK` in `1.557s`), `sh tests/test-install.sh` (`Offline staged install and uninstall passed`), `test_systemd.py --unit ...` (`OK`), `uvx ruff check`, `shellcheck`, remote CI (`48548788588`, `48549111985` `success`) | Covered by Gate 1–3 known-bad controls + `test-install.sh` checksum mismatch (`Release checksum mismatch`) and `test_systemd.py` missing `ProtectSystem=` | Expected: all negative controls reject cleanly and all 47 unit tests, staged install/uninstall, linters, and remote CI pass. Observed: all passed. | PASS |
| `M1` External Qual (`P03-S05`, `#19`) | Not run (requires authorized Linux Wi-Fi host with physical WPA3-SAE adapter) | — | Issue `#19` remains `OPEN` (`blocker_type: External qualification`). | OPEN |
