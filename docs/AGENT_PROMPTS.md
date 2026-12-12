# Starter prompts for the five laptops

Each participant runs two agents in separate worktree folders. Use [the team plan](PROJECT_PLAN.md) to create the branch and folders first. The **owner brief** is for the person coordinating that laptop. Paste **A** and **B** into separate agent chats. If you reuse a prompt after a merge, tell the agent which acceptance item still needs work.

Paste this paragraph above each agent prompt:

```text
Read README.md, docs/PROJECT_PLAN.md, and the existing files for this task. Run git status --short --branch and verify you are in your assigned worktree. Keep shared contracts intact and edit only your assigned files. Use the existing Python/Flask/Jinja setup, fictional demo data and the selected scenario. Prefer readable functions and small changes. Explain how I can verify your changes. Run the relevant checks, commit your own files on your assigned local branch, and tell me the commit hash, checks, and any open issue. Leave merging and publishing to the human owner.
```

## Person 1 · Mede · shared app and integration

**Owner brief:** “I own `Mede`, `app.py`, setup, docs and feature registration. My base must start on a fresh machine, show a coherent overview and give each person a working route to extend. Before integrating, I will have both agents check the existing starter and agree on the snapshot fields. I review changes to shared contracts with the affected feature owners. I merge my two agents, then the four teammates’ branches.”

**A · Shared time model · `agent/p1-core`**

```text
My portion is the shared clock and team fixtures. Own core/ only. Inspect the base first and extend it only where the documented contract or an agreed change needs work. Preserve TEAMS, the Team fields key/city/zone/start_hour/end_hour, and get_snapshot(key) returning an aware UTC datetime. Keep overlap, closing, and overtime deterministic on the same demo day. Check one scenario in every city and the case where a shift is ending. Explain how to add a city without changing four feature pages. Pass the verified data contract to Mede. Leave the feature modules, app.py and the presentation files to their owners.
```

**B · Shared browser UI · `agent/p1-ui`**

```text
My portion is the shared overview and shell. Own templates/ and static/ only. Inspect the existing base and improve only unfulfilled acceptance items. Keep a readable black-and-white layout, a recognizable monochrome sun for Golden Hour, and text labels for statuses. Preserve the active scenario through navigation and the base template's title/content blocks. Verify all five navigation links, narrow-screen reading order, visible keyboard focus and the selected scenario label. If a new template value is essential, ask Mede to add it in app.py or coordinate it with the core owner. Summarize the template contract for the other four developers.
```

## Person 2 · shifts and overtime

**Owner brief:** “I own `/shifts`. I will agree clock event fields and helper names with both agents, then test duplicate clicks, a near-end reminder, and overtime after the scheduled shift. I will check the page resets cleanly for the next judge.”

**A · Calculations · `agent/p2-logic`**

```text
Implement the shift domain in features/shifts/domain.py. You may add a small unittest in features/shifts/test_domain.py if it catches a specific calculation regression. Use the common Team and snapshot API. Agree a simple function signature with the page owner for deriving clocked-in status, a clock-out reminder and overtime minutes from local shift boundaries and a short list of clock events. Handle duplicate in/out clicks and time after clock-out consistently. Demonstrate the result at shift end and 20 minutes beyond it. Send the interface and examples to the owner.
```

**B · User flow · `agent/p2-ui`**

```text
Own features/shifts/__init__.py and features/shifts/templates/ only. Extend the existing /shifts Blueprint. Integrate the agreed domain.py functions, keeping demo events local to the current session. Let the judge clock in, clock out, read a reminder and see overtime freeze on clock-out. Provide a reset and preserve the scenario parameter on actions. Use the shared base template. Coordinate the function signature with Person 2 while the other agent builds it. Trace one judge's click sequence and report what the screen shows.
```

## Person 3 · golden hour planner

**Owner brief:** “I own `/planner`. My flow lets a judge choose teams, see their common working window, and preview a meeting that fits. I will check both the overlap and empty-result examples.”

**A · Scheduling · `agent/p3-logic`**

```text
Own features/planner/domain.py and, if useful for an edge case, features/planner/test_domain.py. Agree a simple function that accepts teams, an aware reference instant and a duration. Build each team's local shift for the relevant date, convert boundaries to UTC and intersect the intervals. Return a candidate that fits or an explicit no-slot result. Supply examples for a valid slot and a duration longer than the shared window. Use datetime and zoneinfo, with no external calendar service. Give the owner the input and result shapes.
```

**B · Planner UI · `agent/p3-ui`**

```text
Own features/planner/__init__.py and features/planner/templates/. Extend the registered /planner page so a judge can select teams and a meeting duration and see the proposed slot in each selected city. Mark the golden hour with a monochrome sun and a text label. Show a clear message if no slot fits. Use the agreed domain result, the shared scenario selector and base template. A meeting preview is sufficient for the demo. Verify the form and empty state after integrating the logic commit.
```

## Person 4 · quiet-time message delivery

**Owner brief:** “I own `/messages`. I will test normal delivery to a working recipient, queuing outside working hours, and an urgent exception for the same recipient. The judge should see what changed and when the recipient would receive the message.”

**A · Delivery rules · `agent/p4-logic`**

```text
Own features/messages/domain.py and optionally features/messages/test_domain.py. Agree a function that takes a recipient Team, UTC send time and explicit urgency. Return a simulated delivery time, status and reason. A routine message outside the recipient's shift waits for their next scheduled start. An explicitly urgent message is eligible immediately. Use recipient-local time for boundaries, including the end-of-shift edge, and agree the demo schedule's days with Person 4. Give examples of all three outcomes; keep network and storage out of the function.
```

**B · Composer and queue · `agent/p4-ui`**

```text
Own features/messages/__init__.py and features/messages/templates/. Build a demo composer with recipient, message and an explicit urgent toggle. Keep sent/queued items in the browser's demo session and show the recipient's local delivery time and reason. Use the shared base and preserve the selected snapshot. Make the ordinary versus urgent comparison easy to reproduce with a reset. Use the domain contract agreed with Person 4. This page simulates notifications within the app.
```

## Person 5 · handoff and 24-hour digest

**Owner brief:** “I own `/handoff`. I will show a small set of factual updates from the last 24 hours, one next action, and a named person accepting it. I will ask another person to find the next step from the handoff alone.”

**A · Digest and handoff rules · `agent/p5-logic`**

```text
Own features/handoff/domain.py and optionally features/handoff/test_domain.py. Create a few fictional, timestamped engineering updates with an owner, observed fact and next action. Agree a function that selects items from the 24 hours ending at the aware demo snapshot; exclude future and stale entries. Make handoff acknowledgment safe to repeat and preserve the original note. Include an example item from outside the window. Return plain Python data to the UI owner so they can show the same update in two time zones.
```

**B · Digest and acknowledgment screen · `agent/p5-ui`**

```text
Own features/handoff/__init__.py and features/handoff/templates/. Extend /handoff with a short, scannable digest, a visible next action and an Accept handoff button. Display the incoming engineer's local time and whether ownership has been acknowledged. Keep acknowledgments in the demo session with a reset. Use the shared base, selected scenario and the domain data agreed with Person 5. Verify the next engineer can answer 'What should I do next?' without messaging the previous engineer.
```

## If two agents need the same file

Pause the second edit and send the proposed change to the named owner. If a new shared helper is genuinely needed, Mede updates the contract once, shares its commit hash, and helps affected branches integrate it. Each participant reviews their two commits and runs their page before asking Mede to merge.
