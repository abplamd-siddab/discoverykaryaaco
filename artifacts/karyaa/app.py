import os
import io
import json
import sqlite3
from datetime import datetime, date
from functools import wraps
from flask import (
    Flask, request, redirect, url_for, render_template, session,
    flash, jsonify, send_file, abort, g
)
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "karyaa.db")
PASSWORD = "karyaa2024"

NAVY = colors.HexColor("#0D1B2A")
NAVY_LIGHT = colors.HexColor("#112236")
GOLD = colors.HexColor("#C8962A")
TEAL = colors.HexColor("#1A7A7A")
WHITE = colors.white
GREY = colors.HexColor("#B0BEC5")

app = Flask(__name__, template_folder="templates", static_folder="static")
_secret = os.environ.get("SESSION_SECRET")
if not _secret:
    # Dev fallback only — generate a fresh per-process secret so sessions can't be forged across restarts.
    _secret = os.urandom(32).hex()
app.secret_key = _secret

# ---------------------------------------------------------------- DB

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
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

def upsert_client(client_id, data, is_draft=False):
    db = get_db()
    cols = list(data.keys())
    if client_id:
        sets = ", ".join(f"{c}=?" for c in cols)
        db.execute(
            f"UPDATE clients SET {sets}, is_draft=?, updated_at=datetime('now') WHERE id=?",
            list(data.values()) + [1 if is_draft else 0, client_id],
        )
        db.commit()
        return client_id
    placeholders = ", ".join("?" for _ in cols)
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
    return new_id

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
            "SELECT * FROM clients WHERE is_draft=0 AND (full_name LIKE ? OR business_name LIKE ?) ORDER BY created_at DESC",
            (like, like),
        ).fetchall()
    else:
        clients = db.execute(
            "SELECT * FROM clients WHERE is_draft=0 ORDER BY created_at DESC"
        ).fetchall()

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
        cid = upsert_client(None, data, is_draft=(action == "draft"))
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
        upsert_client(client_id, data, is_draft=(action == "draft"))
        if action == "draft":
            flash("Draft saved.", "success")
            return redirect(url_for("edit_client", client_id=client_id))
        flash("Client updated. Brief regenerated.", "success")
        return redirect(url_for("client_brief", client_id=client_id))
    return render_template("client_form.html", client=client, form=client, mode="edit")

@app.route("/clients/<int:client_id>/autosave", methods=["POST"])
@login_required
def autosave_client(client_id):
    db = get_db()
    data = parse_form_to_client(request.form)
    if client_id == 0:
        cid = upsert_client(None, data, is_draft=True)
        return jsonify({"ok": True, "client_id": cid, "saved_at": datetime.utcnow().isoformat()})
    client = db.execute("SELECT id FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        return jsonify({"ok": False, "error": "not found"}), 404
    upsert_client(client_id, data, is_draft=True)
    return jsonify({"ok": True, "client_id": client_id, "saved_at": datetime.utcnow().isoformat()})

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

@app.route("/clients/<int:client_id>/brief")
@login_required
def client_brief(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    # Log a timeline event the first time a brief is generated for this client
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
    return render_template("client_brief.html", client=client)

@app.route("/clients/<int:client_id>/brief.pdf")
@login_required
def client_brief_pdf(client_id):
    db = get_db()
    client = db.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone()
    if not client:
        abort(404)
    pdf_bytes = generate_brief_pdf(client)
    filename = f"Karyaa_Brief_{(client['full_name'] or 'client').replace(' ', '_')}.pdf"
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )

def generate_brief_pdf(client):
    buf = io.BytesIO()

    PAGE_W, PAGE_H = LETTER
    L_MARGIN = 0.7 * inch
    R_MARGIN = 0.7 * inch
    CONTENT_W = PAGE_W - L_MARGIN - R_MARGIN

    HEADER_H = 108          # height of the full-bleed navy header band
    HEADER_GOLD_LINE = 1.5  # thickness of gold rule below header
    TOP_MARGIN = HEADER_H + 22
    BOT_MARGIN = 0.75 * inch

    GREY_BAND = colors.HexColor("#F5F5F5")
    NAVY_DARK = colors.HexColor("#0D1B2A")
    DIM = colors.HexColor("#555555")

    # ---- canvas callbacks ----

    def _draw_header_footer(canvas, doc):
        canvas.saveState()

        # Full-bleed navy header rectangle
        canvas.setFillColor(NAVY_DARK)
        canvas.rect(0, PAGE_H - HEADER_H, PAGE_W, HEADER_H, fill=1, stroke=0)

        # "karyaa" in white — large serif
        canvas.setFillColor(WHITE)
        canvas.setFont("Times-Bold", 44)
        canvas.drawString(L_MARGIN, PAGE_H - 62, "karyaa")

        # "YOUR TEAM IN INDIA" in gold, spaced caps
        canvas.setFillColor(GOLD)
        canvas.setFont("Helvetica", 9)
        canvas.drawString(L_MARGIN + 2, PAGE_H - 82, "Y O U R   T E A M   I N   I N D I A")

        # Thin gold rule at the very bottom edge of the header
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(HEADER_GOLD_LINE)
        canvas.line(0, PAGE_H - HEADER_H, PAGE_W, PAGE_H - HEADER_H)

        # Footer gold rule
        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(0.6)
        canvas.line(L_MARGIN, BOT_MARGIN - 4, PAGE_W - R_MARGIN, BOT_MARGIN - 4)

        # Footer text
        canvas.setFillColor(DIM)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawCentredString(
            PAGE_W / 2,
            BOT_MARGIN - 16,
            "Authorised by Karyaa  ·  karyaa.co  ·  hello@karyaa.co",
        )

        # Page number
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(
            PAGE_W - R_MARGIN,
            BOT_MARGIN - 16,
            f"Page {doc.page}",
        )

        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=LETTER,
        leftMargin=L_MARGIN, rightMargin=R_MARGIN,
        topMargin=TOP_MARGIN, bottomMargin=BOT_MARGIN,
        onFirstPage=_draw_header_footer,
        onLaterPages=_draw_header_footer,
    )

    styles = getSampleStyleSheet()

    h1_style = ParagraphStyle(
        "DocTitle", parent=styles["Normal"],
        fontName="Times-Bold", fontSize=18, leading=22,
        textColor=NAVY_DARK, spaceBefore=0, spaceAfter=10,
    )
    h2_style = ParagraphStyle(
        "SecHead", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=10.5, leading=14,
        textColor=NAVY_DARK, spaceBefore=0, spaceAfter=0,
    )
    body_style = ParagraphStyle(
        "Body", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=14,
        textColor=NAVY_DARK,
    )
    label_style = ParagraphStyle(
        "Label", parent=body_style,
        fontName="Helvetica-Bold", textColor=NAVY_DARK,
    )
    meta_label_style = ParagraphStyle(
        "MetaLabel", parent=body_style,
        fontName="Helvetica-Bold", fontSize=9,
        textColor=colors.HexColor("#444444"),
    )
    sig_style = ParagraphStyle(
        "Sig", parent=body_style, fontSize=10, leading=20,
    )

    def section_heading(title):
        """Returns a grey-band section heading Table."""
        head = Table(
            [[Paragraph(title.upper(), h2_style)]],
            colWidths=[CONTENT_W],
        )
        head.setStyle(TableStyle([
            ("BACKGROUND",    (0, 0), (-1, -1), GREY_BAND),
            ("LEFTPADDING",   (0, 0), (-1, -1), 8),
            ("RIGHTPADDING",  (0, 0), (-1, -1), 8),
            ("TOPPADDING",    (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LINEABOVE",     (0, 0), (-1, 0),  0.6, GOLD),
        ]))
        return head

    story = []

    # ---- Document title block ----
    story.append(Paragraph("Client Brief", h1_style))

    meta = [
        ["Date",             date.today().strftime("%B %d, %Y")],
        ["Client Name",      client["full_name"] or "—"],
        ["Business Name",    client["business_name"] or "—"],
        ["Plan",             client["plan"] or "—"],
        ["Contract Start",   client["contract_start_date"] or "—"],
    ]
    meta_table = Table(
        [[Paragraph(k, meta_label_style), Paragraph(v, body_style)] for k, v in meta],
        colWidths=[1.55 * inch, CONTENT_W - 1.55 * inch],
    )
    meta_table.setStyle(TableStyle([
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LINEBELOW",     (0, -1), (-1, -1), 0.6, GOLD),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 14))

    # ---- Services Agreed ----
    story.append(section_heading("Services Agreed"))
    story.append(Spacer(1, 8))
    tasks = parse_json_field(client["tasks_selected"])
    if tasks:
        for task in tasks:
            story.append(Paragraph(f"•\u2002{task}", body_style))
    else:
        story.append(Paragraph("No services agreed yet.", body_style))
    if client["priority_task"]:
        story.append(Spacer(1, 6))
        story.append(Paragraph(f"<b>Priority Task:</b> {client['priority_task']}", body_style))
    story.append(Spacer(1, 14))

    # ---- Communication Protocol ----
    story.append(section_heading("Communication Protocol"))
    story.append(Spacer(1, 8))
    comm_rows = [
        ("Preferred method",      client["comm_method"]),
        ("Update frequency",      client["update_frequency"]),
        ("Update format",         client["update_format"]),
        ("Working hours",         client["working_hours"]),
        ("Expected response time",client["response_time"]),
        ("Staff languages",       ", ".join(parse_json_field(client["languages"]))),
    ]
    comm_data = [
        [Paragraph(k, label_style), Paragraph(v or "—", body_style)]
        for k, v in comm_rows
    ]
    comm_table = Table(comm_data, colWidths=[1.9 * inch, CONTENT_W - 1.9 * inch])
    comm_table.setStyle(TableStyle([
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(comm_table)
    story.append(Spacer(1, 14))

    # ---- Success Goals ----
    story.append(section_heading("Success Goals"))
    story.append(Spacer(1, 8))
    has_success = False
    for label, field in [
        ("Success after 3 months", client["success_3mo"]),
        ("The one thing for renewal", client["renew_factor"]),
        ("Client concerns", client["concerns"]),
    ]:
        if field:
            story.append(Paragraph(f"<b>{label}:</b>", label_style))
            story.append(Paragraph(field, body_style))
            story.append(Spacer(1, 6))
            has_success = True
    if not has_success:
        story.append(Paragraph("No success criteria captured.", body_style))
    story.append(Spacer(1, 14))

    # ---- Out of Scope ----
    story.append(section_heading("What Is Out of Scope"))
    story.append(Spacer(1, 8))
    story.append(Paragraph(client["out_of_scope"] or "Nothing explicitly out of scope.", body_style))
    story.append(Spacer(1, 28))

    # ---- Signatures ----
    story.append(HRFlowable(width="100%", thickness=0.6, color=GOLD, spaceBefore=0, spaceAfter=12))
    sig_data = [
        [
            Paragraph("<b>Client Signature:</b>", label_style),
            Paragraph("______________________________", body_style),
            Paragraph("<b>Date:</b>", label_style),
            Paragraph("_______________", body_style),
        ],
        [
            Paragraph("<b>Karyaa Representative:</b>", label_style),
            Paragraph("______________________________", body_style),
            Paragraph("<b>Date:</b>", label_style),
            Paragraph("_______________", body_style),
        ],
    ]
    sig_table = Table(
        sig_data,
        colWidths=[1.6 * inch, 2.3 * inch, 0.55 * inch, 1.6 * inch],
    )
    sig_table.setStyle(TableStyle([
        ("VALIGN",        (0, 0), (-1, -1), "BOTTOM"),
        ("TOPPADDING",    (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(sig_table)

    doc.build(story)
    return buf.getvalue()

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

with app.app_context():
    init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, debug=False)
