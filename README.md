# CampusDesk

CampusDesk is a student request and document approval portal built with Flask and SQLite. Students can submit and track leave, attendance, marksheet, classroom, exam deferral, course registration, scholarship, timetable, library/IT, ID card, graduation, and other requests. They can mark deadlines as time-sensitive, attach supporting files, and see an audit trail of status changes. If an open request has had no update for three days, the student can send a leadership escalation with a reason. HOD and administration accounts see the alert at the top of the shared queue, can acknowledge it, and leave a follow-up note. Staff can also search and filter requests.

## Run locally

On Windows, double-click `start.bat`. It installs Flask if needed and keeps the server running in a visible terminal. Leave that window open and visit http://localhost:8000. Close the terminal to stop the app.

Or run manually:

```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://localhost:8000.

## Demo accounts

| Role | Email | Password |
| --- | --- | --- |
| Student | student@campus.edu | student123 |
| HOD / department staff | hod@campus.edu | hod123 |
| Administrator | admin@campus.edu | admin123 |

The database and upload folder are created automatically. Supported attachment types are PDF, PNG, JPG, DOC, and DOCX, with an 8 MB request limit. Leadership escalations are in-portal alerts; email/SMS delivery needs a configured campus notification service. Demo accounts are for local evaluation only. Before deployment, set a strong `SECRET_KEY`, replace demo credentials, disable debug mode, and use a production WSGI server.
