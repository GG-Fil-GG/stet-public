# Hardening H13 Spec: Desktop app expiry becomes a build-time setting

**Status:** Approved 2026-11-27
**Plan:** [Post-Stage-1 hardening plan](../hardening_plan.md) (fix milestone after the track closed) ·
[roadmap: before sharing builds](../agentic_stet_roadmap.md#before-sharing-builds-with-others)
**Origin:** [Stage 2 M4 report §5](stage2_M4_report.md). Owner decision 2026-11-27: "Build-time setting: no expiry
by default, a date only when building for testers".

---

## 1. Goal

A packaged desktop app has no expiry unless the person building it sets one. Builds for testers can still carry a
date.

## 2. Findings (checked 2026-11-27)

- `desktop_app.py` `_check_system_requirements()`: in a packaged build, compares today with a hard-coded,
  hex-written date (2026-05-01); after it, `_show_license_notice()` shows a "This beta version has expired" window
  and exits. Development runs (`python desktop_app.py`) are never restricted.
- The date has passed, so every fresh build of `Stet.spec` shows the notice.
- No test covers the check. `docs/BUILD_WINDOWS.md` mentions the notice in its troubleshooting table.
- `Stet.spec` is a Python file run by PyInstaller; it can read an environment variable and add a generated file to
  the bundle (`datas`).

## 3. Scope

- `src/build_info.py` (new):
  - `write_build_info(directory, expires_on)`: writes `build_info.json` with `expires_on` (`YYYY-MM-DD` or `null`);
    an invalid date raises `ValueError`, so the build stops with a clear message.
  - `read_expiry(bundle_dir)`: the date from `build_info.json`, or `None` when the file or the date is missing.
    An unreadable or invalid file is logged and treated as no expiry.
  - `is_expired(bundle_dir, today)`: true only when an expiry date is set and `today` is after it (the date itself
    is the last valid day, as now).
- `Stet.spec`: reads `STET_EXPIRES` from the environment (unset or empty = no expiry), writes `build_info.json` under
  `build/`, bundles it, and prints the expiry it used.
- `desktop_app.py`: `_check_system_requirements()` uses `is_expired(sys._MEIPASS, date.today())`; the hard-coded
  date is removed. The notice window and development behaviour are unchanged.
- `docs/BUILD_WINDOWS.md`: how to set a date (`set STET_EXPIRES=2027-03-31` / `$env:STET_EXPIRES=...` before
  `pyinstaller Stet.spec`), and the troubleshooting row updated. macOS: `STET_EXPIRES=2027-03-31 pyinstaller
  Stet.spec`.

### Tests (`tests/test_build_info.py`)

- Written date read back; `null` and missing file → no expiry; invalid date → `ValueError` on write, no expiry on
  read (bad file); `is_expired` before, on and after the date; no date → never expired.

### Verification

- Build `Stet.spec` without `STET_EXPIRES` and with a past date; check the bundled `build_info.json` and
  `is_expired` on it. (Opening the app window is left to the owner.)

## 4. Out of scope

- `stet-mcp` (no expiry, M4 decision); the text of the notice window; code signing (roadmap list, waiting on the
  owner's Apple Developer membership); other changes to `desktop_app.py` or `Stet.spec`.

## 5. Acceptance

- New tests pass; full suite green, 0 warnings (baseline 1193 passed, 7 skipped).
- Verification above passes.

## 6. Deliverables

- `src/build_info.py`, `Stet.spec`, `desktop_app.py`, `docs/BUILD_WINDOWS.md`, tests.
- `docs/specs/hardening_H13_report.md`; hardening plan row H13; roadmap list status; glossary (`build_info.json`,
  `STET_EXPIRES`); decision log entry.
