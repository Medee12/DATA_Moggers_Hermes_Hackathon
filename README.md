# Golden Hour

A monochrome workday dashboard for the Hermes Hackathon, paired with a Chrome/Edge browser extension for Microsoft Teams on the web and a Teams Workflows webhook. An engineer in Cluj can see when colleagues in Berlin and New York are available and how close they are to clock-out. The demo uses fictional schedules and stays on a fixed Wednesday so the judges see the same story at any time of day.

## Build for the 10 AM presentation

Build one laptop demo. Use the existing local Flask web app (`http://127.0.0.1:5000`), HTML/Jinja pages, CSS, and one-click profiles as the full dashboard, and link it to Microsoft Teams in two lightweight ways:

- **Chrome/Edge extension (`extension/`, Manifest V3):** Loaded unpacked in Developer mode. Runs on Microsoft Teams for Web to inject a clock-out/focus reminder banner and pass work-tab activity to the local Flask server via a background service worker.
- **Teams Workflows webhook:** Optional channel webhook so clicking **Send urgent alert** or **Deliver morning batch** posts real Adaptive Cards into a Microsoft Teams channel (falls back cleanly to local-only mode if no webhook URL is set).

Hardcode the employees, calendar, and three incoming messages. Make scheduling, queuing, clock-out, and reset respond to the judge's clicks. Keep a **Simulated** label/fallback for work-tab activity and show reminders inside the app and on Teams Web. Passwords, databases, Microsoft Graph API / Entra ID admin consent, native Teams app sideloading, mobile development, and device-wide tracking can wait.

**Two-minute story.** Ana in Cluj works with Luca in Berlin and Sam in New York. Move a meeting around Ana's focus block. Simulate five minutes in a work tab after her shift (visible in the app and as a banner on Teams Web) and let her clock out. Send two routine updates and one urgent alert (posting the urgent alert to Teams via Workflows). Advance to her next workday to show both routine items arriving together. Close with the observed result: two routine interruptions avoided in this demo.

## Give your AI its assignment

Open the repository in PyCharm and run the starter below. In your AI chat, paste the following and replace the brackets with your row and agent letter.

> I am Person [number], Agent [A or B], working on Golden Hour. Read README.md, docs/PROJECT_PLAN.md and my block in docs/AGENT_PROMPTS.md. Implement my assignment in my assigned worktree. Follow the shared inputs, expected outputs and file boundaries. Run the checks and commit locally. Report the hash and exact steps my teammate can use to verify the result.

| Person | Deliverable by rehearsal | Agent A | Agent B |
| --- | --- | --- | --- |
| 1 · Mede | Demo clock, navigation, reset, `GET /api/status` JSON endpoint, and integrated run | Shared clock and reset | Overview, controls, and `GET /api/status` |
| 2 · Shifts | Work-tab activity (simulated + `POST /api/activity`), reminder, and clock-out | Shift rules and `POST /api/activity` | Interactive shift page |
| 3 · Planner | A 30-minute meeting that moves around Ana's focus time | Slot calculation | Interactive planner |
| 4 · Messages | Two held items, one urgent alert, and Teams Workflows Adaptive Card delivery | Delivery rules and Teams webhook sender (`TEAMS_WEBHOOK_URL`) | Queue and morning inbox |
| 5 · Report, Teams Extension & Rehearsal | Daily summary, Chrome/Edge Teams Web extension (`extension/`), Teams workflow URL, and 2-min walkthrough | Summary totals and report page | `extension/` (Teams Web overlay + service worker) and rehearsal |


Build order, shared data and Git steps · Ten copy-paste assignments

## Run Golden Hour on your laptop in PyCharm

1. **Open the project.** Install Python 3.10 or later and Git. In PyCharm, choose **Clone Repository** (or **Get from VCS**), paste `https://github.com/Medee12/DATA_Moggers_Hermes_Hackathon.git`, and click **Clone**. If you already have the repo, use **File → Open** and select its folder.
2. **Pull the latest starter.** Open the PyCharm terminal under **View → Tool Windows → Terminal** and run:
   ```bash
   git fetch origin
   git switch main
   git pull --ff-only origin main
