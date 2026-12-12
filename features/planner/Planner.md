# Planner Package Summary (Person 3 · Mock Calendar DB & Multi-Calendar Slot Finder)

Branch: `Duska`  
Scope: Golden Hour meeting planner — backed by a local SQLite mock calendar database (no Microsoft Graph / Teams API permissions required), supporting multi-calendar `.ics` and `.json` uploads, national holidays, focus blocks, and conflict-free slot calculation across time zones.

## Files Owned and Changed

All changes stay strictly within Person 3's assigned boundaries (`features/planner/` and `tests/test_planner_demo.py`):

- `features/planner/calendar_db.py` — **Mock SQLite database + `.ics` / `.json` calendar parsers**
  - Uses Python's standard library `sqlite3` (zero extra pip dependencies).
  - Tables: `calendars` (person, city, IANA timezone, shift start/end, source) and `calendar_events` (title, UTC start/end, kind: `meeting` / `focus` / `holiday` / `busy`, enabled).
  - Auto-seeds from `features/planner/seed_calendars.json` on first run into `%TEMP%/golden_hour_planner.db` (overridable via `PLANNER_DB_PATH` env var or `app.config["PLANNER_DB_PATH"]`), keeping `git status` clean.
  - Parses standard RFC 5545 `.ics` files (UTC `Z`, `TZID=...`, folded lines, all-day `VALUE=DATE` holidays) and `.json` calendars (object with metadata + events, or plain event list).
  - Supports uploading one or multiple calendar files at once, merging into an existing person's calendar, loading bundled sample files, adding/deleting individual events, and resetting the mock DB.
- `features/planner/seed_calendars.json` — Default mock DB seed for **Ana (Cluj-Napoca)**, **Luca (Berlin)**, and **Sam (New York)** on Wednesday, 9 December 2026 (including realistic morning/midday meetings plus Ana's toggleable `16:00–16:30` focus block).
- `features/planner/sample_calendars/` — Ready-to-upload demo calendar files:
  - `maya_london.ics` — Maya in London (`Europe/London`, blocks `14:00–14:30 UTC` = `16:00–16:30 Cluj`, shifting the meeting to `16:30–17:00 Cluj`).
  - `elena_madrid.json` — Elena in Madrid (`Europe/Madrid`, blocks `15:15–15:45 CET`, splitting the hour into two 15-minute slots).
  - `pierre_paris_holiday.ics` — Pierre in Paris (`Europe/Paris`, all-day `VALUE=DATE:20261209` National Holiday blocking the workday).
- `features/planner/domain.py` — **Scheduling rules (Agent A + calendar-aware extensions)**
  - Preserves all original helpers (`find_earliest_slot`, `plan_meeting`, `ana_focus_block`, `resolve_search_start`, `subtract_intervals`, `project_interval_to_teams`).
  - Adds `find_available_slots(...)` and `plan_meeting_from_calendars(...)` to compute every conflict-free slot across all selected SQLite calendars (respecting shifts, meetings, focus blocks, and national holidays).
- `features/planner/__init__.py` — **Planner Flask Blueprint (Agent B)**
  - `GET /planner` (`planner.index`) — Renders hero card, focus block toggle, participant/duration/window selector, all open slots, upload form, sample loaders, and per-person busy schedules.
  - `POST /planner/focus` — Toggles `session["focus_enabled"]` (PRG redirect).
  - `POST /planner/filter` — Selects calendars, meeting duration (`15`/`30`/`45`/`60` min), and window (`After demo clock` vs `Full workday`).
  - `POST /planner/calendars/upload` — Uploads one or multiple `.ics` / `.json` files into SQLite and auto-selects them.
  - `POST /planner/calendars/sample` — One-click import of a bundled sample calendar file.
  - `POST /planner/calendars/<person_key>/delete` — Deletes an uploaded calendar.
  - `POST /planner/events/add` & `POST /planner/events/<id>/delete` — Adds or removes a busy event, focus block, or national holiday.
  - `POST /planner/calendars/reset` — Restores the SQLite mock DB to the default Ana, Luca, and Sam seed.
- `features/planner/templates/planner/index.html` — Monochrome Planner UI reusing `static/app.css` and `static/sun.svg`.
- `tests/test_planner_demo.py` — **21 Planner unit tests** (9 domain + 5 SQLite/parser + 7 Flask route/upload/UI tests).

## Shared Contracts Respected

- **Session keys kept small:** `focus_enabled` (`bool`, per plan), plus small UI preferences (`planner_selected`, `planner_duration`, `planner_full_day`). All calendar & event data lives in SQLite, not in the session cookie.
- **Clock contract:** reads `get_snapshot(session.get("demo_phase") or request.args.get("scenario"))`.
- **No shared files modified:** `app.py`, `core/`, `templates/`, `static/`, `README.md`, and `requirements.txt` are untouched.

## Expected Demo Results (Wednesday, 9 December 2026)

| Scenario | Open Slots (Cluj / Berlin / New York / Extra) |
| --- | --- |
| Default 3 calendars, focus off (`30 min`) | `16:00–16:30 EET` / `15:00–15:30 CET` / `09:00–09:30 EST` (plus `16:30–17:00 EET`) |
| Add Ana's focus block (`16:00–16:30 EET`) | Moves to `16:30–17:00 EET` / `15:30–16:00 CET` / `09:30–10:00 EST` |
| Upload/Load `maya_london.ics` (focus off) | Maya's `14:00–14:30 UTC` meeting shifts all 4 cities to `16:30–17:00 EET` / `14:30–15:00 GMT` |
| Upload/Load `elena_madrid.json` | No 30-min slot fits; switch duration to **15 min** -> `16:00–16:15 EET` and `16:45–17:00 EET` |
| Upload/Load `pierre_paris_holiday.ics` | Blocked by Pierre's all-day National Holiday (readable empty state) |
| Select Ana + Luca + **Full workday** | Finds open European daytime slots around their morning/midday meetings (e.g. `10:00–10:30 EET`, skipping `10:30–11:00` standup) |

## Teammate Verification Steps

1. Run the full test suite:
   ```powershell
   .\.venv\Scripts\python.exe -m unittest discover -s tests -v
   ```
2. Start Flask locally:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Open `http://127.0.0.1:5000`, sign in as **Ana (Cluj-Napoca)**, and open **Golden hour** (`/planner`).
4. Verify the 2-minute baseline: `16:00–16:30 EET` / `15:00–15:30 CET` / `09:00–09:30 EST`; click **Add Ana's focus block** -> moves to `16:30–17:00 EET`. Click **Remove Ana's focus block**.
5. Upload one or more files from `features/planner/sample_calendars/` (or click **+ Maya · London (.ics)** / **+ Elena · Madrid (.json)** / **+ Pierre · Paris (.ics)**) and watch available slots recompute immediately from the SQLite mock database.
6. Test changing **Duration** (`15 min`) and **Window** (`Full workday`), then click **Reset mock calendars** to return cleanly to the default 3-person demo.
