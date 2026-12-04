# Daymark - Smart Goal Planner

Daymark is a Flask and SQLite productivity app for personal goals, tasks, habits, daily planning, journaling and reports.

## Run on Windows (PowerShell)

```powershell
cd "C:\Users\patil\OneDrive\Desktop\02_Projects\goal_planner"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
python app.py
```

Open `http://127.0.0.1:5000`, create an account, and start adding goals. Keep the PowerShell window open while using Daymark. Press Ctrl+C to stop Flask. On later runs, open PowerShell in the project folder and run `.\.venv\Scripts\Activate.ps1` followed by `python app.py`.

If PowerShell blocks virtual-environment activation, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` once in that PowerShell window, then activate again.

## Optional AI goal planning

The assistant works without external services by generating a local starter plan. To use OpenAI for goal-specific milestones and task suggestions, provide your own API key in the server environment before starting Flask:

```powershell
$env:OPENAI_API_KEY = "your-api-key"
$env:OPENAI_MODEL = "gpt-4o-mini"
python app.py
```

The assistant sends the goal text to OpenAI only when `OPENAI_API_KEY` is configured. Review its suggestions, category, priority and target date, then approve before the app saves the goal, milestones and tasks. Keep API keys private; do not commit them to GitHub.

## Implemented features

- User registration and login with hashed passwords, session cookies, CSRF protection and user-scoped records.
- SMART goals with categories, priority, start and target dates, editable progress, milestones, completion, search, filters and sorting.
- Tasks linked to goals with descriptions, deadlines, priorities, To Do / In Progress / Completed statuses, filters, sorting, editing and deletion.
- Daily and weekly habits, historical check-ins, current and longest streaks, and a 30-day check-in calendar.
- XP for completed activities, levels, badge history, daily and weekly task challenges, and duplicate-reward prevention.
- Daily accomplishment logging with focus minutes, mood and energy; journal notes and history.
- Weekly and monthly charts, productivity reports, and print-to-PDF from the browser.
- Monthly, weekly and daily calendar views for goal dates, milestones and task deadlines. Task deadlines can be edited to reschedule.
- Responsive dashboard and persistent light/dark theme preference.
- Dashboard deadline notices for tasks due within three days.

## Project files

- `app.py`: Flask routes, validation, auth, SQLite schema and additive migrations.
- `templates/`: shared layout and dashboard, account, calendar, assistant, profile and report pages.
- `static/css/style.css`: responsive layout, theme variables and print styles.
- `instance/goals.db`: automatically initialized local database; keep private and back it up.
- `backup_before_enhancement_2026-12-05/`: snapshot of the workspace before this enhancement pass.

The application previously kept goals only in a Python list and did not connect that feature to SQLite. There were no list-based goal records available to migrate. This enhancement keeps the existing database and applies additive schema changes on startup, preserving existing account/task data where present. The database file was already tracked by Git before this pass; `.gitignore` now excludes future database files, but untracking the existing file and removing it from repository history is still needed before publishing a public repository.

## Reminders and deployment

Deadline notices currently appear in the dashboard when open tasks are due within three days. Automatic email, push notifications and background scheduling need a notification provider and scheduler and are not configured here. Run a production deployment behind HTTPS with a stable `SECRET_KEY`, set `COOKIE_SECURE=1`, disable debug mode, and back up `instance/goals.db`. Chart.js is loaded from a CDN on reports and the dashboard.
