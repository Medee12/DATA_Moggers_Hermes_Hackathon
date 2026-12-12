# Golden Hour

A monochrome workday dashboard for the Hermes Hackathon. An engineer in Cluj can see when colleagues in Berlin and New York are available and how close they are to clock-out. The demo uses fictional schedules and stays on a fixed Wednesday so the judges see the same story at any time of day.

## Run it on Windows

From the folder containing `app.py`, use PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open [the local dashboard](http://127.0.0.1:5000/) in your browser. Keep the terminal open while using it. Press Ctrl+C to stop. After the first setup, only the last command is needed. If your installation uses the Python launcher, `py -3` also works in place of `python` on the first line. Use Python 3.10 or later.

On macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

## Try Mede's starter

Choose **Continue as Ana** (Cluj-Napoca) for the walkthrough below. Luca (Berlin) and Sam (New York) see the same simulated instant in their local time. Use **Sign out** to switch. These one-click profiles are fictional and use Flask's signed session cookie. The message preview always uses Cluj as its example recipient.

1. Open **Overview**. The first snapshot is **16:30 in Cluj**, **15:30 in Berlin** and **09:30 in New York**. All three teams work 09:00–17:00 locally. Their shared hour starts at 16:00 in Cluj.
2. Select **Five minutes to clock-out** and click **Show**. The line moves to 16:55. Follow **View shift** to check the time remaining.
3. Return to **Overview**, select **Twenty minutes after shift**, then **Show**. The shared window has closed. Open **Messages** to see a routine update held until the next workday. The **Handoff** tab contains a sample engineering case.

The overview, time-zone calculations, scenario selector, navigation and four read-only feature previews work in this starter. Clock-in/out actions, meeting selection, message composition, actual overtime calculations and handoff acknowledgment are the four teammates' next deliverables. All notification and blocking examples concern this demo app. Data and sample cases are fictional.

## How the code works

1. A browser opens a URL such as `/?scenario=closing`. `app.py` chooses the overview or forwards a feature URL to its Flask **Blueprint**, a small module that owns a set of routes.
2. `core/demo.py` supplies the simulated instant. Python's `zoneinfo` converts it to the three local clocks. The common work window starts at the latest shift start and ends at the earliest shift end. A shift includes its start and excludes its end. These fixtures represent daytime shifts on one weekday.
3. The route passes the result to a **Jinja** template. `templates/base.html` supplies the navigation and page frame. Each page fills in its own content. `static/app.css` controls the black-and-white appearance. The browser receives ordinary HTML and CSS.
4. Each teammate can extend their own page inside `features/`. Flask already serves the local pages. A future database or external service can sit behind a feature's Python functions when the team decides it needs one.

## Team kickoff

- [Project breakdown, demo goals and Git workflow](docs/PROJECT_PLAN.md)
- [Five owner briefs and ten copy-paste agent prompts](docs/AGENT_PROMPTS.md)

Mede owns the integration branch `Mede`. Teammates base their work on `origin/Mede` once it is published. Each agent works on a separate branch in a separate directory. Feature pull requests target `Mede`.

## Starter checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

On macOS/Linux use `.venv/bin/python` in the same command. These checks cover the feature links, selected scenarios, exact shift-end behavior and the weeks when US and European daylight-saving dates differ.
