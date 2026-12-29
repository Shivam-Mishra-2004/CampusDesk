import os
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from flask import Flask, abort, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "campusdesk.db")
app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get("SECRET_KEY", "campusdesk-dev-change-this-key"), DATABASE=DB_PATH, MAX_CONTENT_LENGTH=8 * 1024 * 1024)

CATEGORIES = ["Leave request", "Attendance appeal", "Marksheet correction", "Classroom concern", "Fee or fine", "Exam deferral", "Course registration", "Scholarship / financial aid", "Timetable / room change", "Library / IT support", "ID card / campus access", "Graduation / transcript", "Other"]
STATUSES = ["Submitted", "Under review", "Action required", "Resolved", "Declined"]
ALLOWED_FILES = {"pdf", "png", "jpg", "jpeg", "doc", "docx"}
ESCALATION_AFTER_DAYS = 3


def db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    connection = g.pop("db", None)
    if connection:
        connection.close()


def ticket_updated_datetime(ticket):
    try:
        return datetime.strptime(ticket["updated_at"], "%b %d, %Y · %I:%M %p")
    except (KeyError, TypeError, ValueError):
        return datetime.now()


def ticket_pending_days(ticket):
    if ticket["status"] in ("Resolved", "Declined"):
        return 0
    return max(0, (datetime.now() - ticket_updated_datetime(ticket)).days)


def can_escalate(ticket, escalation=None):
    return ticket["status"] not in ("Resolved", "Declined") and ticket_pending_days(ticket) >= ESCALATION_AFTER_DAYS and escalation is None


def init_db():
    connection = sqlite3.connect(DB_PATH)
    connection.executescript("""
    PRAGMA foreign_keys = ON;
    CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, department TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, reference TEXT UNIQUE NOT NULL, student_id INTEGER NOT NULL REFERENCES users(id), category TEXT NOT NULL, subject TEXT NOT NULL, details TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Submitted', priority TEXT NOT NULL DEFAULT 'Normal', assigned_to TEXT NOT NULL DEFAULT 'Department office', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, staff_note TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS ticket_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE, actor TEXT NOT NULL, event TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS attachments (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE, uploaded_by INTEGER NOT NULL REFERENCES users(id), original_name TEXT NOT NULL, storage_name TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS escalations (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE CASCADE, escalated_by INTEGER NOT NULL REFERENCES users(id), reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open', escalated_at TEXT NOT NULL, acknowledged_by INTEGER REFERENCES users(id), acknowledged_at TEXT NOT NULL DEFAULT '');
    CREATE INDEX IF NOT EXISTS idx_tickets_student ON tickets(student_id);
    CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
    """)
    # Development demo accounts; replace passwords and SECRET_KEY before deployment.
    demos = [
        ("Aarav Mehta", "student@campus.edu", "student123", "student", "Computer Science"),
        ("Dr. Nisha Rao", "hod@campus.edu", "hod123", "staff", "Computer Science"),
        ("Campus Administrator", "admin@campus.edu", "admin123", "admin", "Administration"),
    ]
    for name, email, password, role, department in demos:
        connection.execute("INSERT OR IGNORE INTO users(name,email,password,role,department) VALUES(?,?,?,?,?)", (name, email, generate_password_hash(password), role, department))
    connection.commit()
    connection.close()


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Sign in to continue.", "info")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


def staff_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if session.get("role") not in ("staff", "admin"):
            abort(403)
        return fn(*args, **kwargs)
    return wrapped


@app.before_request
def csrf_guard():
    if request.method == "POST":
        token = session.get("csrf_token")
        if not token or not secrets.compare_digest(token, request.form.get("csrf_token", "")):
            abort(400, "Invalid form token. Refresh and try again.")


@app.context_processor
def inject_globals():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(24)
    return {"csrf_token": session["csrf_token"], "current_user": session.get("name"), "current_role": session.get("role"), "current_department": session.get("department", ""), "ticket_pending_days": ticket_pending_days}


@app.route("/")
def index():
    return redirect(url_for("dashboard")) if session.get("user_id") else render_template("landing.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if user and check_password_hash(user["password"], request.form.get("password", "")):
            session.clear()
            session.update(user_id=user["id"], name=user["name"], role=user["role"], department=user["department"], csrf_token=secrets.token_urlsafe(24))
            return redirect(url_for("dashboard"))
        flash("That email and password combination didn't match.", "error")
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("You are signed out.", "success")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    if session["role"] in ("staff", "admin"):
        rows = db().execute("SELECT t.*,u.name student_name,u.department,e.id escalation_id,e.status escalation_status,e.escalated_at,e.reason escalation_reason FROM tickets t JOIN users u ON u.id=t.student_id LEFT JOIN escalations e ON e.ticket_id=t.id ORDER BY CASE WHEN e.status='Open' THEN 0 WHEN e.status='Acknowledged' THEN 1 ELSE 2 END, CASE t.status WHEN 'Submitted' THEN 0 WHEN 'Under review' THEN 1 WHEN 'Action required' THEN 2 ELSE 3 END, t.updated_at DESC").fetchall()
        stats = {status: db().execute("SELECT COUNT(*) FROM tickets WHERE status=?", (status,)).fetchone()[0] for status in STATUSES}
        stats["escalated"] = db().execute("SELECT COUNT(*) FROM escalations").fetchone()[0]
        return render_template("staff_dashboard.html", tickets=rows, stats=stats, active="dashboard")
    rows = db().execute("SELECT * FROM tickets WHERE student_id=? ORDER BY created_at DESC", (session["user_id"],)).fetchall()
    escalation_rows = db().execute("SELECT e.* FROM escalations e JOIN tickets t ON t.id=e.ticket_id WHERE t.student_id=?", (session["user_id"],)).fetchall()
    escalations = {row["ticket_id"]: row for row in escalation_rows}
    eligible_ids = {t["id"] for t in rows if can_escalate(t, escalations.get(t["id"]))}
    stats = {"total": len(rows), "open": sum(t["status"] not in ("Resolved", "Declined") for t in rows), "resolved": sum(t["status"] == "Resolved" for t in rows)}
    return render_template("student_dashboard.html", tickets=rows, stats=stats, active="dashboard", categories=CATEGORIES, escalations=escalations, eligible_ids=eligible_ids, escalation_after_days=ESCALATION_AFTER_DAYS)


@app.route("/requests/new", methods=["GET", "POST"])
@login_required
def new_request():
    if session["role"] != "student":
        abort(403)
    if request.method == "POST":
        category, subject, details = (request.form.get(k, "").strip() for k in ("category", "subject", "details"))
        priority = request.form.get("priority", "Normal")
        files = [f for f in request.files.getlist("documents") if f and f.filename]
        invalid_file = next((f.filename for f in files if "." not in f.filename or f.filename.rsplit(".", 1)[1].lower() not in ALLOWED_FILES), None)
        if category not in CATEGORIES or priority not in ("Normal", "Time-sensitive") or not subject or len(subject) > 120 or len(details) < 20 or invalid_file:
            if invalid_file:
                flash(f"{invalid_file} isn't a supported file. Use PDF, PNG, JPG, DOC, or DOCX.", "error")
                return render_template("new_request.html", categories=CATEGORIES, selected_category=category, active="new")
            flash("Choose a category, add a short subject, and include at least 20 characters of detail.", "error")
        else:
            now = datetime.now().strftime("%b %d, %Y · %I:%M %p")
            reference = "CD-" + datetime.now().strftime("%y%m") + "-" + secrets.token_hex(3).upper()
            cursor = db().execute("INSERT INTO tickets(reference,student_id,category,subject,details,priority,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (reference, session["user_id"], category, subject, details, priority, now, now))
            ticket_id = cursor.lastrowid
            db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], "Request submitted", now))
            upload_dir = os.path.join(BASE_DIR, "uploads")
            os.makedirs(upload_dir, exist_ok=True)
            for uploaded in files:
                original_name = secure_filename(uploaded.filename)[:180] or "document"
                storage_name = secrets.token_hex(16) + "." + original_name.rsplit(".", 1)[1].lower()
                uploaded.save(os.path.join(upload_dir, storage_name))
                db().execute("INSERT INTO attachments(ticket_id,uploaded_by,original_name,storage_name,created_at) VALUES(?,?,?,?,?)", (ticket_id, session["user_id"], original_name, storage_name, now))
            if files:
                db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], f"Attached {len(files)} supporting document{'s' if len(files) != 1 else ''}", now))
            db().commit()
            flash(f"Your request is in. Reference {reference}.", "success")
            return redirect(url_for("dashboard"))
    return render_template("new_request.html", categories=CATEGORIES, selected_category=request.args.get("category", ""), active="new")


@app.route("/requests/<int:ticket_id>")
@login_required
def ticket_detail(ticket_id):
    row = db().execute("SELECT t.*,u.name student_name,u.email,u.department FROM tickets t JOIN users u ON u.id=t.student_id WHERE t.id=?", (ticket_id,)).fetchone()
    if not row or (session["role"] == "student" and row["student_id"] != session["user_id"]):
        abort(404)
    events = db().execute("SELECT * FROM ticket_events WHERE ticket_id=? ORDER BY id DESC", (ticket_id,)).fetchall()
    attachments = db().execute("SELECT a.*,u.name uploader FROM attachments a JOIN users u ON u.id=a.uploaded_by WHERE a.ticket_id=? ORDER BY a.id", (ticket_id,)).fetchall()
    escalation = db().execute("SELECT e.*,u.name escalator,au.name acknowledger FROM escalations e JOIN users u ON u.id=e.escalated_by LEFT JOIN users au ON au.id=e.acknowledged_by WHERE e.ticket_id=?", (ticket_id,)).fetchone()
    return render_template("ticket_detail.html", ticket=row, statuses=STATUSES, events=events, attachments=attachments, escalation=escalation, pending_days=ticket_pending_days(row), can_escalate=can_escalate(row, escalation), escalation_after_days=ESCALATION_AFTER_DAYS, active="dashboard")


@app.post("/requests/<int:ticket_id>/update")
@staff_required
def update_ticket(ticket_id):
    row = db().execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if not row:
        abort(404)
    status = request.form.get("status", "")
    note = request.form.get("staff_note", "").strip()[:2000]
    if status not in STATUSES:
        flash("Choose a valid request status.", "error")
    else:
        now = datetime.now().strftime("%b %d, %Y · %I:%M %p")
        db().execute("UPDATE tickets SET status=?,staff_note=?,assigned_to=?,updated_at=? WHERE id=?", (status, note, session.get("name", "Department office"), now, ticket_id))
        if status != row["status"]:
            db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], f"Status changed to {status}", now))
        if note and note != row["staff_note"]:
            db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], "Shared an update with the student", now))
        db().commit()
        flash("Request updated. The student can see the new status and note.", "success")
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.post("/requests/<int:ticket_id>/escalate")
@login_required
def escalate_ticket(ticket_id):
    if session["role"] != "student":
        abort(403)
    ticket = db().execute("SELECT * FROM tickets WHERE id=? AND student_id=?", (ticket_id, session["user_id"])).fetchone()
    if not ticket:
        abort(404)
    existing = db().execute("SELECT id FROM escalations WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not can_escalate(ticket, existing):
        flash(f"Leadership escalation becomes available after {ESCALATION_AFTER_DAYS} days without an update.", "info")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))
    reason = request.form.get("reason", "").strip()[:1000]
    if len(reason) < 10:
        flash("Please explain why this request needs leadership attention (at least 10 characters).", "error")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))
    now = datetime.now().strftime("%b %d, %Y · %I:%M %p")
    db().execute("INSERT INTO escalations(ticket_id,escalated_by,reason,escalated_at) VALUES(?,?,?,?)", (ticket_id, session["user_id"], reason, now))
    db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], "Escalated to senior leadership after an extended wait", now))
    db().commit()
    flash("Your leadership alert is now visible in the HOD and administration review queue.", "success")
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.post("/requests/<int:ticket_id>/escalation/acknowledge")
@staff_required
def acknowledge_escalation(ticket_id):
    escalation = db().execute("SELECT * FROM escalations WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not escalation:
        abort(404)
    if escalation["status"] == "Open":
        now = datetime.now().strftime("%b %d, %Y · %I:%M %p")
        db().execute("UPDATE escalations SET status='Acknowledged',acknowledged_by=?,acknowledged_at=? WHERE ticket_id=?", (session["user_id"], now, ticket_id))
        db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], "Leadership alert acknowledged by campus staff", now))
        db().commit()
        flash("Leadership alert acknowledged. The student can see the acknowledgement in the request history.", "success")
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.post("/requests/<int:ticket_id>/attach")
@login_required
def attach_document(ticket_id):
    row = db().execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
    if not row or (session["role"] == "student" and row["student_id"] != session["user_id"]):
        abort(404)
    files = [f for f in request.files.getlist("documents") if f and f.filename]
    if not files:
        flash("Choose at least one document to attach.", "error")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))
    if any("." not in f.filename or f.filename.rsplit(".", 1)[1].lower() not in ALLOWED_FILES for f in files):
        flash("Use PDF, PNG, JPG, DOC, or DOCX files.", "error")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))
    now = datetime.now().strftime("%b %d, %Y · %I:%M %p")
    upload_dir = os.path.join(BASE_DIR, "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    for uploaded in files:
        original_name = secure_filename(uploaded.filename)[:180] or "document"
        storage_name = secrets.token_hex(16) + "." + original_name.rsplit(".", 1)[1].lower()
        uploaded.save(os.path.join(upload_dir, storage_name))
        db().execute("INSERT INTO attachments(ticket_id,uploaded_by,original_name,storage_name,created_at) VALUES(?,?,?,?,?)", (ticket_id, session["user_id"], original_name, storage_name, now))
    db().execute("UPDATE tickets SET updated_at=? WHERE id=?", (now, ticket_id))
    db().execute("INSERT INTO ticket_events(ticket_id,actor,event,created_at) VALUES(?,?,?,?)", (ticket_id, session["name"], f"Attached {len(files)} document{'s' if len(files) != 1 else ''}", now))
    db().commit()
    flash("Document attached to the request.", "success")
    return redirect(url_for("ticket_detail", ticket_id=ticket_id))


@app.get("/documents/<int:attachment_id>")
@login_required
def download_document(attachment_id):
    row = db().execute("SELECT a.*,t.student_id FROM attachments a JOIN tickets t ON t.id=a.ticket_id WHERE a.id=?", (attachment_id,)).fetchone()
    if not row or (session["role"] == "student" and row["student_id"] != session["user_id"]):
        abort(404)
    return send_from_directory(os.path.join(BASE_DIR, "uploads"), row["storage_name"], as_attachment=True, download_name=row["original_name"])


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", code="403", title="That area is restricted", message="Your account does not have access to this page."), 403


@app.errorhandler(404)
def missing(_error):
    return render_template("error.html", code="404", title="Request not found", message="This request may have been removed or you may not have access to it."), 404


if __name__ == "__main__":
    init_db()
    app.run(host="::1", port=int(os.environ.get("PORT", "8000")), debug=os.environ.get("FLASK_DEBUG") == "1")
else:
    init_db()
