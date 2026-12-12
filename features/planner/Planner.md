# Planner Package Summary (Person 3 · Agents A & B)

Branch: `Duska`  
Scope: Golden Hour meeting planner — protect Ana's focus time while finding the earliest shared 30-minute meeting across Cluj-Napoca, Berlin, and New York.

## Files Owned and Changed

All changes stay strictly within Person 3's assigned boundaries (`features/planner/` and `tests/test_planner_demo.py`):

- `features/planner/domain.py` (**Agent A · scheduling rules**)
  - Pure, timezone-aware scheduling helpers built on `core.demo.TEAMS`, `local_shift`, and `shared_window`.
  - Constants: `MEETING_DURATION_MINUTES = 30`, `PARTICIPANTS`, `ANA_FOCUS_START = 16:00`, `ANA_FOCUS_END = 16:30`, `DEMO_GUIDED_START = 2026-12-09 13:55 UTC` (`15:55 EET`).
  - Data types: `LocalSlot` and `PlannerResult`.
  - Functions:
    - `find_earliest_slot(search_start, *, teams=TEAMS, duration_minutes=30, focus_enabled=False, extra_blocked=()) -> tuple[datetime, datetime] | None`
    - `plan_meeting(search_start, *, teams=TEAMS, duration_minutes=30, focus_enabled=False, extra_blocked=()) -> PlannerResult`
    - `ana_focus_block(moment) -> tuple[datetime, datetime]`
    - `guided_start_for(moment) -> datetime`
    - `resolve_search_start(phase, snapshot) -> datetime`
    - `subtract_intervals(window, blocked) -> list[tuple[datetime, datetime]]`
    - `project_interval_to_teams(interval, teams=TEAMS) -> tuple[LocalSlot, ...]`
- `features/planner/__init__.py` (**Agent B · Planner Blueprint**)
  - Keeps existing Blueprint name `planner` and prefix `/planner`.
  - `GET /planner` (`planner.index`): resolves `session.get("demo_phase") or request.args.get("scenario")`, computes `plan_meeting(...)`, and renders the page.
  - `POST /planner/focus` (`planner.toggle_focus`): writes `session["focus_enabled"]` (boolean) and redirects (302 PRG) back to `planner.index` preserving the current scenario/phase.
- `features/planner/templates/planner/index.html` (**Agent B · Planner template**)
  - Uses existing monochrome styles from `static/app.css` and `static/sun.svg` (no shared template or CSS modifications).
  - Renders the hero meeting card with sun icon, one-click focus block toggle card, three labeled participant local ranges with local dates, and a readable empty state when no 30-minute slot fits.
- `tests/test_planner_demo.py` (**Tests for Agents A & B**)
  - 9 domain tests covering the three-city table, focus-block shift, empty states, naive datetime guard, demo phases, and Thursday morning.
  - 5 Flask route/session/UI tests covering initial render, toggle persistence, refresh safety, empty states, `demo_phase`, and teammate account views.

## Shared Contracts Respected

- **Session key owned:** `session["focus_enabled"]` (`bool`, defaults to `False`).
- **Clock contract:** reads `get_snapshot(session.get("demo_phase") or request.args.get("scenario"))`. Anchors `planning` / starter default `overlap` at `15:55 Cluj` so the demo works both before and after Mede merges the `planning` snapshot key.
- **No shared files modified:** `app.py`, `core/`, `templates/`, `static/`, and other `features/*/` directories are untouched.

## Expected Demo Results (Wednesday, 9 December 2026)

| State | Ana · Cluj-Napoca | Luca · Berlin | Sam · New York |
| --- | --- | --- | --- |
| Focus block off (`focus_enabled = False`) | `16:00–16:30 EET` | `15:00–15:30 CET` | `09:00–09:30 EST` |
| Focus block on (`focus_enabled = True`, excludes `16:00–16:30 EET`) | `16:30–17:00 EET` | `15:30–16:00 CET` | `09:30–10:00 EST` |
| Near/past shift end (`closing`, `overtime`, `after_five`) | Readable empty state (`No slot available`) | — | — |

## Teammate Verification Steps

1. Run unit tests:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
2. Start Flask locally:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Open `http://127.0.0.1:5000`, sign in as **Ana (Cluj-Napoca)**, and click **Golden hour** (`/planner`).
4. Confirm the first 30-minute slot shows:
   - Cluj-Napoca `16:00–16:30 EET`
   - Berlin `15:00–15:30 CET`
   - New York `09:00–09:30 EST`
5. Click **Add Ana's focus block** and confirm the slot moves to:
   - Cluj-Napoca `16:30–17:00 EET`
   - Berlin `15:30–16:00 CET`
   - New York `09:30–10:00 EST`
6. Refresh the page to verify the focus block stays active; click **Remove Ana's focus block** to return to `16:00–16:30 EET`.
7. Visit `http://127.0.0.1:5000/planner?scenario=closing` to verify the readable empty state.
