# Hardening H13 Report: Desktop app expiry becomes a build-time setting

**Spec:** [hardening_H13_spec.md](hardening_H13_spec.md) (approved 2026-11-27)
**Result:** complete. Full suite **1206 passed, 7 skipped, 0 warnings** (baseline 1193 passed). Verification builds
passed.

---

## 1. What changed

- `src/build_info.py` (new): `write_build_info(directory, expires_on)`, `read_expiry(bundle_dir)`,
  `is_expired(bundle_dir, today)`; `build_info.json` holds `{"expires_on": "YYYY-MM-DD" | null}`.
- `Stet.spec`: reads `STET_EXPIRES` (unset or empty = no expiry), writes `build/stet_build_info/build_info.json`,
  bundles it at the bundle root, prints "Stet build: expiry …". An invalid date stops the build.
- `desktop_app.py`: `_check_system_requirements()` uses `is_expired(sys._MEIPASS, today)`; the hard-coded
  2026-05-01 date is gone. Notice window and development behaviour unchanged.
- `docs/BUILD_WINDOWS.md`: how to set a date (PowerShell, cmd, macOS); troubleshooting row updated.

## 2. Tests

`tests/test_build_info.py` (13): date round trip; `None`/empty/blank → no expiry; missing file → no expiry; three
invalid dates → `ValueError` naming `STET_EXPIRES`, no file written; three unreadable files → no expiry;
`is_expired` the day before, on and after the date; no date → never expired.

## 3. Verification (macOS, 2026-11-27)

| Build | Result |
|---|---|
| no `STET_EXPIRES` | built; "expiry none"; bundled `build_info.json` = `{"expires_on": null}` (read from the built `dist/Stet` archive); not expired |
| `STET_EXPIRES=2026-05-01` | built; bundled date 2026-05-01; `is_expired` today → true |
| `STET_EXPIRES=31/03/2027` | build stopped: "STET_EXPIRES must be a date like 2027-03-31" |

The final build in `dist/` is the no-expiry one. Opening the app window was not checked (owner).

## 4. Deviations from the spec

None.

## 5. Related observations (not fixed — out of scope)

- The expired-notice window still shows a placeholder contact (`georgii@example.com`).

## 6. What to watch next

- Code signing remains open in the roadmap's [before sharing builds](../agentic_stet_roadmap.md#before-sharing-builds-with-others)
  list, waiting on the owner's Apple Developer membership.
