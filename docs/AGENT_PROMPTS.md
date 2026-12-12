# Agent assignments for the 10 AM demo

Each participant owns one result. Open two AI chats in the worktrees described in the [team plan](PROJECT_PLAN.md). Give each chat the common prompt and its own block below. If you have one AI available, give it both blocks for your person and ask it to complete A before B on your feature branch.

~~~text
Read README.md and docs/PROJECT_PLAN.md, especially the shared example, snapshot keys and session fields. Check your branch with git status --short --branch. Implement the assignment below for the two-minute laptop demo. Use Flask, Jinja templates, the existing styles and fictional data. Keep your changes in the named files. Agree on the small Python function inputs and outputs with your partner before coding. Run a focused check and the available starter tests. Commit your changes locally and give the owner the hash, checks and one way to verify the result. The human owner merges and publishes.
~~~

## Person 1 · Mede · shared demo and integration

**Owner check.** Start Flask, choose Ana, reset and see 15:55. Visit every page. After the other merges, reset from Report and run the entire story a second time. Coordinate the shared clock, commit and branch name with all owners first.

**Agent A · clock and reset · `agent/p1-core`**

~~~text
Own core/, app.py and tests/test_demo_reset.py. Add the three guided snapshots and the demo_phase session behavior from the plan. Preserve the existing starter scenarios, login, Blueprint endpoints and tests. Implement POST /demo/reset with endpoint reset_demo. Preserve the signed-in account, clear feature values, set planning and redirect to Overview. Pass the current scenario key to templates and keep guided navigation in sync when a feature advances the clock. Verify scenario fallback plus a reset from morning with populated feature state. Share the route and clock contract with Agent B and the four owners.
~~~

**Agent B · shared UI · `agent/p1-ui`**

~~~text
Own templates/ and static/. Keep Continue as Ana and the monochrome navigation. Add a visible Reset demo form posting to reset_demo on each signed-in page through base.html. On Overview show the guided start and clear links to Planner, Shifts, Messages and the daily report at the existing handoff route. Keep the starter scenario selector usable. Use the existing navigation and template values; coordinate any new value with Agent A. Verify reset is reachable from all four feature screens after both commits are merged.
~~~

## Person 2 · Shifts · wrap-up reminder

**Owner check.** From Reset open Shifts, simulate five minutes, clock out, refresh and revisit. The reminder fires once and overtime stays at five.

**Agent A · shift rules · `agent/p2-logic`**

~~~text
Own features/shifts/domain.py and tests/test_shift_demo.py. Start the guided example with Ana clocked in for her 09:00–17:00 shift. Model one fictional 17:00–17:05 work-tab interval. Compute active minutes and determine when to show one reminder. Compute overtime from the clock-out instant relative to scheduled shift end. Before clock-out, recorded overtime is zero. Repeat the simulation and clock-out to verify the same five minutes cannot be counted twice. Give Agent B the function signatures and expected results.
~~~

**Agent B · Shifts screen · `agent/p2-ui`**

~~~text
Own features/shifts/__init__.py and its templates/. Preserve the starter shift preview. Add buttons for Simulate 5 minutes in a work tab after shift and Clock out. Use Agent A's rules, save the agreed shift session fields, and set demo_phase to after_five when the simulation runs. Show a private in-app reminder and separate labels for simulated activity and recorded overtime. Use POST then redirect so refresh does not replay a reminder. Verify Report can read five recorded minutes after clock-out.
~~~

## Person 3 · Planner · protect focus time

**Owner check.** The three-city, 30-minute slot starts at 16:00 in Cluj. Add Ana’s focus block and it moves to 16:30. Read the corresponding Berlin and New York times aloud.

**Agent A · scheduling rules · `agent/p3-logic`**

~~~text
Own features/planner/domain.py and tests/test_planner_demo.py. Use the three existing teams, their local shifts and the fixed demo date. Find the earliest 30-minute slot shared by all three after the guided start. Exclude Ana's 16:00–16:30 local focus block when enabled. Compare aware instants and return a start/end pair or an empty result. Check both cases against the three-city table in the plan. National-holiday support is a follow-up after rehearsal.
~~~

**Agent B · Planner screen · `agent/p3-ui`**

~~~text
Own features/planner/__init__.py and its templates/. Render the first available 30-minute meeting for Ana, Luca and Sam with a sun and three labeled local ranges. Let the judge apply or remove Ana's focus block, storing focus_enabled in the session. Recompute on each change. Show a readable empty state if no slot fits. Use the domain helper and shared demo date. Keep the form small enough to operate in the first 35 seconds.
~~~

## Person 4 · Messages · protect the evening

**Owner check.** After clock-out send all three samples. Two are queued and one shows an immediate alert. Click Next workday twice or refresh. The morning inbox still contains exactly two routine items.

**Agent A · delivery rules · `agent/p4-logic`**

~~~text
Own features/messages/domain.py and tests/test_message_demo.py. Define three fixed fixtures with IDs email, teams and urgent using the names and priorities in the plan. Sending a routine item after shift queues it for Ana's next scheduled local start. The top-priority alert gets immediate status. On next workday release queued items into the morning batch once. Use one status per fixture ID and cover repeated send and release actions. Expose data that Agent B can render and Person 5 can count.
~~~

**Agent B · Messages screen · `agent/p4-ui`**

~~~text
Own features/messages/__init__.py and its templates/. Build three one-click send controls for the fictional email and Teams items. Separate the demo sender's queue preview, Ana's immediate alert and her morning inbox. Display the release time in Cluj time. Add Next workday to release routine items and set demo_phase to morning. Write message_status as specified in the plan and use POST then redirect. Preserve the existing read-only scenario preview when entering the starter directly. Check that repeated clicks do not duplicate any item.
~~~

## Person 5 · Report and rehearsal

**Owner check.** After the morning release open Report. It still says Wednesday, lists one completed task, five minutes of overtime, two routine interruptions avoided and one urgent alert. On a fresh reset, counters read zero. Time two runs on the presentation laptop and report any broken click to its owner.

**Agent A · report data · `agent/p5-logic`**

~~~text
Own features/handoff/domain.py and tests/test_report_demo.py. Build a small Wednesday summary for Ana with one labeled fictional completed task and the three counters from the plan. Read shift_overtime_minutes and message_status supplied by the calling route. Count a routine item once whether queued or released. Return zero for missing action data. Test the empty, after-clock-out and after-morning examples with ordinary dictionaries while other features are being built. Give Agent B the result fields.
~~~

**Agent B · report page and walkthrough · `agent/p5-ui`**

~~~text
Own features/handoff/__init__.py and its templates/. Keep the existing /handoff endpoint and sample case. Add a short dated daily summary using Agent A's results. Label the fictional task, recorded overtime, routine interruptions avoided in the demo and urgent alerts delivered. Keep the Wednesday date when viewed on Thursday. Run the presentation script with the owner after integration and give Mede the first failed step, expected result and observed result, or the successful run time. Leave historical productivity charts for after a successful rehearsal.
~~~
