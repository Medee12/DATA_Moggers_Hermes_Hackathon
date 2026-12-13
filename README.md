# Golden Hour

Golden Hour is a digital wellbeing prototype for teams working across time zones. It helps colleagues find shared working time, protect focus and rest, and hand over work without unnecessary after-hours interruptions.

**[Open the online demo](https://golden-hour-hermes-9b607b.vercel.app/)**

## Features

- The team planner finds shared working windows using schedules, time zones, focus periods and holiday scenarios.
- The demo clock offers simulated workday moments and real local time.
- My shift allows clock-in and clock-out, simulated after-hours activity and overtime reminders.
- Relay holds routine messages for off-duty colleagues until clock-in and allows urgent messages through.
- Handoff and report shows completed tasks, overtime history and charts. Users can send work summaries and acknowledge receipt.
- Reset demo restores the starting demo state.

The app uses fictional profiles and simulated activity. Messages are in-app and the prototype does not monitor real applications or send external emails.

## Technologies

- Python and Flask for the application and server routes.
- HTML, CSS and JavaScript for the interface and interactions.
- SQLite for demo shifts, messages, handoffs and planner data.
- Python zoneinfo and tzdata for time-zone calculations.
- Vercel for the online demo.
- The prototype uses no external messaging or calendar API.

## Run locally

In a PyCharm PowerShell terminal opened in the project folder, run:

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe app.py

Open http://127.0.0.1:5000/ on the same computer. Press Ctrl+C in the terminal to stop the app.

On Vercel, demo data is temporary and may reset or differ between instances. A local run is more reliable for a repeatable walkthrough.
