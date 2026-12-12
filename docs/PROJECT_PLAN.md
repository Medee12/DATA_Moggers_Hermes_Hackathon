# Golden Hour team plan

Golden Hour helps a Siemens engineer see when colleagues in other time zones are working, leave on time, and hand over a task without prompting an off-duty colleague to check their phone. The hackathon version runs locally with fictional teams and a fixed demo day. The plan is a starting point the team can change together.

Today the prototype shows the overlap between three fixed shifts, time remaining in a shift, a sample message and a sample handoff. The work below extends those previews. A **golden hour** will mean time all selected employees are working and available for a meeting. **Overtime** uses actual clocked work outside the employee’s schedule. The monochrome UI should label each reminder, queued item and top-priority alert in words.

## Five owners

Each person owns one screen and its demo check. The two work columns can go to separate agents on the owner’s laptop. Use the existing [agent prompts](AGENT_PROMPTS.md) for setup and file ownership, and give each agent the corresponding assignment below.

| Owner and branch | Python and demo data | Screen and interactions | Demo check |
| --- | --- | --- | --- |
| **1 · Mede** · `Mede` | Extend the shared fixtures with employee shifts, IANA time zones, country holiday dates and local focus windows. Supply the same employee schedule to Shifts, Planner and Messages. | Extend Overview to switch between a normal day, a focus block and a holiday. Show the selected employee’s local hours and calendar. Integrate the four feature screens. | Change the scenario once. Open Planner and Messages and verify that both still show the same employee calendar and date. |
| **2 · Shifts** · `feature/shifts` | Record clock-in/out and actual overtime. Sum simulated foreground intervals for work apps, message windows and work tabs outside scheduled hours. Merge overlapping intervals and exclude idle time. | Show after-hours screen minutes by source and one private wrap-up notification when the demo threshold is reached. Offer clock-out and keep recorded overtime separate from screen minutes. | Simulate ten clocked minutes after shift end, six active and four idle. With a five-minute demo threshold, show six screen minutes, one reminder and ten overtime minutes at clock-out. |
| **3 · Planner** · `feature/planner` | For each selected employee, remove national holidays on their local date and subtract focus windows from their shift. Convert the remaining intervals to UTC and intersect them. | Let the user pick employees and a meeting length. Mark a fitting slot with the sun and show it in every selected time zone. Explain when no slot fits. | On the normal day, request a 30-minute meeting. Block the first half of the shared hour and watch the slot move. Apply a holiday to one attendee and show why the group cannot meet that day. |
| **4 · Messages** · `feature/messages` | Queue fictional email and Microsoft Teams items by recipient, priority and arrival time. Release routine items together at the next scheduled shift start, skipping days off and holidays. Deliver top-priority items immediately. | Build a recipient-local morning inbox with source, priority and release time. Let judges send either kind of item and advance to the next shift start. | Send a routine email, a routine Teams message and a top-priority alert after clock-out before a holiday. Only the alert interrupts. Both routine items appear together on the next working morning. |
| **5 · Handoff and report** · `feature/handoff` | Summarize completed tasks for the employee’s local day. Compare today’s completed tasks per clocked hour with their previous three workdays. Use timestamped completions to find their busiest completion hour. Sum recorded overtime for today and the four-workday period. | Show completed work, best working times by the chosen measure, the comparison and clearly labeled overtime totals. Keep the existing handoff case and add a next-action acknowledgment. | Open the report, identify one completed task and its busiest hour, compare today’s rate with the three-day baseline and verify the overtime total from the daily entries. Acknowledge the next action. |

People 2–5 can start with small local examples while Mede prepares the shared scenarios. Shifts supplies clocked intervals to the report. Handoff owns the sample task history. For the report, label the productivity measure as **completed tasks per clocked hour**. Show a tie if hours share the lead and “insufficient data” when a comparison has no clocked time.

## How the pieces fit together

- `app.py` creates the Flask app and connects each feature to its URL. Mede owns it. Flask renders the browser pages locally. Jinja templates combine HTML with values supplied by Python.
- `core/demo.py` exposes `TEAMS` and `get_snapshot(key)`. A `Team` has `key`, `city`, `zone`, `start_hour`, and `end_hour`. `get_snapshot` returns one timezone-aware UTC instant. Read this file before writing feature logic.
- The demo day is Wednesday, 9 December 2026. Preserve `?scenario=overlap`, `closing`, or `overtime` when navigating or submitting a form. Each new screen must use the same selected snapshot. Convert that instant to the team’s IANA zone with Python’s `zoneinfo`.
- Each existing `features/<name>/__init__.py` exports a Flask Blueprint called `bp`. Mede registers it at `/shifts`, `/planner`, `/messages`, or `/handoff`. Keep the registered endpoints. Put feature-specific Python calculations in `features/<name>/domain.py` and HTML in `features/<name>/templates/<name>/`. Use `{% extends 'base.html' %}` with the `title` and `content` blocks.
- Hardcode fictional data. Keep actions local to the demo session and resettable. Any new server process, database, external calendar, real notification delivery or integration with Siemens systems is a separate scope decision for the team.
- For an interface change, tell the feature owner and Mede the function name, inputs and output before changing a shared file. For a planning change, edit this guide alongside the affected code once the team agrees.

## Working together with Git

Run the starter from `main` using the README. Branch new features from `origin/main`. Mede coordinates integration and reviews.

**On each teammate’s laptop**, the feature owner opens a terminal in their clone. Here is the full example for Person 2. Substitute the corresponding feature name and person number for people 3–5.

```sh
git clone https://github.com/Medee12/DATA_Moggers_Hermes_Hackathon.git
cd DATA_Moggers_Hermes_Hackathon
git fetch origin
git switch -c feature/shifts origin/main
git worktree add -b agent/p2-logic ../hermes-p2-logic feature/shifts
git worktree add -b agent/p2-ui ../hermes-p2-ui feature/shifts
git worktree list
```

A **worktree** is a second folder containing its own checked-out branch. Use two agent chats, one opened in `hermes-p2-logic` and one in `hermes-p2-ui`. The participant keeps the original folder for reviewing and merging. These Git commands work in PowerShell, Terminal or Git Bash. If `feature/shifts` already exists locally, use `git switch feature/shifts` to resume. Create the worktrees once and reopen their folders on later runs.

Mede can use the same pattern for follow-up work on her laptop, from her local checkout on `Mede`:

```sh
git worktree add -b agent/p1-core ../hermes-p1-core Mede
git worktree add -b agent/p1-ui ../hermes-p1-ui Mede
```

**After both agents finish**, the feature owner runs the following from the original folder. Review both agents’ changes before integrating. A worktree shares the Git history, so both local commits are already available to merge.

```sh
git status --short --branch
git log -1 --oneline agent/p2-logic
git log -1 --oneline agent/p2-ui
git merge --no-ff agent/p2-logic -m "Merge shift calculations"
git merge --no-ff agent/p2-ui -m "Merge shift screen"
git diff --stat origin/main...HEAD
```

Run the app using the README and test the person’s acceptance item in the table. When ready to share, the owner can push just their feature branch, e.g. `git push -u origin feature/shifts`, and open a pull request with **base `Mede`**. Include the click sequence and test result. For Person 1’s own agent branches, Mede merges into `Mede` and runs the same check there.

**For the team demo**, Mede reviews and integrates one feature at a time into `Mede`, tests its page and the overview, then takes the next feature. A conflict means Git found two edits to reconcile. The branch owner inspects `git status`, keeps the intended behavior in each affected file, runs the checks, then stages the resolved files and commits the merge. Mede handles conflicts involving shared code. Once all five owners are happy with the demo, Mede can open the final pull request from `Mede` into `main`.

## Combined demo once the features land

1. Sign in as Ana and open Overview. Choose the normal day, then try the focus and holiday examples in Planner. Show how a meeting moves or disappears.
2. Clock Ana in. At shift end, play the simulated work-tab activity and idle period. Show the private reminder, clock out and read the recorded overtime.
3. Before Ana’s next workday, send her a routine email, a routine Teams update and a top-priority alert. Advance the demo clock to her next scheduled start and open the morning batch. Count how many items interrupted her time off.
4. Open Ana’s daily report. Point to a completed task, the hour with the most completions, the three-day comparison and total overtime. Hand off the next action so the next shift can continue.
