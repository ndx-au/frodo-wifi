# Phase Fix Ledger — P01

- **Phase:** `P01` — Core Reliability & Recovery State Safety
- **Pass:** 1
- **Reviewed UTC:** 2026-12-10T12:18:50Z
- **Reviewed revision:** `2fd30f0ed126d96cb5b8c5a9760d990dc19baf25` (`main`, code at `0ffb827d75f19ebc327561722b45e0b636d3b072`)
- **Verdict:** `NEEDS_FIXES`
- **Summary:** `software_findings: 0` · `external_qualification_open: #11 (P01-S05)` · 1 open · 0 verified fixed · 0 regressed

## Slice audit

| Slice | Issue | GitHub state | Tested rev | Status | Notes |
| --- | --- | --- | --- | --- | --- |
| `P01-S01` | `#7` | CLOSED (`completed`) | `0ffb827` | PASS | `app/frodo-wifi` `logs()` empty-journal handling & genuine failure errors verified |
| `P01-S02` | `#8` | CLOSED (`completed`) | `0ffb827` | PASS | `app/settings.py` `decode_ssid()`, `app/recover`, and `app/frodo-wifi` verified |
| `P01-S03` | `#9` | CLOSED (`completed`) | `0ffb827` | PASS | `app/recover` `failed_until` pruning + monotonic/boot_id reboot guard verified |
| `P01-S04` | `#10` | CLOSED (`completed`) | `2fd30f0` (`0ffb827` code) | PASS | Independent Exit Gate 4 audit & known-bad controls passed; closed as `completed` |
| `P01-S05` | `#11` | OPEN | — | BLOCKED (`External qualification`) | Requires authorized standalone `wpa_supplicant` live Linux host smoke test |

## Open findings

- [ ] **F01** (`Blocker`) — **Slice:** `P01-S05` (`#11`) · **Ref:** `ROADMAP.md:14,55` (`M0` External Qualification)
  - **blocker_type:** `External qualification`
  - **First seen:** Pass 1 (`2fd30f0`) · **Last checked:** Pass 1 (`2fd30f0`)
  - **Defect:** `P01-S05` (`M0` external qualification: staged install and live recovery timer smoke test on a standalone `wpa_supplicant` Linux host) has not been executed yet. All `P01` software slices (`P01-S01`..`P01-S04`) have zero software defects and are closed as `completed`, so this is strictly an external hardware/live-host gate (do not run code-fix passes against this item).
  - **Reproduce:** On the development machine, `python3 -I .agents/skills/frodo-wifi-setup/scripts/assess.py` reports `verdict: "blocked"` (`sudo_verified_by_caller: false`, `destination-conflict:/usr/local/bin/frodo-wifi`, `unit-in-use:frodo-network-retry.timer`, `ssh-uses-selected-wifi`, `wpa-control-unverified`). Live-host qualification must run on an authorized standalone `wpa_supplicant` Linux host.
  - **Expected vs observed:** Expected: authorized live install, `check-backend`, `frodo-wifi status`/`scan`/`logs`, `frodo-wifi-recovery.service` + `timer` smoke test, `/run/frodo-wifi/state.json` write under systemd sandboxing, and negative control recorded on `#11`. Observed: `#11` remains `OPEN` awaiting target-host execution.
  - **Required to close:** Execute the `P01-S05` verification procedure on an authorized standalone `wpa_supplicant` Linux host, post redacted evidence on `#11`, close `#11` as `completed`, and re-run `$ndx-verify-phase P01` to clear `P01` and delete `phase-fix-P01.md`.

## Verified fixed (awaiting full phase clearance)

None.

## Exit gate & known-bad control log (Pass 1)

| Gate | Passing check | Known-bad control | Expected vs observed failure | Result |
| --- | --- | --- | --- | --- |
| Gate 1 (`P01-S01`, `#7`) | `logs()` with `returncode=1, stdout='', stderr=''` returned `'No recent Wi-Fi events for this boot.'` | `logs()` with `(rc=2, stderr='Failed to open system journal')`, `(rc=1, stderr='journalctl: invalid option')`, `(rc=2, stdout='', stderr='')`, `(rc=1, stdout='unexpected stdout', stderr='')` | Expected: `RuntimeError` raised on genuine failures. Observed: raised `RuntimeError` in all 4 cases. | PASS |
| Gate 2 (`P01-S02`, `#8`) | `preferred_ssid="Café Wi-Fi"` matched `Caf\xc3\xa9 Wi-Fi` across `list_networks` and `scan_results`, selecting `('bssid', '1', 'dd')` & `('select_network', '1')` | Healthy on `other` (`id=0`, `bssid=aa`) with scan containing `Cafe Wi-Fi`, `Other\xc3\xa9`, `Caf\xff Wi-Fi` | Expected: mismatched SSIDs rejected (`select_network` not called). Observed: zero `select_network` calls. | PASS |
| Gate 3 (`P01-S03`, `#9`) | Expired `failed_until` pruned at `now=1000` (`{'cc': 1050}`); simulated reboot (`saved_ts=10000` -> `now=10`) & `boot_id` mismatch reset stale state and scanned/selected `cc` | A: same-boot active `failed_until` (`t=175` after `cc` failed at `t=130`) skips `cc` for `bb`. B: pre-fix `25fe0ab:app/recover` on `now=10` reboot fixture | Expected: A skips `cc`; B locks out scan/selection. Observed: A selected `bb` only; B returned `[('status',), ('ping',), ('list_networks',)]` with no scan. | PASS |
| Gate 4 (`P01-S04`, `#10`) | `python3 -m unittest discover -s tests -p 'test_*.py' -v` (`32 tests OK`), `sh tests/test-install.sh` (`Offline staged install passed`), `test_systemd.py --unit ...` (`OK`), `uvx ruff check`, `shellcheck`, remote CI (`48543570608`, `48543853426`) | Covered by Gate 1–3 known-bad controls + `test_missing_protect_system_fails_directive_check` + `test-install.sh` checksum/conflict rejection checks | Expected: all negative controls reject cleanly and all 32 unit tests + staged install + CI pass. Observed: all passed. | PASS |
| `M0` External Qual (`P01-S05`, `#11`) | Not run (requires authorized standalone `wpa_supplicant` host) | — | Issue `#11` remains `OPEN` (`blocker_type: External qualification`). | OPEN |
