# Golden Hour

A monochrome workday dashboard for the Hermes Hackathon. An engineer in Cluj can see when colleagues in Berlin and New York are available and how close they are to clock-out. The demo uses fictional schedules and stays on a fixed Wednesday so the judges see the same story at any time of day.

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

## Try the demo

Choose **Continue as Ana** (Cluj-Napoca) for the walkthrough below. Luca (Berlin) and Sam (New York) see the same simulated instant in their local time. Use **Sign out** to switch. These one-click profiles are fictional and use Flask's signed session cookie. The message preview always uses Cluj as its example recipient.

1. Open **Overview**. The first snapshot is **16:30 in Cluj**, **15:30 in Berlin** and **09:30 in New York**. All three teams work 09:00–17:00 locally. Their shared hour starts at 16:00 in Cluj.
2. Select **Five minutes to clock-out** and click **Show**. The line moves to 16:55. Follow **View shift** to check the time remaining.
3. Return to **Overview**, select **Twenty minutes after shift**, then **Show**. The shared window has closed. Open **Messages** to see a routine update held until the next workday. The **Handoff** tab contains a sample engineering case.

The starter has working local clocks, a basic shift overlap and four read-only feature previews. The Messages preview uses one sample recipient and the Handoff page shows a sample case.

## What we plan to build

Each person owns one demo flow. All five use fictional data on the same laptop.

| Owner | Planned demo |
| --- | --- |
| 1 · Mede | Switch between a normal day, a focus block and a national holiday. Show each employee’s local schedule and which calendar applies. Connect the four feature pages to the same scenario. |
| 2 · Shifts | Clock in and out. See active minutes in simulated work apps, message windows and browser tabs after shift end. A private reminder offers a chance to wrap up. |
| 3 · Planner | Pick employees and find a golden hour that respects their shifts, time zones, national holidays and focus windows. See the slot in each person’s local time. |
| 4 · Messages | Batch routine email and Microsoft Teams messages into the recipient’s start-of-workday inbox. Only top-priority items interrupt quiet time. |
| 5 · Handoff and report | Review completed work, best working hours, productivity compared with the last three workdays and total overtime. Hand the next task to a colleague. |

See the [team plan](docs/PROJECT_PLAN.md) for what each owner builds and how to demonstrate it.

## How the code works

1. A browser opens a URL such as `/?scenario=closing`. `app.py` chooses the overview or forwards a feature URL to its Flask **Blueprint**, a small module that owns a set of routes.
2. `core/demo.py` supplies the simulated instant. Python's `zoneinfo` converts it to the three local clocks. The common work window starts at the latest shift start and ends at the earliest shift end. A shift includes its start and excludes its end. These fixtures represent daytime shifts on one weekday.
3. The route passes the result to a **Jinja** template. `templates/base.html` supplies the navigation and page frame. Each page fills in its own content. `static/app.css` controls the black-and-white appearance. The browser receives ordinary HTML and CSS.
4. Each teammate can extend their own page inside `features/`. Flask already serves the local pages. A future database or external service can sit behind a feature's Python functions when the team decides it needs one.

## Team kickoff

- [Project breakdown, demo goals and Git workflow](docs/PROJECT_PLAN.md)
- [Five owner briefs and ten copy-paste agent prompts](docs/AGENT_PROMPTS.md)

Mede owns the integration branch `Mede`. The runnable starter is on `main`. Start new feature branches from `origin/main`. Each agent works on a separate branch in a separate directory. Feature pull requests target `Mede`.

## Starter checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On macOS/Linux use `.venv/bin/python` in the same command. These checks cover the feature links, selected scenarios, exact shift-end behavior and the weeks when US and European daylight-saving dates differ.
