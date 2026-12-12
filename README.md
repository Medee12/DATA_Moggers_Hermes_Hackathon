# Golden Hour

Golden Hour is a local workday demo for the Hermes Hackathon. It helps fictional colleagues in Cluj, Berlin and New York find time to meet, notice after-hours work and manage messages across time zones. The interface uses black and white.

The starting employees, schedules and calendar events are fictional demo data. When you select a shift-relative demo moment, it uses that person's local schedule and time zone. Switching profiles keeps the same moment, shown in each person's local time. Select and update the demo time again to use the new person's schedule. The planner and messaging screens use local SQLite files to store changes during the demo. They run on each laptop and require no separate database installation.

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

## Try the current app

1. Choose **Continue as Ana**. Use **Reset demo** and confirm to start at 15:55 on Wednesday, 9 December 2026. Reset clears demo messages, shift activity and calendar changes while keeping the selected profile.
2. Open **My shift** and click **Clock in**. Open **Team planner**. With the three default employees, a 30-minute slot starts at 16:00 in Cluj, 15:00 in Berlin and 09:00 in New York. Add Ana's focus block to move it to 16:30 in Cluj. The planner also has sample calendars, holidays and optional file uploads.
3. On **Overview**, select **Five minutes after my shift** and click **Update time**. Open **My shift** and click **Simulate work until selected time**. Ana sees a reminder and five simulated minutes. Click **Clock out** to record five minutes of overtime.
4. Open **Messages** to send messages between fictional profiles. The screen offers an urgent option for a recipient who is off duty and holds standard messages for a morning digest. Clocking in releases held messages into the morning digest.
5. Open **Handoff** to see the last 24 hours of fictional engineering updates, their next actions and the acknowledgment button. The daily report shows fictional completed work, overtime history, a tasks-and-time chart and the demo's message counts. An overtime warning appears after three consecutive calendar days with overtime. The previous days in the demo are labeled examples. City teams represent fictional companies, and each user sees reports sent to their own company. Switch profiles to see an acknowledgment persist.

**Reset demo** also restores the planner's sample calendars, so any calendar files or edits added to the demo will be removed. Work activity on the Shifts screen is simulated.

## Team progress

| Person | Done in the current app | Still to do |
| --- | --- | --- |
| **1 · Mede** | Flask app, one-click demo profiles, navigation, shared demo clock and global reset. Integrated the shift and planner work. | Check shared clock and reset after new changes, and rehearse the complete presentation with the team. |
| **2 · Shifts** | Clock-in/out controls, a simulated five-minute activity example, one reminder and an overtime counter. | Verify clock-in/out together with messaging and the report during the full walkthrough. |
| **3 · Planner** | Finds meeting slots across time zones, shifts, focus blocks and sample holidays. Includes editable local calendars and optional sample or file imports. | Verify the chosen demo scenario and reset with the team. |
| **4 · Messages** | In-app messages between demo profiles, a hold for standard messages when the recipient is off duty, an urgent delivery option and a morning digest. | Verify clock-in/out, recipient switching and digest release in the complete demo. |
| **5 · Handoff and report** | A recipient-specific 24-hour digest, acknowledgment, overtime history, warning and workday chart are connected to the demo. | Rehearse the full presentation. Completed tasks and earlier workdays use fictional example data. |

The team can change the plan as the prototype develops. The [project plan](docs/PROJECT_PLAN.md) and [agent prompts](docs/AGENT_PROMPTS.md) contain the earlier division of work. Check the table above and current code for the latest status.

## How the code works

- `app.py` starts the Python Flask app, registers each feature page and manages demo profiles and reset.
- `core/demo.py` contains the demo employees, shifts and simulated times. Python converts times between cities.
- `features/` contains the Python logic and HTML templates for the planner, shifts, messages and handoff.
- `templates/` provides the shared page layout. `static/app.css` controls the appearance. Flask renders the pages for the browser using HTML and CSS.
- The planner and messaging features use separate local SQLite files. Reset restores their demo data.

## Working together

Mede integrates work on the `Mede` branch. Teammates can branch from the latest shared version and coordinate their changes with Mede. Once reviewed and tested, the team can merge the result into `main`.

## Run the checks

On Windows, run this in the PyCharm terminal:

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
~~~

On macOS or Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`.
