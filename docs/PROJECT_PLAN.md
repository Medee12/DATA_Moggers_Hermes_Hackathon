# Golden Hour team plan

Golden Hour helps a Siemens engineer see when colleagues in other time zones are working, leave on time, and hand over a task without prompting an off-duty colleague to check their phone. The hackathon version runs locally with fictional teams and a fixed demo day. The plan is a starting point the team can change together.

The **golden hour** is the intersection of the selected teams’ working hours. A sun marks that window. **Quiet hours** belong to the recipient. **Overtime** is time actually worked beyond a scheduled shift. The UI uses black and white throughout. A reminder, an urgent message and a queued message should each have a text label so the distinction survives without color.

## Five owners

| Person | Local branch | Owned work | A judge should be able to… |
| --- | --- | --- | --- |
| **1 · Mede, lead** | `Mede` | Provide the runnable Flask app, shared clock and team fixtures, monochrome layout, overview, navigation, four feature entry points, documentation and integration. | Start the app, switch scenarios, and explain how three teams can see different local times at the same instant. |
| **2 · Shifts** | `feature/shifts` | Implement clock-in, clock-out, a reminder near shift end and personal overtime in `features/shifts/`. | Clock an engineer in and out, see overtime in minutes, and repeat the demo without accidentally adding a second shift. |
| **3 · Planner** | `feature/planner` | Build the team selector, shared-hours calculation and a demo meeting preview in `features/planner/`. | Pick two or three teams, see the same proposed slot in each city, and understand when there is no overlap. |
| **4 · Messages** | `feature/messages` | Implement simulated delivery, quiet-time queuing and an explicit urgent exception in `features/messages/`. | Send a routine message to an off-duty recipient, see its next local delivery time, then compare an explicitly urgent message. |
| **5 · Handoff** | `feature/handoff` | Build a short digest of the past 24 hours and a handoff acknowledged by the next shift in `features/handoff/`. | See what changed, who owns the next action, and whether the receiving colleague has accepted it. |

Each teammate owns one complete, clickable flow. Mede also owns the contracts and merges. Agents A and B on each laptop take the two distinct assignments in [Agent prompts](AGENT_PROMPTS.md). The pages for people 2–5 in Mede’s base are starting points for those four owners.

## How the pieces fit together

- `app.py` creates the Flask app and connects each feature to its URL. Mede owns it. Flask renders the browser pages locally. Jinja templates combine HTML with values supplied by Python.
- `core/demo.py` exposes `TEAMS` and `get_snapshot(key)`. A `Team` has `key`, `city`, `zone`, `start_hour`, and `end_hour`. `get_snapshot` returns one timezone-aware UTC instant. Read this file before writing feature logic.
- The demo day is Wednesday, 9 December 2026. Preserve `?scenario=overlap`, `closing`, or `overtime` when navigating or submitting a form. Each new screen must use the same selected snapshot. Convert that instant to the team’s IANA zone with Python’s `zoneinfo`.
- Each existing `features/<name>/__init__.py` exports a Flask Blueprint called `bp`. Mede registers it at `/shifts`, `/planner`, `/messages`, or `/handoff`. Keep the registered endpoints. Put feature-specific Python calculations in `features/<name>/domain.py` and HTML in `features/<name>/templates/<name>/`. Use `{% extends 'base.html' %}` with the `title` and `content` blocks.
- Hardcode fictional data. Keep actions local to the demo session and resettable. Any new server process, database, external calendar, real notification delivery or integration with Siemens systems is a separate scope decision for the team.
- For an interface change, tell the feature owner and Mede the function name, inputs and output before changing a shared file. For a planning change, edit this guide alongside the affected code once the team agrees.

## Working together with Git

**Mede owns the integration branch.** The starter was committed locally before GitHub authentication. The configured `origin` points to the team's repo. When Mede is ready to publish from her own terminal, first check what is on GitHub:

```sh
git switch Mede
git fetch origin
git branch -r
```

If the fetch fails, sign in with the GitHub account that has access and repeat it. After a successful fetch, use the matching case:

- **Empty remote** (no remote branches listed): the local starter is ready to push.
- **Existing `origin/main`**: to make the starter a descendant of the team's existing work, run `git rebase --onto origin/main --root Mede` **once, before the first push of this independently created starter**. This changes only the local `Mede` history. If the default branch has another name, substitute that branch.
- **Existing `origin/Mede`**: inspect its commits with `git log --oneline origin/Mede`. If this independently created starter should extend that work, use `origin/Mede` as the base in the one-time rebase above.

If Git reports a conflict such as an existing README, edit the file to keep both teams' intended content, run `git add <resolved-file>`, then `git rebase --continue`. Use `git rebase --abort` to return to the original local starter if needed. Run the README's checks after resolving conflicts. When ready, publish only the integration branch:

```sh
git push -u origin Mede
```

Teammates can now branch from `origin/Mede`. If the GitHub repo was completely empty, this first published branch may become its default. Decide on `main` together before the eventual final pull request.

**On each teammate’s laptop**, the feature owner opens a terminal in their clone. Here is the full example for Person 2. Substitute the corresponding feature name and person number for people 3–5.

```sh
git clone https://github.com/Medee12/DATA_Moggers_Hermes_Hackathon.git
cd DATA_Moggers_Hermes_Hackathon
git fetch origin
git switch -c feature/shifts origin/Mede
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
git diff --stat origin/Mede...HEAD
```

Run the app using the README and test the person’s acceptance item in the table. When ready to share, the owner can push just their feature branch, e.g. `git push -u origin feature/shifts`, and open a pull request with **base `Mede`**. Include the click sequence and test result. For Person 1’s own agent branches, Mede merges into `Mede` and runs the same check there.

**For the team demo**, Mede reviews and integrates one feature at a time into `Mede`, tests its page and the overview, then takes the next feature. A conflict means Git found two edits to reconcile. The branch owner inspects `git status`, keeps the intended behavior in each affected file, runs the checks, then stages the resolved files and commits the merge. Mede handles conflicts involving shared code. Once all five owners are happy with the demo, Mede can open the final pull request from `Mede` into `main`.

## Combined demo once the features land

1. Pick **Overlap** and show the same instant in each team’s local time. Plan a short conversation within the golden hour.
2. Switch to **Closing**, hand over a task and clock out. Show who accepted the next action.
3. Use **Overtime** to demonstrate the personal overtime counter and queue a routine message for an off-duty recipient. Show its recipient-local delivery time.
4. Ask the receiving judge to identify the next action without contacting the person who clocked out. Count any after-hours interruptions during the demo. This is something the team can observe directly.
