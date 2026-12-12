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
5. After **Clock out**, follow **Open final report** to **Handoff & report**. The report shows fictional completed work, overtime history, a tasks-and-time chart and the demo's message counts. An overtime warning appears after three consecutive calendar days with overtime. The previous days in the demo are labeled examples.
6. Below the report, **Work handoff** asks **Who should receive your work summary?** Click **Choose recipient and send summary** to open the recipient dialog. Select **Sam · New York, United States**, check the named destination, then click **Send summary**. **Cancel** or Escape closes the dialog without sending. This sends the day's task list and the fictional technical incident with its cause, next actions and responsible people. Personal overtime, working hours and history stay private. The demo allows one handoff per sender per report day, and repeated clicks do not send duplicates.
7. Sign out and choose **Sam** without changing the selected demo time. Open **Messages** to see the report message, then **Handoff & report → Factory Test handoff** to read it and click **Acknowledge handoff**. Return as Ana and open or refresh the handoff page to see **Acknowledged by Sam**. Acknowledgment confirms receipt, not completion of the technical repair. Ana can leave after sending and does not have to wait for Sam.
8. **Team updates** remains a separate, recipient-specific list of fictional reports from the last 24 hours. The city teams represent fictional companies. Factory Test only appears as a received handoff after someone actually sends it.

**To demonstrate quiet-time delivery:** sign in as Sam, choose **65 minutes before my shift ends**, clock in, then choose **Five minutes after my shift** and clock out. Read the final report and send the handoff to **Berlin**. It is 23:05 in Berlin, so the standard message is queued and Luca cannot acknowledge it yet. Switch to Luca, select **My next workday starts**, and clock in. The message appears in the morning digest and the handoff becomes available to acknowledge. These are local demo messages, with no external email or company service connected.

**Reset demo** also restores the planner's sample calendars, so any calendar files or edits added to the demo will be removed. Work activity on the Shifts screen is simulated.

## Team progress

| Person | Done in the current app | Still to do |
| --- | --- | --- |
| **1 · Mede** | Flask app, one-click demo profiles, navigation, shared demo clock and global reset. Integrated the shift and planner work. | Check shared clock and reset after new changes, and rehearse the complete presentation with the team. |
| **2 · Shifts** | Clock-in/out controls, a simulated five-minute activity example, one reminder and an overtime counter. | Verify clock-in/out together with messaging and the report during the full walkthrough. |
| **3 · Planner** | Finds meeting slots across time zones, shifts, focus blocks and sample holidays. Includes editable local calendars and optional sample or file imports. | Verify the chosen demo scenario and reset with the team. |
| **4 · Messages** | In-app messages between demo profiles, a hold for standard messages when the recipient is off duty, an urgent delivery option and a morning digest. | Verify clock-in/out, recipient switching and digest release in the complete demo. |
| **5 · Handoff and report** | Final daily report, private overtime history and warning, workday chart, and recipient-specific team updates. Factory Test can be sent after reviewing the final report, queued during quiet hours and acknowledged by the chosen recipient, with confirmation visible to the sender. | Rehearse both immediate delivery and next-shift delivery. Completed tasks and earlier workdays use fictional example data. |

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

The handoff screen labels the technical case **Temperature sensor incident**. Report headings use plain product wording; task completions and historical figures remain hardcoded demo data, not measured employee activity.
