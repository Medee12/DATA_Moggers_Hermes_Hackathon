# Golden Hour

A monochrome workday dashboard for the Hermes Hackathon. An engineer in Cluj can see when colleagues in Berlin and New York are available and how close they are to clock-out. The demo uses fictional schedules and stays on a fixed Wednesday so the judges see the same story at any time of day.

## Build for the 10 AM presentation

**Build one laptop demo.** Use the existing Flask app, HTML/Jinja pages, CSS and one-click profiles. Hardcode the employees, calendar and three incoming messages. Make scheduling, queuing, clock-out and reset respond to the judge’s clicks. Label the work-tab activity **Simulated** and show reminders inside the app. Passwords, databases, external APIs, mobile development and device-wide tracking can wait.

**Two-minute story.** Ana in Cluj works with Luca in Berlin and Sam in New York. Move a meeting around Ana’s focus block. Simulate five minutes in a work tab after her shift and let her clock out. Send two routine updates and one urgent alert. Advance to her next workday to show both routine items arriving together. Close with the observed result: two routine interruptions avoided in this demo.

### Give your AI its assignment

Open the repository in PyCharm and run the starter below. In your AI chat, paste the following and replace the brackets with your row and agent letter.

~~~text
I am Person [number], Agent [A or B], working on Golden Hour. Read README.md, docs/PROJECT_PLAN.md and my block in docs/AGENT_PROMPTS.md. Implement my assignment in my assigned worktree. Follow the shared inputs, expected outputs and file boundaries. Run the checks and commit locally. Report the hash and exact steps my teammate can use to verify the result.
~~~

| Person | Deliverable by rehearsal | Two agent assignments |
| --- | --- | --- |
| 1 · Mede | One demo clock, navigation, reset and the integrated run | Shared clock and reset / overview and controls |
| 2 · Shifts | Simulated work-tab activity, one reminder and clock-out | Shift rules / interactive shift page |
| 3 · Planner | A 30-minute meeting that moves around Ana’s focus time | Slot calculation / interactive planner |
| 4 · Messages | Two items wait for morning, one urgent alert arrives immediately | Delivery rules / queue and morning inbox |
| 5 · Report and rehearsal | A daily summary and a repeatable two-minute walkthrough | Summary totals / report page and rehearsal |

[Build order, shared data and Git steps](docs/PROJECT_PLAN.md) · [Ten copy-paste assignments](docs/AGENT_PROMPTS.md)

## Run Golden Hour on your laptop in PyCharm

1. **Open the project.** Install Python 3.10 or later and Git. In PyCharm, choose **Clone Repository** (or **Get from VCS**), paste `https://github.com/Medee12/DATA_Moggers_Hermes_Hackathon.git`, and click **Clone**. If you already have the repo, use **File → Open** and select its folder.
2. **Open the PyCharm terminal** under **View → Tool Windows → Terminal**. From the project folder, get the latest runnable version from `main`.

   ```sh
   git fetch origin
   git switch main
   git pull --ff-only origin main
   ```

   You should see `app.py` and `requirements.txt` in the project folder.

3. **Start Flask.** On Windows, run these commands in the PyCharm PowerShell terminal:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

On macOS or Linux, use:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

4. **Open the app.** When Flask prints `Running on http://127.0.0.1:5000`, click [Open Golden Hour](http://127.0.0.1:5000/) on the **same laptop**. Each teammate runs their own copy. `127.0.0.1` is your laptop's local address and `5000` is the port Flask listens on. Keep the terminal open during the demo.

Press **Ctrl+C** in the terminal to stop Flask. Next time, run only the last command for your operating system.

## Try the current starter

Choose **Continue as Ana** (Cluj-Napoca) for the walkthrough below. Luca (Berlin) and Sam (New York) see the same simulated instant in their local time. Use **Sign out** to switch. These one-click profiles are fictional and use Flask's signed session cookie. The message preview always uses Cluj as its example recipient.

1. Open **Overview**. The first snapshot is **16:30 in Cluj**, **15:30 in Berlin** and **09:30 in New York**. All three teams work 09:00–17:00 locally. Their shared hour starts at 16:00 in Cluj.
2. Select **Five minutes to clock-out** and click **Show**. The line moves to 16:55. Follow **View shift** to check the time remaining.
3. Return to **Overview**, select **Twenty minutes after shift**, then **Show**. The shared window has closed. Open **Messages** to see a routine update held until the next workday. The **Handoff** tab contains a sample engineering case.

The starter has working local clocks, a basic shift overlap and four read-only feature previews. The Messages preview uses one sample recipient and the Handoff page shows a sample case.

## How the code works

1. A browser opens a URL such as `/?scenario=closing`. `app.py` chooses the overview or forwards a feature URL to its Flask **Blueprint**, a small module that owns a set of routes.
2. `core/demo.py` supplies the simulated instant. Python's `zoneinfo` converts it to the three local clocks. The common work window starts at the latest shift start and ends at the earliest shift end. A shift includes its start and excludes its end. These fixtures represent daytime shifts on one weekday.
3. The route passes the result to a **Jinja** template. `templates/base.html` supplies the navigation and page frame. Each page fills in its own content. `static/app.css` controls the black-and-white appearance. The browser receives ordinary HTML and CSS.
4. Each teammate can extend their own page inside `features/`. Flask already serves the local pages. A future database or external service can sit behind a feature's Python functions when the team decides it needs one.

## Starter checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On macOS/Linux use `.venv/bin/python` in the same command. These checks cover the feature links, selected scenarios, exact shift-end behavior and the weeks when US and European daylight-saving dates differ.
