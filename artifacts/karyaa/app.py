import os
import io
import json
import logging
import shutil
import sqlite3
from datetime import datetime, date
from functools import wraps
from flask import (
    Flask, request, redirect, url_for, render_template, render_template_string,
    session, flash, jsonify, send_file, abort, g
)
from weasyprint import HTML as WeasyprintHTML

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("karyaa")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "karyaa.db")
DB_PATH = os.environ.get("DATABASE_PATH", DEFAULT_DB_PATH)
PASSWORD = "karyaa2024"


app = Flask(__name__, template_folder="templates", static_folder="static")
_secret = os.environ.get("SESSION_SECRET")
if not _secret:
    # Dev fallback only — generate a fresh per-process secret so sessions can't be forged across restarts.
    _secret = os.urandom(32).hex()
app.secret_key = _secret

# ---------------------------------------------------------------- DB

def configure_sqlite(conn):
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")


def ensure_database_path():
    db_dir = os.path.dirname(os.path.abspath(DB_PATH))
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    if (
        os.path.abspath(DB_PATH) != os.path.abspath(DEFAULT_DB_PATH)
        and not os.path.exists(DB_PATH)
        and os.path.exists(DEFAULT_DB_PATH)
    ):
        shutil.copy2(DEFAULT_DB_PATH, DB_PATH)
        logger.info("Seeded database at %s from %s", DB_PATH, DEFAULT_DB_PATH)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        configure_sqlite(g.db)
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    ensure_database_path()
    con = sqlite3.connect(DB_PATH)
    configure_sqlite(con)
    cur = con.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS clients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT,
        business_name TEXT,
        email TEXT,
        whatsapp TEXT,
        country TEXT,
        timezone TEXT,
        referral_source TEXT,
        plan TEXT,
        payment_status TEXT,
        contract_start_date TEXT,

        business_types TEXT,
        business_other TEXT,
        countries_sold TEXT,
        revenue_range TEXT,
        employee_count TEXT,
        has_backoffice TEXT,
        backoffice_details TEXT,
        software_used TEXT,

        pain_point_1 TEXT,
        pain_point_2 TEXT,
        pain_point_3 TEXT,
        admin_hours TEXT,
        time_freed_use TEXT,
        outsourced_before TEXT,
        outsource_history TEXT,

        tasks_selected TEXT,
        priority_task TEXT,
        out_of_scope TEXT,

        comm_method TEXT,
        update_frequency TEXT,
        update_format TEXT,
        working_hours TEXT,
        response_time TEXT,
        languages TEXT,

        success_3mo TEXT,
        renew_factor TEXT,
        concerns TEXT,
        call_notes TEXT,

        account_manager TEXT,
        assigned_staff TEXT,
        staff_start_date TEXT,
        internal_notes TEXT,
        followup_actions TEXT,

        status TEXT DEFAULT 'Discovery Pending',
        discovery_date TEXT,
        is_draft INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now')),
        updated_at TEXT DEFAULT (datetime('now'))
    );

    CREATE TABLE IF NOT EXISTS client_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client_id INTEGER NOT NULL,
        note TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS client_timeline (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client_id INTEGER NOT NULL,
        event TEXT NOT NULL,
        event_date TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (client_id) REFERENCES clients(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS staff (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        contact TEXT,
        role TEXT,
        skills TEXT,
        salary REAL,
        availability TEXT DEFAULT 'Available',
        assigned_to TEXT,
        start_date TEXT,
        created_at TEXT DEFAULT (datetime('now'))
    );
    """)
    con.commit()

    # Safe migration — add new Section E columns if they don't exist yet
    existing_cols = {row[1] for row in con.execute("PRAGMA table_info(clients)").fetchall()}
    new_cols = {
        "wa_group_name":         "TEXT",
        "wa_group_members":      "TEXT",
        "wa_supervisor_in_group":"TEXT DEFAULT 'Yes'",
        "wa_candidate_in_group": "TEXT DEFAULT 'Yes'",
        "task_delivery_method":  "TEXT",
        "task_time":             "TEXT",
        "task_confirmation":     "TEXT",
        "work_delivery":         "TEXT",
        "daily_summary":         "TEXT DEFAULT 'Yes'",
        "daily_summary_format":  "TEXT",
        "daily_summary_time":    "TEXT",
        "direct_call":           "TEXT",
    }
    for col, coltype in new_cols.items():
        if col not in existing_cols:
            con.execute(f"ALTER TABLE clients ADD COLUMN {col} {coltype}")
    con.commit()

    # Seed sample data on first run
    cur.execute("SELECT COUNT(*) AS n FROM clients")
    if cur.fetchone()["n"] == 0:
        cur.execute("""
            INSERT INTO clients (
                full_name, business_name, email, country, plan, status,
                discovery_date, call_notes, account_manager, payment_status,
                referral_source
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (
            "Devang Patel",
            "US-based Indian grocery distribution",
            "devang@example.com",
            "USA",
            "Growth $400/month",
            "Discovery Pending",
            date.today().isoformat(),
            "First Karyaa client. 6 months advance paid ($2,400). Discovery call scheduled with Umang.",
            "Umang",
            "Advance received",
            "WhatsApp",
        ))
        client_id = cur.lastrowid
        cur.execute(
            "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
            (client_id, "Client added to system")
        )
        con.commit()
    con.close()

# ---------------------------------------------------------------- Constants

REFERRAL_SOURCES = ["Zyblz referral", "MESHA referral", "LinkedIn", "WhatsApp", "Cold call", "Other"]
PLANS = ["Starter $200/month", "Growth $400/month", "Pro $1200/month", "Enterprise"]
PAYMENT_STATUSES = ["Advance received", "Invoice sent", "Pending"]
BUSINESS_TYPES = [
    "Indian grocery importer",
    "Indian grocery wholesaler-distributor",
    "Indian grocery retailer",
    "Indian restaurant chain",
    "Indian food manufacturer",
    "Online e-commerce seller",
    "Other",
]
REVENUE_RANGES = ["Under $500k", "$500k–$2M", "$2M–$5M", "$5M+", "Prefer not to say"]
SOFTWARE_OPTIONS = ["QuickBooks", "Xero", "Excel", "Shopify", "Amazon Seller", "Custom ERP", "WhatsApp Business", "Other"]
ADMIN_HOURS = ["1–5", "5–10", "10–20", "20+ hours"]
COMM_METHODS = ["WhatsApp", "Email", "WhatsApp + Email", "Video calls"]
UPDATE_FREQUENCIES = ["Real-time", "End of each day", "Twice a week", "Weekly"]
UPDATE_FORMATS = ["WhatsApp message", "Email summary", "Shared Google Sheet", "Other"]
RESPONSE_TIMES = ["Within 1 hour", "Within 4 hours", "Same day", "Next business day"]
LANGUAGES = ["English", "Hindi", "Gujarati", "Other"]
ACCOUNT_MANAGERS = ["Umang", "Kaushal", "Other"]
STATUSES = ["Discovery Pending", "Brief Signed", "Staff Assigned", "Active", "On Hold"]

TASK_DELIVERY_METHODS = [
    "WhatsApp message in group",
    "Shared Google Sheet",
    "Email",
    "Morning voice note",
    "Weekly task list",
    "Other",
]
TASK_CONFIRMATION_OPTS = [
    "Reply in WhatsApp group",
    "Email confirmation",
    "Update shared sheet",
]
WORK_DELIVERY_OPTS = [
    "WhatsApp",
    "Email",
    "Google Drive folder",
    "Shared sheet update",
    "Other",
]
DAILY_SUMMARY_FORMATS = [
    "WhatsApp bullet points",
    "Email",
    "Google Sheet row update",
]
DIRECT_CALL_OPTS = ["Yes", "Only for urgent matters", "No"]

TASK_GROUPS = {
    "Data & Catalogue": [
        "Product listing and catalogue management",
        "Price updates across catalogues",
        "Stock level management",
        "Buyer portal data entry",
    ],
    "Order Processing": [
        "Processing incoming orders",
        "Coordinating with suppliers",
        "Purchase order generation",
        "Invoice creation and matching",
    ],
    "Supplier & Research": [
        "Finding new Indian suppliers",
        "Getting quotes and comparing prices",
        "Verifying supplier credentials",
        "Following up on enquiries",
    ],
    "Customer Support": [
        "Responding to buyer queries",
        "Order status updates",
        "Complaint coordination",
        "WhatsApp and email responses",
    ],
    "Operations & Admin": [
        "Documentation management",
        "Shipping document tracking",
        "General admin tasks",
        "Reporting and data analysis",
    ],
    "Research": [
        "Market research",
        "Competitor analysis",
        "Product research",
        "Amazon / marketplace research",
    ],
}

# ---------------------------------------------------------------- Auth

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped

def _safe_next(target):
    # Only allow redirects to local paths to avoid open-redirect abuse.
    if not target:
        return None
    if target.startswith("/") and not target.startswith("//"):
        return target
    return None

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == PASSWORD:
            session["logged_in"] = True
            flash("Welcome back to Karyaa Operations.", "success")
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard"))
        flash("Incorrect password.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("login"))

# ---------------------------------------------------------------- Helpers

def parse_form_to_client(form):
    def get_list(name):
        return json.dumps(form.getlist(name))
    return {
        "full_name": form.get("full_name", "").strip(),
        "business_name": form.get("business_name", "").strip(),
        "email": form.get("email", "").strip(),
        "whatsapp": form.get("whatsapp", "").strip(),
        "country": form.get("country", "").strip(),
        "timezone": form.get("timezone", "").strip(),
        "referral_source": form.get("referral_source", ""),
        "plan": form.get("plan", ""),
        "payment_status": form.get("payment_status", ""),
        "contract_start_date": form.get("contract_start_date", ""),
        "business_types": get_list("business_types"),
        "business_other": form.get("business_other", "").strip(),
        "countries_sold": form.get("countries_sold", "").strip(),
        "revenue_range": form.get("revenue_range", ""),
        "employee_count": form.get("employee_count", "").strip(),
        "has_backoffice": form.get("has_backoffice", ""),
        "backoffice_details": form.get("backoffice_details", "").strip(),
        "software_used": get_list("software_used"),
        "pain_point_1": form.get("pain_point_1", "").strip(),
        "pain_point_2": form.get("pain_point_2", "").strip(),
        "pain_point_3": form.get("pain_point_3", "").strip(),
        "admin_hours": form.get("admin_hours", ""),
        "time_freed_use": form.get("time_freed_use", "").strip(),
        "outsourced_before": form.get("outsourced_before", ""),
        "outsource_history": form.get("outsource_history", "").strip(),
        "tasks_selected": get_list("tasks_selected"),
        "priority_task": form.get("priority_task", "").strip(),
        "out_of_scope": form.get("out_of_scope", "").strip(),
        "comm_method": form.get("comm_method", ""),
        "update_frequency": form.get("update_frequency", ""),
        "update_format": form.get("update_format", ""),
        "working_hours": form.get("working_hours", "").strip(),
        "response_time": form.get("response_time", ""),
        "languages": get_list("languages"),
        # Section E expanded fields
        "wa_group_name": form.get("wa_group_name", "").strip(),
        "wa_group_members": form.get("wa_group_members", "").strip(),
        "wa_supervisor_in_group": "Yes",
        "wa_candidate_in_group": "Yes",
        "task_delivery_method": form.get("task_delivery_method", ""),
        "task_time": form.get("task_time", "").strip(),
        "task_confirmation": form.get("task_confirmation", ""),
        "work_delivery": form.get("work_delivery", ""),
        "daily_summary": form.get("daily_summary", "Yes"),
        "daily_summary_format": form.get("daily_summary_format", ""),
        "daily_summary_time": form.get("daily_summary_time", "").strip(),
        "direct_call": form.get("direct_call", ""),
        "success_3mo": form.get("success_3mo", "").strip(),
        "renew_factor": form.get("renew_factor", "").strip(),
        "concerns": form.get("concerns", "").strip(),
        "call_notes": form.get("call_notes", "").strip(),
        "account_manager": form.get("account_manager", ""),
        "assigned_staff": form.get("assigned_staff", "").strip(),
        "staff_start_date": form.get("staff_start_date", ""),
        "internal_notes": form.get("internal_notes", "").strip(),
        "followup_actions": form.get("followup_actions", "").strip(),
        "discovery_date": form.get("discovery_date", "") or date.today().isoformat(),
    }

def insert_client(data, is_draft=False):
    db = get_db()
    cols = list(data.keys())
    placeholders = ", ".join("?" for _ in cols)
    try:
        cur = db.execute(
            f"INSERT INTO clients ({', '.join(cols)}, is_draft) VALUES ({placeholders}, ?)",
            list(data.values()) + [1 if is_draft else 0],
        )
        new_id = cur.lastrowid
        db.execute(
            "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
            (new_id, "Discovery form created"),
        )
        db.commit()
        logger.info("insert_client id=%s is_draft=%s", new_id, is_draft)
        return new_id
    except sqlite3.Error:
        db.rollback()
        logger.exception("insert_client failed")
        raise


def update_client(client_id, data, *, set_draft=None, timeline_event=None):
    db = get_db()
    cols = list(data.keys())
    sets = ", ".join(f"{c}=?" for c in cols)
    params = list(data.values())
    if set_draft is not None:
        sets += ", is_draft=?"
        params.append(1 if set_draft else 0)
    sets += ", updated_at=datetime('now')"
    params.append(client_id)
    try:
        db.execute(f"UPDATE clients SET {sets} WHERE id=?", params)
        if timeline_event:
            db.execute(
                "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
                (client_id, timeline_event),
            )
        db.commit()
        logger.info(
            "update_client id=%s set_draft=%s event=%s",
            client_id,
            set_draft,
            timeline_event,
        )
        return client_id
    except sqlite3.Error:
        db.rollback()
        logger.exception("update_client failed id=%s", client_id)
        raise

def parse_json_field(value):
    if not value:
        return []
    try:
        v = json.loads(value)
        return v if isinstance(v, list) else []
    except Exception:
        return []

# Make helpers available in templates
@app.context_processor
def inject_globals():
    return {
        "REFERRAL_SOURCES": REFERRAL_SOURCES,
        "PLANS": PLANS,
        "PAYMENT_STATUSES": PAYMENT_STATUSES,
        "TASK_DELIVERY_METHODS": TASK_DELIVERY_METHODS,
        "TASK_CONFIRMATION_OPTS": TASK_CONFIRMATION_OPTS,
        "WORK_DELIVERY_OPTS": WORK_DELIVERY_OPTS,
        "DAILY_SUMMARY_FORMATS": DAILY_SUMMARY_FORMATS,
        "DIRECT_CALL_OPTS": DIRECT_CALL_OPTS,
        "BUSINESS_TYPES": BUSINESS_TYPES,
        "REVENUE_RANGES": REVENUE_RANGES,
        "SOFTWARE_OPTIONS": SOFTWARE_OPTIONS,
        "ADMIN_HOURS": ADMIN_HOURS,
        "COMM_METHODS": COMM_METHODS,
        "UPDATE_FREQUENCIES": UPDATE_FREQUENCIES,
        "UPDATE_FORMATS": UPDATE_FORMATS,
        "RESPONSE_TIMES": RESPONSE_TIMES,
        "LANGUAGES": LANGUAGES,
        "ACCOUNT_MANAGERS": ACCOUNT_MANAGERS,
        "STATUSES": STATUSES,
        "TASK_GROUPS": TASK_GROUPS,
        "today": date.today().isoformat(),
        "parse_json_field": parse_json_field,
        "logged_in": session.get("logged_in", False),
    }

# ---------------------------------------------------------------- Dashboard

@app.route("/")
@login_required
def dashboard():
    db = get_db()
    q = request.args.get("q", "").strip()
    if q:
        like = f"%{q}%"
        clients = db.execute(
            "SELECT * FROM clients WHERE full_name LIKE ? OR business_name LIKE ? "
            "ORDER BY is_draft DESC, created_at DESC",
            (like, like),
        ).fetchall()
    else:
        clients = db.execute(
            "SELECT * FROM clients ORDER BY is_draft DESC, created_at DESC"
        ).fetchall()

    logger.info(
        "dashboard q=%r total=%s drafts=%s db=%s",
        q or None,
        len(clients),
        sum(1 for c in clients if c["is_draft"]),
        os.path.abspath(DB_PATH),
    )

    total_active = db.execute(
        "SELECT COUNT(*) AS n FROM clients WHERE status='Active' AND is_draft=0"
    ).fetchone()["n"]
    pending_staff = db.execute(
        "SELECT COUNT(*) AS n FROM clients WHERE (assigned_staff IS NULL OR assigned_staff='') AND is_draft=0"
    ).fetchone()["n"]
    discovery_scheduled = db.execute(
        "SELECT COUNT(*) AS n FROM clients WHERE status='Discovery Pending' AND is_draft=0"
    ).fetchone()["n"]

    return render_template(
        "dashboard.html",
        clients=clients,
        q=q,
        stats={
            "active": total_active,
            "pending_staff": pending_staff,
            "discovery": discovery_scheduled,
        },
    )

# ---------------------------------------------------------------- New / Edit Client

@app.route("/clients/new", methods=["GET", "POST"])
@login_required
def new_client():
    if request.method == "POST":
        action = request.form.get("action", "save")
        data = parse_form_to_client(request.form)
        if not data["full_name"] or not data["business_name"] or not data["email"] or not data["country"] or not data["timezone"]:
            flash("Please fill in all required fields.", "error")
            return render_template("client_form.html", client=None, form=request.form, mode="new")
        try:
            cid = insert_client(data, is_draft=(action == "draft"))
            if action == "save":
                db = get_db()
                db.execute(
                    "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
                    (cid, "Client finalized"),
                )
                db.commit()
                logger.info("new_client finalized id=%s", cid)
        except sqlite3.Error:
            flash("Could not save client. Please try again.", "error")
            logger.exception("new_client save failed")
            return render_template("client_form.html", client=None, form=request.form, mode="new")
        if action == "draft":
            flash("Draft saved.", "success")
            return redirect(url_for("edit_client", client_id=cid))
        flash("Client saved. Generating brief…", "success")
        return redirect(url_for("client_brief", client_id=cid))
    return render_template("client_form.html", client=None, form={}, mode="new")

@app.route("/clients/<int:client_id>/edit", methods=["GET", "POST"])
@login_required
def edit_client(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action", "save")
        data = parse_form_to_client(request.form)
        try:
            if action == "draft":
                update_client(client_id, data, set_draft=True)
            else:
                event = "Client finalized" if client["is_draft"] else "Client updated"
                update_client(client_id, data, set_draft=False, timeline_event=event)
                logger.info("edit_client saved id=%s event=%s", client_id, event)
        except sqlite3.Error:
            flash("Could not save client. Please try again.", "error")
            logger.exception("edit_client save failed id=%s", client_id)
            return render_template("client_form.html", client=client, form=request.form, mode="edit")
        if action == "draft":
            flash("Draft saved.", "success")
            return redirect(url_for("edit_client", client_id=client_id))
        flash("Client updated. Brief regenerated.", "success")
        return redirect(url_for("client_brief", client_id=client_id))
    return render_template("client_form.html", client=client, form=client, mode="edit")

@app.route("/clients/<int:client_id>/autosave", methods=["POST"])
@login_required
def autosave_client(client_id):
    data = parse_form_to_client(request.form)
    try:
        if client_id == 0:
            cid = insert_client(data, is_draft=True)
            logger.info("autosave created draft id=%s", cid)
            return jsonify({"ok": True, "client_id": cid, "saved_at": datetime.utcnow().isoformat()})
        db = get_db()
        row = db.execute("SELECT id FROM clients WHERE id=?", (client_id,)).fetchone()
        if not row:
            logger.warning("autosave client not found id=%s", client_id)
            return jsonify({"ok": False, "error": "not found"}), 404
        update_client(client_id, data)
        logger.info("autosave updated id=%s (is_draft preserved)", client_id)
        return jsonify({"ok": True, "client_id": client_id, "saved_at": datetime.utcnow().isoformat()})
    except sqlite3.Error as exc:
        logger.exception("autosave failed id=%s", client_id)
        return jsonify({"ok": False, "error": str(exc)}), 500

# ---------------------------------------------------------------- Client View

@app.route("/clients/<int:client_id>")
@login_required
def view_client(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    notes = db.execute(
        "SELECT * FROM client_notes WHERE client_id=? ORDER BY created_at DESC", (client_id,)
    ).fetchall()
    timeline = db.execute(
        "SELECT * FROM client_timeline WHERE client_id=? ORDER BY event_date ASC", (client_id,)
    ).fetchall()
    return render_template("client_view.html", client=client, notes=notes, timeline=timeline)

@app.route("/clients/<int:client_id>/status", methods=["POST"])
@login_required
def update_status(client_id):
    new_status = request.form.get("status")
    if new_status not in STATUSES:
        abort(400)
    db = get_db()
    db.execute("UPDATE clients SET status=?, updated_at=datetime('now') WHERE id=?", (new_status, client_id))
    db.execute(
        "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
        (client_id, f"Status changed to {new_status}"),
    )
    db.commit()
    flash(f"Status updated to {new_status}.", "success")
    return redirect(url_for("view_client", client_id=client_id))

@app.route("/clients/<int:client_id>/notes", methods=["POST"])
@login_required
def add_note(client_id):
    note = request.form.get("note", "").strip()
    if note:
        db = get_db()
        db.execute("INSERT INTO client_notes (client_id, note) VALUES (?, ?)", (client_id, note))
        db.commit()
        flash("Note added.", "success")
    return redirect(url_for("view_client", client_id=client_id))

@app.route("/clients/<int:client_id>/archive", methods=["POST"])
@login_required
def archive_client(client_id):
    db = get_db()
    db.execute("UPDATE clients SET status='On Hold' WHERE id=?", (client_id,))
    db.execute(
        "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
        (client_id, "Client archived"),
    )
    db.commit()
    flash("Client archived.", "success")
    return redirect(url_for("dashboard"))

# ---------------------------------------------------------------- Client Brief

MANDATORY_PDF_FIELDS = [
    ("full_name",           "Client Full Name"),
    ("plan",                "Plan Selected"),
    ("contract_start_date", "Contract Start Date"),
]

def _check_mandatory(client):
    missing = []
    for field, label in MANDATORY_PDF_FIELDS:
        val = client[field]
        if not val or not str(val).strip():
            missing.append(label)
    return missing

@app.route("/clients/<int:client_id>/brief")
@login_required
def client_brief(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    missing_fields = _check_mandatory(client)
    if not missing_fields:
        existing = db.execute(
            "SELECT 1 FROM client_timeline WHERE client_id=? AND event='Client brief generated' LIMIT 1",
            (client_id,),
        ).fetchone()
        if not existing:
            db.execute(
                "INSERT INTO client_timeline (client_id, event) VALUES (?, ?)",
                (client_id, "Client brief generated"),
            )
            db.commit()
    return render_template(
        "client_brief.html",
        client=client,
        missing_fields=missing_fields,
        today=date.today().strftime("%B %d, %Y"),
    )

@app.route("/clients/<int:client_id>/brief.pdf")
@login_required
def client_brief_pdf(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    missing = _check_mandatory(client)
    if missing:
        items_html = "".join(f"<li>{m}</li>" for m in missing)
        return (
            f"""<!DOCTYPE html><html><body style="font-family:sans-serif;padding:48px">
            <div style="background:#fff0f0;border:2px solid #c00;border-radius:6px;padding:24px 28px;max-width:560px">
            <p style="font-weight:700;color:#900;margin:0 0 10px">Cannot generate PDF</p>
            <p style="color:#444;margin:0 0 12px">Please complete the following fields before generating the Client Brief:</p>
            <ul style="color:#900;margin:0;padding-left:20px">{items_html}</ul>
            </div></body></html>""",
            400,
        )
    pdf_bytes = generate_brief_pdf(client)
    filename = f"Karyaa_Brief_{(client['full_name'] or 'client').replace(' ', '_')}.pdf"
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )

def _val(v):
    """Return stripped string or '' for None/blank."""
    if v is None:
        return ""
    return str(v).strip()

def _list_val(json_field):
    """Return comma-joined list or '' if empty."""
    items = parse_json_field(json_field)
    items = [i for i in items if i and str(i).strip()]
    return ", ".join(items) if items else ""

def _split_plan(plan):
    """'Growth $400/month' -> ('Growth', '$400'). 'Enterprise' -> ('Enterprise', '')."""
    if not plan or not plan.strip():
        return ("", "")
    if "$" in plan:
        name, rest = plan.split("$", 1)
        price = "$" + rest.split("/")[0].strip()
        return (name.strip(), price)
    return (plan.strip(), "")

def _group_selected_tasks(selected):
    """Return [(category, [task,...]), ...] preserving TASK_GROUPS order."""
    selected_set = {t for t in selected if t}
    grouped = []
    for cat, tasks in TASK_GROUPS.items():
        matches = [t for t in tasks if t in selected_set]
        if matches:
            grouped.append((cat, matches))
    catalogued = {t for tasks in TASK_GROUPS.values() for t in tasks}
    extras = [t for t in selected if t and t not in catalogued]
    if extras:
        grouped.append(("Additional Services", extras))
    return grouped

def _format_date(iso_str):
    if not iso_str:
        return ""
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(iso_str, fmt).strftime("%B %d, %Y")
        except (ValueError, TypeError):
            continue
    return iso_str

def _build_brief_context(client):
    selected_tasks = parse_json_field(client["tasks_selected"])
    plan_name, plan_price = _split_plan(client["plan"])

    pains = [p for p in (client["pain_point_1"], client["pain_point_2"], client["pain_point_3"]) if p and p.strip()]

    return {
        "client":               client,
        "today":                date.today().strftime("%B %d, %Y"),
        "discovery_date_fmt":   _format_date(client["discovery_date"]),
        "contract_start_fmt":   _format_date(client["contract_start_date"]),
        # Names / contact
        "full_name":            _val(client["full_name"]),
        "business_name":        _val(client["business_name"]),
        "email":                _val(client["email"]),
        "whatsapp":             _val(client["whatsapp"]),
        "country":              _val(client["country"]),
        "timezone":             _val(client["timezone"]),
        "referral_source":      _val(client["referral_source"]),
        # Section B — Business
        "business_types_str":   _list_val(client["business_types"]),
        "countries_sold":       _val(client["countries_sold"]),
        "employee_count":       _val(client["employee_count"]),
        "software_str":         _list_val(client["software_used"]),
        "has_backoffice":       _val(client["has_backoffice"]),
        "backoffice_details":   _val(client["backoffice_details"]),
        # Section C — Pain points
        "pains":                pains,
        "admin_hours":          _val(client["admin_hours"]),
        "time_freed_use":       _val(client["time_freed_use"]),
        "outsourced_before":    _val(client["outsourced_before"]),
        "outsource_history":    _val(client["outsource_history"]),
        # Section D — Tasks
        "grouped_tasks":        _group_selected_tasks(selected_tasks),
        "has_tasks":            bool(selected_tasks),
        "priority_task":        _val(client["priority_task"]),
        "out_of_scope":         _val(client["out_of_scope"]),
        # Plan
        "plan_name":            plan_name,
        "plan_price":           plan_price,
        "payment_status":       _val(client["payment_status"]),
        # Section E — Communication
        "comm_method":          _val(client["comm_method"]),
        "task_delivery_method": _val(client["task_delivery_method"]),
        "task_time":            _val(client["task_time"]),
        "task_confirmation":    _val(client["task_confirmation"]),
        "work_delivery":        _val(client["work_delivery"]),
        "update_frequency":     _val(client["update_frequency"]),
        "update_format":        _val(client["update_format"]),
        "working_hours":        _val(client["working_hours"]),
        "response_time":        _val(client["response_time"]),
        "languages_str":        _list_val(client["languages"]),
        "daily_summary":        _val(client["daily_summary"]),
        "daily_summary_format": _val(client["daily_summary_format"]),
        "daily_summary_time":   _val(client["daily_summary_time"]),
        "wa_group_name":        _val(client["wa_group_name"]),
        "wa_group_members":     _val(client["wa_group_members"]),
        "wa_supervisor_in_group": _val(client["wa_supervisor_in_group"]),
        "wa_candidate_in_group":  _val(client["wa_candidate_in_group"]),
        "direct_call":          _val(client["direct_call"]),
        # Section F — Success
        "success_3mo":          _val(client["success_3mo"]),
        "renew_factor":         _val(client["renew_factor"]),
        "concerns":             _val(client["concerns"]),
    }

def generate_brief_pdf(client):
    ctx = _build_brief_context(client)
    html_str = render_template("brief_pdf.html", **ctx)

    static_dir = os.path.join(BASE_DIR, "static")
    base_url = f"file://{static_dir}/"

    pdf_bytes = WeasyprintHTML(
        string=html_str,
        base_url=base_url,
    ).write_pdf()

    return pdf_bytes

# ---------------------------------------------------------------- Staff

@app.route("/staff", methods=["GET"])
@login_required
def staff_list():
    db = get_db()
    staff = db.execute("SELECT * FROM staff ORDER BY created_at DESC").fetchall()
    return render_template("staff.html", staff=staff)

@app.route("/staff/new", methods=["POST"])
@login_required
def staff_new():
    db = get_db()
    skills = json.dumps(request.form.getlist("skills"))
    salary_raw = request.form.get("salary", "").strip()
    try:
        salary = float(salary_raw) if salary_raw else None
    except ValueError:
        salary = None
    db.execute(
        """INSERT INTO staff (name, contact, role, skills, salary, availability, assigned_to, start_date)
           VALUES (?,?,?,?,?,?,?,?)""",
        (
            request.form.get("name", "").strip(),
            request.form.get("contact", "").strip(),
            request.form.get("role", "").strip(),
            skills,
            salary,
            request.form.get("availability", "Available"),
            request.form.get("assigned_to", "").strip(),
            request.form.get("start_date", ""),
        ),
    )
    db.commit()
    flash("Staff member added.", "success")
    return redirect(url_for("staff_list"))

@app.route("/staff/<int:sid>/delete", methods=["POST"])
@login_required
def staff_delete(sid):
    db = get_db()
    db.execute("DELETE FROM staff WHERE id=?", (sid,))
    db.commit()
    flash("Staff member removed.", "success")
    return redirect(url_for("staff_list"))

# ---------------------------------------------------------------- Health

@app.route("/healthz")
def healthz():
    return {"ok": True}

# ---------------------------------------------------------------- Run

ensure_database_path()
logger.info("Using database: %s", os.path.abspath(DB_PATH))

with app.app_context():
    init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
