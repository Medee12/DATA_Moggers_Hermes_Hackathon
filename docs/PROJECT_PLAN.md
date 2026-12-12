# Golden Hour team plan

## Current Factory Test flow

Person 5's Factory Test is separate from Team updates. After an explicit clock-out, **My shift** links to the final report. Opening the report enables a prompt to choose another city company and send the completed tasks plus the fictional Factory Test incident, cause, next actions and responsible people. Private overtime and work-hour history are excluded. The sender can leave without waiting for confirmation.

The handoff is an ordinary in-app message using the existing delivery policy. An off-duty recipient receives it upon clock-in; until then, only the sender sees its queued status. The recipient acknowledges receipt on **Handoff & report**, and both parties see the saved acknowledgment when reopening or refreshing that page. Other companies cannot view or acknowledge it. One handoff per sender and report day prevents duplicate sends. Global reset clears the handoffs and their messages together.

For rehearsal, follow the current [README walkthrough](../README.md#try-the-current-app), including Ana → New York for immediate delivery and Sam → Berlin for next-shift delivery. The sections below retain the original kickoff plan; the README team-progress table describes the implemented app.

## Finish line for 10 AM

Run one local Flask app on the presentation laptop. A judge can move a meeting, trigger a simulated after-hours reminder, clock out, and watch two routine messages wait until morning while one urgent alert gets through. Reset and repeat the same story in two minutes. The starter already has one-click profiles, three local clocks, a basic overlap calculation and four feature previews. The interactions below are the work for tonight.

## From kickoff to presentation

| When | Who | Done when |
| --- | --- | --- |
| First 15 minutes | All five | Run the [README quickstart](../README.md), choose Ana and open every page. Agree on the examples below. Pick worktrees and paste the [agent assignments](AGENT_PROMPTS.md). |
| Next 60–90 minutes | Each owner in parallel | Each pair builds one working screen or shared component. Logic agents can test plain Python examples while UI agents build forms around the agreed outputs. Person 1 shares the clock and reset commit first. |
| Next 30 minutes | Owners and Mede | Owners combine their two commits and show their acceptance check. Mede integrates shared changes first, then Planner, Shifts, Messages and finally Report, which reads the other features’ results. Run the starter tests after each merge. |
| Final 30 minutes tonight | Person 5 leads, Mede drives | On the presentation laptop run the full story twice from Reset, once with another teammate clicking. Check the numbers below. Freeze the working version and record its commit hash. |
| Before 10 AM | Presenter | Start Flask, open the local URL, sign in as Ana, reset and leave the browser ready. Keep the Flask terminal open. |

If time gets tight, keep the focus-block move, the wrap-up reminder and the morning batch. Use the existing handoff case and a text summary. After a successful rehearsal the backlog is national-holiday selection and skipping days off, multi-app/tab simulated intervals, and the detailed report (busiest completion hour, tasks per clocked hour against three prior workdays, cumulative overtime). Live desktop or browser monitoring, system notifications, mobile, account credentials and service integrations are future product work.

## Shared example and expected results

Use a fictional Wednesday, 9 December 2026. All three employees work 09:00–17:00 in their local time zones. Compare timezone-aware instants. Keep local dates on screen.

| Action | Expected result |
| --- | --- |
| Start the guided demo at 15:55 Cluj. Search the day for the first 30-minute slot for Ana, Luca and Sam. | Cluj 16:00–16:30, Berlin 15:00–15:30, New York 09:00–09:30. |
| Add Ana’s focus block, 16:00–16:30 Cluj. | The meeting moves to 16:30–17:00, 15:30–16:00 and 09:30–10:00 respectively. Every participant still finishes by shift end. |
| Click **Simulate 5 minutes in a work tab after shift**. Ana was clocked in for the demo shift. | Advance to 17:05 Cluj. Show five simulated active minutes and one private in-app reminder. Clock out at 17:05 to record five overtime minutes. Repeated clicks keep these totals. |
| Send Ana the routine **Test results** email, routine **Handoff notes** Teams message and top-priority **Service outage** Teams alert. | Two queued for Thu 10 Dec at 09:00 Cluj, one immediate alert. Show the queue as a demo preview and keep routine items out of Ana’s alerts. |
| Click **Next workday**, then open Report. | Both routine items appear in the morning inbox exactly once. The dated Wednesday report shows one fictional completed task, five overtime minutes, two routine interruptions avoided and one urgent alert delivered. |
| Click **Reset demo** from any page. | Keep the selected profile, return to the start, clear the focus block, clock-out and inbox. A second run produces the same results. |

## Contracts for parallel work

- **Mede owns the clock.** Keep `TEAMS`, `local_shift`, `get_snapshot` and the three starter scenarios. Add snapshot keys `planning` (15:55 Cluj), `after_five` (17:05 Cluj) and `morning` (Thu 09:00 Cluj). Store the current guided snapshot in `session["demo_phase"]`. Keep existing scenario URLs working. New feature routes use `get_snapshot(session.get("demo_phase") or scenario)` with the requested scenario key or the starter default. Reset starts `planning`. Navigation and POST redirects carry the current phase.
- **Small session values only.** Planner owns `focus_enabled` (boolean). Shifts owns `shift_active_minutes` and `shift_overtime_minutes` (integers) and `shift_clocked_out` (boolean). Messages owns `message_status`, a dictionary from fixture ID (`email`, `teams`, `urgent`) to `queued`, `morning` or `immediate`. Missing entries mean unsent. Save the updated dictionary back to the session after each change. The two time-advance buttons set `demo_phase` to `after_five` or `morning`. Reset clears demo values and preserves `account`.
- **Report reads the same session.** Use zero for missing counters. Count IDs with status `queued` or `morning` as routine interruptions avoided in this scenario, and `immediate` as urgent alerts delivered. Keep the report labeled **Wednesday 9 December** when it is opened on Thursday. Overtime comes from clock-out. Work-tab minutes describe only the simulated activity.
- **File ownership.** Mede owns `app.py`, `core/`, shared `templates/` and `static/`. People 2–5 own `features/shifts/`, `features/planner/`, `features/messages/` and `features/handoff/` respectively. Keep the existing Blueprint routes. Each owner may add a uniquely named test under `tests/`. Coordinate shared-file changes through Mede. Use the existing dependencies and session. No separate frontend build is needed.

## Work together with Git

1. On each laptop, clone or open the repository following the README. Fetch and branch from the published `Mede` integration baseline. Person 1 keeps the existing `Mede` checkout. People 2–5 use `feature/shifts`, `feature/planner`, `feature/messages` and `feature/handoff` respectively.
2. Below is a PowerShell example for Person 2. Substitute the person number and feature name. A worktree gives each agent a separate folder. Open one AI chat in each folder, leaving the original checkout for the human owner. If a branch or worktree already exists, reopen it; run `git worktree list` to see its path.

~~~powershell
git fetch origin
git switch -c feature/shifts origin/Mede
git worktree add -b agent/p2-logic ../hermes-p2-logic feature/shifts
git worktree add -b agent/p2-ui ../hermes-p2-ui feature/shifts
~~~

Mede creates her two worktrees from `Mede` with branches `agent/p1-core` and `agent/p1-ui`. For an existing feature branch, switch to it and merge `origin/Mede` before starting new work. Each agent commits only its assignment. Use the README environment setup in any worktree where you will run Flask or tests.

3. In the owner’s original folder, inspect the commits and merge both. Run the tests and the owner’s click check in [Agent prompts](AGENT_PROMPTS.md). Example for Person 2 on Windows:

~~~powershell
git switch feature/shifts
git log -1 --oneline agent/p2-logic
git log -1 --oneline agent/p2-ui
git merge agent/p2-logic
git merge agent/p2-ui
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
git push -u origin feature/shifts
~~~

4. Open a pull request from the feature branch into `Mede`. Include the click sequence, expected result and test output. If the screen depends on Mede’s new clock, fetch and merge the updated `origin/Mede` into the feature branch before its final check. Mede integrates the features in the order above. Publish the rehearsed version to `main` after team sign-off.

## Two-minute presentation script

| Time | Presenter action | What the judge sees |
| --- | --- | --- |
| 0:00–0:35 | “Ana in Cluj needs time with Berlin and New York.” Open Planner. Add her focus block. | One meeting moves by 30 minutes in all three cities. |
| 0:35–1:00 | Open Shifts. Trigger the labeled simulation. Let the judge clock Ana out. | One private reminder and five recorded overtime minutes. |
| 1:00–1:40 | Open Messages. Send the three fixtures. Show the urgent alert, then click **Next workday**. | One immediate interruption. Both routine items arrive at 09:00. |
| 1:40–2:00 | Open the Wednesday report. | “In this example, Ana received the urgent alert and avoided two routine interruptions after work.” |

Use the simulated results as demo evidence. Save the merged hash and a screenshot of the report before the presentation so the presenter can explain the same example if the laptop needs restarting.
