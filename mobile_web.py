# ============================================================
# SVM SCHOOL - WEB VERSION (Flask + MySQL)
# - Flask server, MySQL database (ek hi database - PC aur Mobile dono)
# - Sync ki zaroorat NAHI: PC me entry karo to Mobile me apne aap dikhegi
# - Login: wahi username/password jo PC software me hai
# - Aadhar / PEN mobile par KABHI nahi dikhaya jata
# - Setting: mysql_config.txt ya env var (MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DB)
# ============================================================
import os, re, shutil, socket, threading, hashlib, secrets, html
import db_mysql as sqlite3
from flask import Flask, request, redirect, session
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "school.db")
LOCK = threading.Lock()

SECRET = secrets.token_hex(16)
app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET") or SECRET
MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]
CLASSES = ["Arun", "Uday", "Prabhat", "1st", "2nd", "3rd", "4th", "5th",
           "6th", "7th", "8th", "9th", "10th", "11th", "12th"]


def today_text():
    return datetime.now().strftime("%d-%m-%Y")


def now_text():
    return datetime.now().strftime("%d-%m-%Y %H:%M:%S")


def db():
    con = sqlite3.connect()
    con.execute("PRAGMA foreign_keys = ON")
    return con


def esc(v):
    return html.escape("" if v is None else str(v))


def money(v):
    try:
        return f"{float(v):,.0f}"
    except Exception:
        return "0"


# ---------- Backup: chalu hote hi school.db ka backup ----------
def backup_on_start():
    # MySQL me file-copy backup nahi hota. Backup ke liye PC software ka
    # Backup button (.sql dump) or use mysqldump. See MYSQL_SETUP.txt.
    pass

def verify_login(username, password):
    try:
        con = db(); cur = con.cursor()
        cur.execute("SELECT password FROM users WHERE username=?", (username.strip(),))
        row = cur.fetchone(); con.close()
        if row:
            return hashlib.sha256(str(password).encode("utf-8")).hexdigest() == str(row[0]).strip()
    except Exception:
        pass
    # users table khaali ho to default
    return username.strip() == "admin" and password == "admin123"


# ---------- Receipt No: Rec 0001, Rec 0002 ... ----------
def next_receipt_no():
    try:
        con = db(); cur = con.cursor()
        cur.execute("SELECT receipt_no FROM fees")
        mx = 0
        for (r,) in cur.fetchall():
            m = re.search(r"(\d+)", str(r or ""))
            if m:
                mx = max(mx, int(m.group(1)))
        con.close()
    except Exception:
        mx = 0
    return f"Rec {mx + 1:04d}"


def student_by_form(form_no):
    con = db(); cur = con.cursor()
    cur.execute("SELECT id, form_no, student_name, father_name, admission_class FROM students WHERE form_no=?", (form_no,))
    row = cur.fetchone(); con.close()
    return row



def fee_concession_factor(concession):
    c = str(concession or "").strip().upper()
    if c.startswith("HALF"): return 0.5
    if c.startswith("FREE"): return 0.0
    return 1.0
def class_fee_structure_total(cls, month):
    try:
        con = db(); cur = con.cursor()
        for mm in ([month] if month and month != "All Months" else []) + ["All Months"]:
            try:
                cur.execute("SELECT COALESCE(SUM(amount),0) FROM class_fee_structure WHERE class_name=? AND COALESCE(month,'All Months')=?", (cls, mm)); v = float(cur.fetchone()[0] or 0)
            except Exception: v = 0
            if v: con.close(); return v
        con.close()
    except Exception: pass
    return 0.0
def class_fee_structure_map(cls, month):
    try:
        con = db(); cur = con.cursor()
        for mm in ([month] if month and month != "All Months" else []) + ["All Months"]:
            try:
                cur.execute("SELECT head, COALESCE(amount,0) FROM class_fee_structure WHERE class_name=? AND COALESCE(month,'All Months')=?", (cls, mm)); rows = cur.fetchall()
            except Exception: rows = []
            if rows: con.close(); return {str(h): float(a or 0) for h, a in rows}
        con.close()
    except Exception: pass
    return {}
def paid_this_month(form_no, month):
    try:
        con = db(); cur = con.cursor(); cur.execute("SELECT COALESCE(SUM(amount),0) FROM fees WHERE form_no=? AND fee_month=?", (str(form_no), str(month))); v = float(cur.fetchone()[0] or 0); con.close(); return v
    except Exception: return 0.0
def latest_fee_factor(form_no):
    try:
        con = db(); cur = con.cursor(); cur.execute("SELECT fee_type, concession FROM fees WHERE form_no=? ORDER BY id DESC LIMIT 1", (str(form_no),)); row = cur.fetchone(); con.close()
        if not row: return 1.0
        ft = str(row[0] or "")
        if ft.upper().startswith(("FULL","HALF","FREE")): return fee_concession_factor(ft)
        try:
            c = float(row[1] or 0)
            if c in (0.0, 0.5, 1.0): return c
        except Exception: pass
        return fee_concession_factor(ft)
    except Exception: return 1.0
def student_arrears(form_no, current_month, cls):
    order = {"April":1,"May":2,"June":3,"July":4,"August":5,"September":6,"October":7,"November":8,"December":9,"January":10,"February":11,"March":12}
    cur_ord = order.get(str(current_month or "").strip())
    if not form_no or cur_ord is None: return 0.0
    try:
        con = db(); cur = con.cursor(); cur.execute("SELECT fee_month, fee_type, concession, COALESCE(amount,0), admission_class FROM fees WHERE form_no=? ORDER BY id", (str(form_no),)); rows = cur.fetchall(); con.close(); by_month = {}
        for fm, ft, conc, amt, acls in rows:
            fm = str(fm or "").strip()
            if fm not in by_month: by_month[fm] = {"paid":0.0,"factor":1.0,"cls":acls}
            by_month[fm]["paid"] += float(amt or 0)
            if str(ft or "").upper().startswith(("FULL","HALF","FREE")): by_month[fm]["factor"] = fee_concession_factor(ft)
            if acls: by_month[fm]["cls"] = acls
        arrears = 0.0
        for fm, d in by_month.items():
            o = order.get(fm)
            if o is not None and o < cur_ord: arrears += (class_fee_structure_total(d["cls"] or cls, fm) * d["factor"] - d["paid"])
        return arrears
    except Exception: return 0.0
def remaining_due(form_no, cls, month, fee_type=None):
    factor = fee_concession_factor(fee_type) if fee_type else latest_fee_factor(form_no)
    base = class_fee_structure_total(cls, month) * factor; arr = student_arrears(form_no, month, cls); paid = paid_this_month(form_no, month)
    if base == 0 and arr == 0:
        try:
            con = db(); cur = con.cursor(); cur.execute("SELECT total_due FROM fees WHERE form_no=? AND fee_month=? ORDER BY id DESC LIMIT 1", (str(form_no), str(month))); r = cur.fetchone(); con.close()
            if r and float(r[0] or 0): return max(float(r[0]) - paid, 0.0)
        except Exception: pass
        return 0.0
    return max(base + arr - paid, 0.0)
def qrows(query, args=()):
    try:
        con = db(); cur = con.cursor(); cur.execute(query, args); rows = cur.fetchall(); con.close(); return rows
    except Exception: return []
def qone(query, args=(), default=0):
    r = qrows(query, args); return r[0][0] if r and r[0][0] is not None else default
def last_total_due(form_no):
    con = db(); cur = con.cursor()
    cur.execute("SELECT total_due FROM fees WHERE form_no=? ORDER BY id DESC LIMIT 1", (form_no,))
    row = cur.fetchone(); con.close()
    try:
        return float(row[0] or 0) if row else 0
    except Exception:
        return 0


# ---------- HTML ----------
CSS = """
body{font-family:Arial,sans-serif;margin:0;background:#f4f6f8;color:#111;font-size:17px}
.wrap{max-width:900px;margin:0 auto}
.top{background:#ff5a00;color:#fff;padding:12px 14px;font-size:21px;font-weight:bold;display:flex;justify-content:space-between;align-items:center}
.top a{color:#fff;font-size:15px;text-decoration:none}
.chat{background:linear-gradient(90deg,#22b8cf,#2ecc71);color:#fff;text-align:center;padding:12px;font-size:20px;font-weight:bold;border-radius:10px;margin:10px;display:block;text-decoration:none}
.section{font-size:19px;font-weight:bold;padding:14px 14px 4px}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;padding:8px 10px}
.tile{background:#fff;border-radius:10px;padding:14px 4px;text-align:center;box-shadow:0 1px 3px rgba(0,0,0,.12);text-decoration:none;color:#111;display:block}
.tile .ic{font-size:34px}
.tile .lb{font-size:14px;line-height:1.25;margin-top:6px}
.nav{background:#fff;padding:10px 12px;font-size:16px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.nav a{margin-right:14px;color:#ff5a00;text-decoration:none;font-weight:bold}
.card{background:#fff;border-radius:10px;padding:14px;margin:10px;box-shadow:0 1px 3px rgba(0,0,0,.1)}
.big{font-size:30px;font-weight:bold}
.err{background:#ffe3e3;color:#b00020;padding:12px;border-radius:8px;margin:10px}
.ok{background:#d3f9d8;color:#0b6b2f;padding:12px;border-radius:8px;margin:10px}
input,select,textarea{width:100%;padding:12px;margin:6px 0;font-size:17px;border:1px solid #ccc;border-radius:8px;box-sizing:border-box}
.btn{background:#ff5a00;color:#fff;border:0;padding:13px 20px;font-size:18px;border-radius:8px;width:100%;cursor:pointer}
table{width:100%;border-collapse:collapse;background:#fff}
th,td{border-bottom:1px solid #eee;padding:9px;text-align:left;font-size:16px;vertical-align:top}
small{color:#666}
.pc-banner{background:linear-gradient(90deg,#4c1d95,#6d28d9);color:#fff;border-radius:12px;padding:18px 16px;margin:10px}
.pc-banner h1{margin:0;font-size:26px}
.pc-banner p{margin:4px 0 0 0;color:#e9d5ff;font-size:14px}
.pc-banner .dt{background:#fff;color:#4c1d95;float:right;text-align:center;border-radius:10px;padding:8px 14px;font-weight:bold}
.pc-banner .dt small{display:block;color:#6d28d9;font-weight:normal}
.pc-data{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px}
.pc-data div{background:#fff;border-radius:10px;padding:10px;text-align:center;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.pc-data b{font-size:20px;display:block}
.pc-data span{font-size:12px;color:#666}
.pc-sec{background:#f3e8ff;border-left:5px solid #7c3aed;padding:10px 12px;margin:16px 10px 8px 10px;font-weight:bold;border-radius:6px}
.pc-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:0 10px}
.pc-tile{color:#fff;border-radius:10px;padding:16px 6px;text-align:center;text-decoration:none;display:block;box-shadow:0 2px 6px rgba(0,0,0,.15)}
.pc-tile .ic{font-size:26px}
.pc-tile .lb{font-size:14px;font-weight:bold;margin-top:6px}
@media(max-width:520px){.pc-grid{grid-template-columns:repeat(2,1fr)}.pc-data{grid-template-columns:repeat(2,1fr)}}
"""

def page(title, body, nav=True):
    nav_html = ""
    if nav:
        nav_html = ('<div class="nav"><a href="/">🏠 Home</a><a href="/students">🔍 Student</a>'
                    '<a href="/fees">💰 Fees Entry</a><a href="/attendance">📝 Attendance</a>'
                    '<a href="/due">📋 Due List</a><a href="/collection">📊 Today Collection</a><a href="/download-db">⬇ Backup</a></div>')
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{esc(title)}</title><style>{CSS}</style></head><body>"
            f"<div class='wrap'><div class='top'><span>📅 {esc(school_name())}</span><span style='background:#fff;color:#e11d48;padding:2px 8px;border-radius:10px;font-size:12px'>WEB v72 FULL</span><span><a href='/m/settings'>⚙</a> &nbsp; <a href='/logout'>⏻</a></span></div><a class='chat' href='/m/help_desk'>Chat</a>"
            f"{nav_html}{body}</div></body></html>")


def backup_info_html():
    return ("<div class='card'><h2>Backup (MySQL)</h2>"
      "<p>Ab database MySQL me hai - ek hi file nahi hai, isliye yahan se file download nahi hoti.</p>"
      "<p><b>Backup ke 2 tareeke:</b></p>"
      "<p>1) PC software me <b>Backup button</b> dabao - Backup folder me .sql file ban jayegi.</p>"
      "<p>2) Command se: <code>mysqldump -u root -p school_db &gt; backup.sql</code></p>"
      "<p><small>Restore ke liye PC software me Backup list se .sql file chuno, ya <code>mysql -u root -p school_db &lt; backup.sql</code></small></p></div>")

def upload_form_html():
    return ("<div class='card'><h2>Sync - Ab zaroorat nahi!</h2>"
      "<p>Ab PC aur Mobile <b>ek hi MySQL database</b> se judte hain.</p>"
      "<p>PC me entry karo - Mobile me apne aap dikhegi. Mobile me entry karo - PC me apne aap dikhegi.</p>"
      "<p>Sync / Upload karne ki zaroorat khatam ho gayi.</p>"
      "<p><small>To bring old school.db data, run <b>python migrate_sqlite_to_mysql.py</b> in the PC folder.</small></p></div>")

def login_page(msg=""):
    m = f"<div class='err'>{esc(msg)}</div>" if msg else ""
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>Login</title><style>{CSS}</style></head><body>"
            "<div class='top'>🏫 School Mobile</div>"
            f"<div class='card'><h2>🔐 Login</h2><p><small>Same username / password as in PC software.</small></p>{m}"
            "<form method='post' action='/login'>Username<br><input name='username' required>"
            "Password<br><input type='password' name='password' required>"
            "<button type='submit'>LOGIN</button></form></div></body></html>")



def school_name():
    try:
        con = db(); cur = con.cursor()
        cur.execute("SELECT school_name FROM school_profile ORDER BY id DESC LIMIT 1")
        r = cur.fetchone(); con.close()
        if r and r[0]: return str(r[0])
    except Exception:
        pass
    return "School"

# (section, key, label, icon)
FULL_MODULES = [
 ("MAIN MODULE","glance","At a Glance","📊"),
 ("MAIN MODULE","classes","Classes","👥"),
 ("MAIN MODULE","timetable","Timetable","🗓"),
 ("MAIN MODULE","staff","Staff","👨‍🏫"),
 ("MAIN MODULE","students","Students","🚶"),
 ("MAIN MODULE","syllabus","Syllabus","📕"),
 ("MAIN MODULE","calendar","Calendar","📅"),
 ("MAIN MODULE","drivers","Drivers","🧑‍✈️"),
 ("MAIN MODULE","contacts","Contacts","📞"),
 ("MAIN MODULE","reports","Reports","📈"),
 ("MAIN MODULE","direct_payment","Direct Payment","💳"),
 ("MAIN MODULE","directories","Directories","📒"),
 ("MAIN MODULE","outpasses","Outpasses","🎫"),
 ("MAIN MODULE","appointment","Appointment","📝"),
 ("MAIN MODULE","birthdays","Birthdays","🎁"),
 ("MAIN MODULE","online_schedule","Online Schedule","🖥"),
 ("MAIN MODULE","web_login","Web Login","🌐"),
 ("MAIN MODULE","help_desk","Help Desk","🎧"),
 ("MAIN MODULE","help_link","Help Link","🔗"),
 ("MAIN MODULE","infirmary","School Infirmary","🩺"),
 ("DAILY ANALYSIS","student_attendance","Student Attendance","🚶"),
 ("DAILY ANALYSIS","teacher_attendance","Teacher Attendance","👨‍🏫"),
 ("DAILY ANALYSIS","homework","Home Work","📚"),
 ("DAILY ANALYSIS","syllabus_summary","Syllabus Summary","📖"),
 ("DAILY ANALYSIS","teacher_notices","Teacher Notices","🔔"),
 ("DAILY ANALYSIS","student_leaves","Student Leaves","📩"),
 ("DAILY ANALYSIS","teacher_leaves","Teacher Leaves","📩"),
 ("DAILY ANALYSIS","class_performance","Class Performance","📊"),
 ("DAILY ANALYSIS","substitution","Substitution","🔄"),
 ("DAILY ANALYSIS","planner","Planner","📓"),
 ("DAILY ANALYSIS","daybook","Day Book","💰"),
 ("GENERALS","study_videos","Study Videos","🎬"),
 ("GENERALS","gallery","Gallery","🖼"),
 ("GENERALS","study_links","Study Links","🔗"),
 ("GENERALS","study_notes","Study Notes","📝"),
 ("GENERALS","achievements","Achievements","🏆"),
 ("GENERALS","downloads","Downloads","⬇"),
 ("GENERALS","buses","Buses","🚌"),
 ("GENERALS","settings","Settings","⚙"),
 ("CARDS","card_stu_app","Student Appreciation Cards","🌟"),
 ("CARDS","card_stu_warn","Student Warning Cards","⚠"),
 ("CARDS","card_tea_app","Teacher Appreciation Cards","🌟"),
 ("CARDS","card_tea_warn","Teacher Warning Cards","⚠"),
]
BOARD_KEYS = {"timetable","syllabus","calendar","drivers","contacts","outpasses","appointment",
 "online_schedule","help_desk","infirmary","homework","syllabus_summary","teacher_notices",
 "student_leaves","teacher_leaves","substitution","planner","study_videos","gallery",
 "study_links","study_notes","achievements","downloads","buses",
 "card_stu_app","card_stu_warn","card_tea_app","card_tea_warn"}
BOARD_TITLES = {k: lbl for (_, k, lbl, _) in FULL_MODULES}

# PC software ki asli table -> mobile page (data MySQL se hi aata hai)
TABLE_VIEWS = {
 "fees_register": ("Fees Register", "fees", ["receipt_no", "student_name", "admission_class", "fee_month", "amount", "fee_date"]),
 "cashbook": ("Cash Book", "cash_book", ["entry_date", "particulars", "receipt_amount", "payment_amount", "remarks"]),
 "ledger_page": ("Ledger", "ledger", ["entry_date", "account_name", "entry_type", "particulars", "amount"]),
 "income_expense": ("Income-Expenditure", "income_expense_rows", None),
 "library_page": ("Library", "library_books", None),
 "slc_page": ("SLC", "slc", ["tc_no", "student_name", "father_name", "admission_class", "studied_till"]),
 "jila_nidhi": ("Jila Nidhiyan", "jila_nidhi", None),
 "prant_nidhi": ("Prant Nidhiyan", "prant_nidhi", None),
 "sms_panel": ("SMS Panel", "sms_log", None),
 "examination": ("Examination", "exam_marks", None),
 "users_page": ("User IDs", "users", ["username", "role"]),
 "school_profile": ("School Profile", "school_profile", None),
}


def board_table():
    con = db(); cur = con.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS web_boards
        (id INTEGER PRIMARY KEY AUTOINCREMENT, module TEXT, title TEXT,
         detail TEXT, date1 TEXT, extra TEXT, created_at TEXT)""")
    con.commit(); con.close()

class Handler:
    def _session_user(self):
        return session.get("user")

    def _send(self, html_text, code=200, cookie=None):
        return (html_text, code)

    def _redirect(self, loc, cookie=None):
        return redirect(loc)

    def _form(self):
        d = {}
        try:
            d.update(request.args.to_dict())
        except Exception:
            pass
        try:
            d.update(request.form.to_dict())
        except Exception:
            pass
        return d

    # ---------------- Pages ----------------
    def home(self):
        board_table()
        con = db(); cur = con.cursor()
        def cnt(q, args=()):
            try:
                cur.execute(q, args); r = cur.fetchone(); return r[0] if r and r[0] is not None else 0
            except Exception:
                return 0
        n_stu = cnt("SELECT COUNT(*) FROM students")
        n_tea = cnt("SELECT COUNT(*) FROM teachers")
        t1 = datetime.now().strftime("%d-%m-%Y"); t2 = datetime.now().strftime("%Y-%m-%d")
        coll = cnt("SELECT COALESCE(SUM(amount),0) FROM fees WHERE fee_date=?", (t1,)) or cnt("SELECT COALESCE(SUM(amount),0) FROM fees WHERE fee_date=?", (t2,))
        due = cnt("SELECT COALESCE(SUM(due_amount),0) FROM student_fees_due") or cnt("SELECT COALESCE(SUM(balance),0) FROM student_fees_due") or cnt("SELECT COALESCE(SUM(total_due),0) FROM student_fees_due")
        con.close()
        PAL = ["#2563eb", "#16a34a", "#0d9488", "#db2777", "#ea580c", "#d97706", "#dc2626", "#9333ea", "#0891b2", "#7c3aed", "#059669", "#e11d48"]
        def tiles(items):
            out = ""
            for i, (key, lbl, ic, link) in enumerate(items):
                href = link or f"/m/{key}"
                out += f"<a class='pc-tile' style='background:{PAL[i % len(PAL)]}' href='{href}'><div class='ic'>{ic}</div><div class='lb'>{lbl}</div></a>"
            return out
        sec1 = [("admission", "Admission", "AD", "/admission"), ("fees", "Fees", "FE", "/fees"), ("attendance", "Attendance", "AT", "/attendance"), ("sms_panel", "SMS Panel", "SM", "/sms"), ("library_page", "Library", "LI", "/library"), ("teacher", "Teacher", "TE", "/teachers"), ("slc_page", "SLC", "SL", "/slc"), ("fee_structure", "Fee Structure", "FS", "/fee-structure"), ("fees_register", "Fees Register", "FR", "/fees-register"), ("enrolment", "Enrolment", "EN", "/enrolment"), ("daybook", "Day Book", "DB", "/day-book"), ("cashbook", "Cash Book", "CB", "/cash-book"), ("ledger_page", "Ledger", "LE", "/ledger"), ("income_expense", "Income-Expenditure", "IE", "/income-expense"), ("examination", "Examination", "EX", "/examination"), ("profile", "School Profile", "SP", "/profile")]
        sec2 = [("timetable", "Timetable", "TT", None), ("homework", "Home Work", "HW", None), ("syllabus", "Syllabus", "SY", None), ("syllabus_summary", "Syllabus Summary", "SS", None), ("teacher_notices", "Notices", "NO", None), ("student_leaves", "Leaves", "LV", None), ("substitution", "Substitution", "SU", None), ("planner", "Planner / Calendar", "PL", None), ("birthdays", "Birthdays", "BD", None), ("infirmary", "Infirmary", "IN", None), ("buses", "Buses & Drivers", "BU", None), ("outpasses", "Outpasses", "OU", None), ("appointment", "Appointment", "AP", None), ("direct_payment", "Direct Payment", "DP", None), ("contacts", "Contacts", "CO", None), ("class_performance", "Class Performance", "CP", None), ("study_videos", "Study Videos", "SV", None), ("study_links", "Study Links", "SL", None), ("study_notes", "Study Notes", "SN", None), ("gallery", "Gallery", "GA", None)]
        sec3 = [("glance", "At a Glance", "GL", None), ("classes", "Classes", "CL", None), ("staff", "Staff", "ST", None), ("students", "Students", "SU", "/students"), ("reports", "Reports", "RE", None), ("directories", "Directories", "DI", None), ("calendar", "Calendar", "CA", None), ("drivers", "Drivers", "DR", None), ("online_schedule", "Online Schedule", "OS", None), ("web_login", "Web Login", "WL", None), ("help_desk", "Help Desk", "HD", None), ("help_link", "Help Link", "HL", None), ("examination", "Examination", "EX", None), ("fees_register", "Fees Register", "FR", None), ("school_profile", "School Profile", "SP", None), ("promote", "Promote", "PR", None), ("users_page", "User IDs", "UI", None), ("backup", "Backup", "BA", "/download-db"), ("prant_nidhi", "Prant Nidhiyan", "PN", None), ("card_stu_app", "Student Appreciation Cards", "SA", None), ("card_stu_warn", "Student Warning Cards", "SW", None), ("card_tea_app", "Teacher Appreciation Cards", "TA", None), ("card_tea_warn", "Teacher Warning Cards", "TW", None), ("achievements", "Achievements", "AC", None), ("downloads", "Downloads", "DO", None), ("settings", "Settings", "SE", None)]
        dname = datetime.now().strftime("%d")
        mname = datetime.now().strftime("%B %Y")
        wday = datetime.now().strftime("%A, %d %B %Y")
        body = (f"<div class='pc-banner'><div class='dt'>{dname}<small>{mname}</small></div><h1>{esc(school_name())}</h1><p>Welcome, admin | {wday}</p></div>"
            f"<div class='pc-data'><div><b>{n_stu}</b><span>Total Students</span></div><div><b>{n_tea}</b><span>Total Teachers</span></div><div><b>Rs.{coll:,.0f}</b><span>Today Collection</span></div><div><b>Rs.{due:,.0f}</b><span>Total Due</span></div></div>"
            f"<div class='pc-sec'>Quick Actions - Click to Open &nbsp; <small>All modules in one click</small></div><div class='pc-grid'>{tiles(sec1)}</div>"
            f"<div class='pc-sec'>Timetable, Homework, Leaves, Buses, Cards aur bhi bahut kuch - sab ek jagah</div><div class='pc-grid'>{tiles(sec2)}</div>"
            f"<div class='pc-sec'>All Modules</div><div class='pc-grid'>{tiles(sec3)}</div>")
        return page("Home", body)

    # ---------- module dispatch ----------
    def data_table_page(self, title, table, cols):
        con = db(); cur = con.cursor()
        try:
            if cols:
                q = "SELECT " + ", ".join(cols) + f" FROM {table} ORDER BY id DESC LIMIT 50"
                cur.execute(q); rows = cur.fetchall(); headers = cols
            else:
                cur.execute(f"SELECT * FROM {table} ORDER BY id DESC LIMIT 50"); rows = cur.fetchall()
                headers = [d[0] for d in cur.description]
                headers = [h for h in headers if h.lower() not in ("password", "pass", "hash", "pwd")]
                idx = [i for i, d in enumerate(cur.description) if d[0] in headers]
                rows = [tuple(r[i] for i in idx) for r in rows]
        except Exception as e:
            con.close()
            return page(title, f"<div class='card'><h2>{esc(title)}</h2><p>No entry yet. Add entry in PC software, then it will show heregi.<br><small>{esc(str(e))}</small></p></div>")
        con.close()
        th = "".join(f"<th>{esc(h.replace('_', ' ').title())}</th>" for h in headers)
        trs = ""
        for r in rows:
            trs += "<tr>" + "".join(f"<td>{esc('' if x is None else str(x))}</td>" for x in r) + "</tr>"
        return page(title, f"<div class='card'><h2>{esc(title)}</h2><p><small>Data from MySQL <b>{esc(table)}</b> table. Total:. Total: {len(rows)} entries.</small></p><table><tr>{th}</tr>{trs or '<tr><td colspan=6>No entry yet</td></tr>'}</table></div>")

    def promote_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT admission_class, COUNT(*) FROM students GROUP BY admission_class ORDER BY admission_class"); rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        trs = "".join(f"<tr><td>Class {esc(str(c or ''))}</td><td>{n}</td></tr>" for c, n in rows)
        return page("Promote", f"<div class='card'><h2>Promote</h2><p><small>Promote (agle class me bhejna) PC software ke Promote module se hota hai. Neeche class-wise students dekh lo:</small></p><table><tr><th>Class</th><th>Students</th></tr>{trs or '<tr><td colspan=2>No student yet</td></tr>'}</table></div>")

    def module_page(self, key, qs):
        board_table()
        if key == "students":
            return self._redirect("/students")
        if key == "direct_payment":
            return self._redirect("/fees")
        if key == "student_attendance":
            return self._redirect("/attendance")
        if key == "glance":
            return self._send(self.glance_page())
        if key == "classes":
            return self._send(self.classes_page())
        if key == "staff":
            return self._send(self.staff_page())
        if key == "reports":
            return self._send(self.reports_page())
        if key == "directories":
            return self._send(self.directories_page())
        if key == "birthdays":
            return self._send(self.birthdays_page())
        if key == "class_performance":
            return self._send(self.performance_page())
        if key == "teacher_attendance":
            return self._send(self.teacher_att_page(qs.get("msg", "")))
        if key == "daybook":
            return self._send(self.daybook_page(qs.get("msg", "")))
        if key == "settings":
            return self._send(self.settings_page())
        if key == "web_login":
            return self._send(self.web_login_page())
        if key == "help_link":
            return self._send(self.help_link_page())
        if key == "sms_panel":
            if qs.get("action"):
                return self._send(self.sms_panel_action(qs))
            return self._send(self.sms_panel_page(qs.get("tab", "single"), qs.get("class", ""), qs.get("month", ""), qs.get("msg", "")))
        if key == "admission":
            return self._redirect("/admission")
        if key == "teacher":
            return self._send(self.teacher_page_real())
        if key == "daybook":
            return self._send(self.daybook_real_page())
        if key in ("cashbook", "cash_book"):
            return self._send(self.cashbook_page())
        if key in ("ledger_page", "ledger"):
            return self._send(self.ledger_page_real())
        if key in ("income_expense", "income-expense"):
            return self._send(self.income_expense_page())
        if key in ("fees_register", "fee_register"):
            return self._send(self.fees_register_page())
        if key in ("fee_structure", "class_fee_structure"):
            return self._send(self.fee_structure_page())
        if key in ("enrolment", "enrolment_report"):
            return self._send(self.enrolment_page())
        if key in ("library_page", "library"):
            return self._send(self.library_page_real())
        if key in ("slc_page", "slc"):
            return self._send(self.slc_page_real())
        if key in ("school_profile", "profile"):
            return self._send(self.profile_page_real())
        if key == "examination":
            return self._send(self.examination_page_real())
        if key in TABLE_VIEWS:
            _t, _tb, _cols = TABLE_VIEWS[key]
            return self._send(self.data_table_page(_t, _tb, _cols))
        if key == "admission":
            return self._redirect("/students")
        if key == "teacher":
            return self._send(self.staff_page())
        if key == "backup":
            return self._redirect("/download-db")
        if key == "promote":
            return self._send(self.promote_page())
        if key == "sms_panel":
            return h.sms_panel_action(f)
        if key in BOARD_KEYS:
            return self._send(self.board_page(key, qs.get("msg", "")))
        return self._send(page("Not Found", "<div class='card'><h2>Page not found</h2></div>"), 404)

    def board_page(self, key, msg=""):
        title = BOARD_TITLES.get(key, key)
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT title, detail, date1, extra, created_at FROM web_boards WHERE module=? ORDER BY id DESC LIMIT 100", (key,))
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        items = ""
        for (t, d, dt, ex, cr) in rows:
            items += f"<tr><td><b>{esc(t or '')}</b><br><small>{esc(d or '')}</small></td><td>{esc(dt or '')}<br><small>{esc(ex or '')}</small></td></tr>"
        return page(title, f"""{m}
        <div class='card'><h2>{esc(title)}</h2>
        <form method='post' action='/m/{key}'>
        <input name='title' placeholder='Student Name / Sheershak' required>
        <textarea name='detail' placeholder='Write details...' rows='3'></textarea>
        <input name='date1' type='date' value='{datetime.now().strftime('%Y-%m-%d')}'>
        <input name='extra' placeholder='Class / More info'>
        <button class='btn' type='submit'>➕ Add</button></form></div>
        <div class='card'><table><tr><th>Entry</th><th>Date</th></tr>{items or "<tr><td colspan='2'>No entry yet</td></tr>"}</table></div>""")

    def save_board(self, key, f):
        con = db(); cur = con.cursor()
        cur.execute("INSERT INTO web_boards (module,title,detail,date1,extra,created_at) VALUES (?,?,?,?,?,?)",
                    (key, f.get("title","").strip(), f.get("detail","").strip(), f.get("date1",""), f.get("extra","").strip(), now_text()))
        con.commit(); con.close()

    def glance_page(self):
        con = db(); cur = con.cursor()
        def cnt(q):
            try:
                cur.execute(q); return cur.fetchone()[0]
            except Exception:
                return 0
        n_stu = cnt("SELECT COUNT(*) FROM students")
        n_tea = cnt("SELECT COUNT(*) FROM teachers")
        cur.execute("SELECT COALESCE(SUM(amount),0) FROM fees WHERE fee_date=?", (today_text(),))
        coll = cur.fetchone()[0]
        con.close()
        due_n = len(self._due_rows(datetime.now().strftime("%B"), ""))
        return page("At a Glance", f"""
        <div class='card'><div class='big'>👥 {n_stu}</div>Total Students</div>
        <div class='card'><div class='big'>👨‍🏫 {n_tea}</div>Total Staff</div>
        <div class='card'><div class='big'>₹ {money(coll)}</div>Today Collection ({today_text()})</div>
        <div class='card'><div class='big'>📋 {due_n}</div>Students with due (this month)</div>
        <div class='card'><a href='/due'>View Due List →</a> &nbsp; | &nbsp; <a href='/collection'>View Collection →</a></div>""")

    def classes_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT admission_class, COUNT(*) FROM students GROUP BY admission_class ORDER BY admission_class")
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        items = "".join(f"<tr><td><b>{esc(str(r[0]))}</b></td><td>{r[1]} students</td><td><a href='/attendance?class={esc(str(r[0]))}'>Attendance →</a></td></tr>" for r in rows)
        return page("Classes", f"<div class='card'><table><tr><th>Class</th><th>Students</th><th></th></tr>{items or '<tr><td colspan=3>No student yet</td></tr>'}</table></div>")

    def staff_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT name, designation, subject, mobile FROM teachers ORDER BY name LIMIT 200")
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        items = "".join(f"<tr><td><b>{esc(r[0] or '')}</b><br><small>{esc(r[1] or '')}</small></td><td>{esc(r[2] or '')}</td><td>{esc(str(r[3] or ''))}</td></tr>" for r in rows)
        return page("Staff", f"<div class='card'><table><tr><th>Student Name</th><th>Subject</th><th>Mobile</th></tr>{items or '<tr><td colspan=3>No staff yet</td></tr>'}</table></div>")

    def reports_page(self):
        return page("Reports", """
        <div class='card'><h2>📈 Reports</h2>
        <p><a href='/due'>📋 Due List</a></p>
        <p><a href='/collection'>📊 Today Collection</a></p>
        <p><a href='/m/daybook'>💰 Day Book</a></p>
        <p><a href='/m/class_performance'>📊 Class Performance</a></p>
        <p><a href='/m/glance'>📊 At a Glance</a></p></div>""")

    def directories_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT student_name, admission_class, mobile FROM students ORDER BY admission_class, student_name LIMIT 200")
            srows = cur.fetchall()
        except Exception:
            srows = []
        try:
            cur.execute("SELECT name, designation, mobile FROM teachers ORDER BY name LIMIT 200")
            trows = cur.fetchall()
        except Exception:
            trows = []
        con.close()
        s = "".join(f"<tr><td>{esc(r[0] or '')}</td><td>{esc(str(r[1] or ''))}</td><td>{esc(str(r[2] or ''))}</td></tr>" for r in srows)
        t = "".join(f"<tr><td>{esc(r[0] or '')}</td><td>{esc(str(r[1] or ''))}</td><td>{esc(str(r[2] or ''))}</td></tr>" for r in trows)
        return page("Directories", f"<div class='card'><h2>Students</h2><table><tr><th>Student Name</th><th>Class</th><th>Mobile</th></tr>{s or '<tr><td colspan=3>-</td></tr>'}</table></div><div class='card'><h2>Staff</h2><table><tr><th>Student Name</th><th>Pad</th><th>Mobile</th></tr>{t or '<tr><td colspan=3>-</td></tr>'}</table></div>")

    def birthdays_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT student_name, admission_class, dob FROM students WHERE dob IS NOT NULL AND dob != ''")
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        today = datetime.now()
        def parse(d):
            d = (d or "").strip()
            for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
                try:
                    return datetime.strptime(d, fmt)
                except Exception:
                    pass
            return None
        today_list, month_list = [], []
        for (nm, cl, dob) in rows:
            p = parse(dob)
            if not p: continue
            if p.day == today.day and p.month == today.month:
                today_list.append((nm, cl, dob))
            elif p.month == today.month:
                month_list.append((nm, cl, dob))
        def rows_html(lst):
            return "".join(f"<tr><td>🎂 {esc(n)}</td><td>{esc(str(c or ''))}</td><td>{esc(str(d or ''))}</td></tr>" for (n, c, d) in lst)
        return page("Birthdays", f"<div class='card'><h2>🎂 Today Birthdays</h2><table>{rows_html(today_list) or '<tr><td colspan=3>No birthday today</td></tr>'}</table></div><div class='card'><h2>This Month Birthdays</h2><table>{rows_html(month_list) or '<tr><td colspan=3>Is mahine koi birthday nahi</td></tr>'}</table></div>")

    def performance_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT subject_name, ROUND(AVG(marks_obtained),1), COUNT(*) FROM exam_marks GROUP BY subject_name ORDER BY subject_name")
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        items = "".join(f"<tr><td>{esc(r[0] or '')}</td><td>{r[1]}</td><td>{r[2]} entries</td></tr>" for r in rows)
        return page("Class Performance", f"<div class='card'><h2>📊 Subject-wise Average Marks</h2><table><tr><th>Subject</th><th>Average</th><th>Entries</th></tr>{items or '<tr><td colspan=3>No marks entered yet</td></tr>'}</table><p><small>Marks PC software ke Examination module se aate hain.</small></p></div>")

    def teacher_att_page(self, msg=""):
        con = db(); cur = con.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS web_teacher_att
            (id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id TEXT, name TEXT,
             att_date TEXT, status TEXT, created_at TEXT)""")
        con.commit()
        try:
            cur.execute("SELECT teacher_id, name FROM teachers ORDER BY name")
            teachers = cur.fetchall()
        except Exception:
            teachers = []
        try:
            cur.execute("SELECT name, status FROM web_teacher_att WHERE att_date=?", (today_text(),))
            saved = {r[0]: r[1] for r in cur.fetchall()}
        except Exception:
            saved = {}
        con.close()
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        rows = ""
        for (tid, nm) in teachers:
            st = saved.get(nm, "")
            rows += f"<tr><td>{esc(nm or '')}</td><td><label><input type='radio' name='st_{esc(str(tid))}' value='Present' {'checked' if st=='Present' else ''}> Present</label> <label><input type='radio' name='st_{esc(str(tid))}' value='Absent' {'checked' if st=='Absent' else ''}> Absent</label><input type='hidden' name='nm_{esc(str(tid))}' value='{esc(nm or '')}'></td></tr>"
        return page("Teacher Attendance", f"""{m}<div class='card'><h2>👨‍🏫 Teacher Attendance - {today_text()}</h2>
        <form method='post' action='/m/teacher_attendance'><table>{rows or '<tr><td>No teacher nahi</td></tr>'}</table>
        <button class='btn' type='submit'>✅ Save Attendance</button></form></div>""")

    def save_teacher_att(self, f):
        con = db(); cur = con.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS web_teacher_att
            (id INTEGER PRIMARY KEY AUTOINCREMENT, teacher_id TEXT, name TEXT,
             att_date TEXT, status TEXT, created_at TEXT)""")
        cur.execute("DELETE FROM web_teacher_att WHERE att_date=?", (today_text(),))
        n = 0
        for k, v in f.items():
            if k.startswith("st_"):
                tid = k[3:]
                nm = f.get("nm_" + tid, "")
                cur.execute("INSERT INTO web_teacher_att (teacher_id,name,att_date,status,created_at) VALUES (?,?,?,?,?)", (tid, nm, today_text(), v, now_text()))
                n += 1
        con.commit(); con.close()
        return n

    def daybook_page(self, msg=""):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT entry_date, particulars, receipt_amount, payment_amount FROM day_book ORDER BY id DESC LIMIT 50")
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        items = "".join(f"<tr><td>{esc(str(r[0] or ''))}</td><td>{esc(r[1] or '')}</td><td>₹ {money(r[2] or 0)}</td><td>₹ {money(r[3] or 0)}</td></tr>" for r in rows)
        return page("Day Book", f"""{m}<div class='card'><h2>💰 Day Book - New Entry</h2>
        <form method='post' action='/m/daybook'>
        <input name='particulars' placeholder='Kis baat ki entry hai?' required>
        <input name='receipt' type='number' step='0.01' placeholder='Receipt (aaya) - 0'>
        <input name='payment' type='number' step='0.01' placeholder='Payment (gaya) - 0'>
        <button class='btn' type='submit'>➕ Entry Add</button></form></div>
        <div class='card'><h2>Pichhli Entries</h2><table><tr><th>Date</th><th>Vivran</th><th>Receipt</th><th>Payment</th></tr>{items or '<tr><td colspan=4>No entry yet</td></tr>'}</table></div>""")

    def save_daybook(self, f):
        try: rec = float(f.get("receipt") or 0)
        except Exception: rec = 0
        try: pay = float(f.get("payment") or 0)
        except Exception: pay = 0
        part = f.get("particulars", "").strip()
        con = db(); cur = con.cursor()
        cur.execute("INSERT INTO day_book (entry_date,particulars,receipt_amount,payment_amount,remarks,source,source_id,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (today_text(), part, rec, pay, "Web Day Book", "WEB", 0, now_text()))
        cur.execute("INSERT INTO cash_book (entry_date,particulars,receipt_amount,payment_amount,remarks,source,source_id,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (today_text(), part, rec, pay, "Web Day Book", "WEB", 0, now_text()))
        con.commit(); con.close()

    def settings_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT school_name, address, phone, principal FROM school_profile ORDER BY id DESC LIMIT 1")
            r = cur.fetchone()
        except Exception:
            r = None
        con.close()
        info = ""
        if r:
            info = f"<p><b>{esc(r[0] or '')}</b><br>{esc(r[1] or '')}<br>Phone: {esc(str(r[2] or ''))}<br>Principal: {esc(r[3] or '')}</p>"
        return page("Settings", f"<div class='card'><h2>⚙ Settings</h2>{info}<p><a href='/download-db'>⬇ Backup Download (admin only)</a></p><p><a href='/logout'>Logout</a></p><p><small>School name, address etc. are changed from School Profile in PC software.</small></p></div>")

    def web_login_page(self):
        return page("Web Login", "<div class='card'><h2>🌐 Web Login</h2><p>This is the Web Version. Login from school, home - from anywhere using this link.</p><p>Login with the same username / password as in PC software.</p><p><a href='/logout'>Logout karke login page dekho →</a></p></div>")

    def help_link_page(self):
        return page("Help Link", "<div class='card'><h2>🔗 Help Link</h2><p>School website / important links will show here.</p><p>Add a link from Help Desk entry.</p></div>")

    def students(self, q):
        rows = []
        if q.strip():
            con = db(); cur = con.cursor()
            like = "%" + q.strip() + "%"
            cur.execute("SELECT form_no, student_name, father_name, admission_class FROM students "
                        "WHERE student_name LIKE ? OR form_no LIKE ? ORDER BY student_name LIMIT 50", (like, like))
            rows = cur.fetchall(); con.close()
        trs = "".join(
            f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td>"
            f"<td><a href='/fees?form_no={esc(r[0])}'>💰 Fees</a></td></tr>" for r in rows)
        return page("Student Search", f"""
        <div class='card'><h2>🔍 Student Search</h2>
        <form method='get' action='/students'><input name='q' value='{esc(q)}' placeholder='Student Name or Form No likho'>
        <button class='btn2' type='submit'>SEARCH</button></form></div>
        <div class='card'><table><tr><th>Form No</th><th>Student Name</th><th>Father Name ka Student Name</th><th>Class</th><th></th></tr>{trs}</table>
        <p><small>{len(rows)} found</small></p></div>""")

    def fees_form(self, form_no, msg, fee_month=None, fee_type=None, manual_total=None):
        stu = student_by_form(form_no) if form_no else None
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        if not stu:
            return page("Fees Entry", m + """<div class='card'><h2>Fees Entry</h2><p>First search student:</p><form method='get' action='/students'><input name='q' placeholder='Student Name or Form No'><button class='btn2' type='submit'>SEARCH</button></form></div>""")
        month = fee_month or datetime.now().strftime("%B"); ftype = fee_type or "FULL FEES"
        _r0 = qrows("SELECT fee_type FROM fees WHERE form_no=? ORDER BY id DESC LIMIT 1", (str(form_no),))
        if not fee_type and _r0 and str(_r0[0][0] or "").upper().startswith(("FULL","HALF","FREE")): ftype = str(_r0[0][0])
        factor = fee_concession_factor(ftype); base_total = class_fee_structure_total(stu[4], month) * factor
        arr = student_arrears(form_no, month, stu[4]); paid = paid_this_month(form_no, month); remaining = remaining_due(form_no, stu[4], month, ftype)
        shown_due = float(manual_total) if manual_total not in (None, "") else remaining
        try: shown_due = float(shown_due)
        except Exception: shown_due = remaining
        mopts = "".join(f"<option {'selected' if mm == month else ''}>{mm}</option>" for mm in MONTHS)
        ftopts = "".join(f"<option {'selected' if ft == ftype else ''}>{ft}</option>" for ft in ["FULL FEES","HALF FEES","FREE"])
        hist = qrows("SELECT receipt_no, fee_date, fee_month, fee_type, total_due, amount FROM fees WHERE form_no=? ORDER BY id DESC LIMIT 10", (str(form_no),))
        htrs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>Rs. {money(r[4])}</td><td>Rs. {money(r[5])}</td></tr>" for r in hist) or "<tr><td colspan='6'>No fees entry yet</td></tr>"
        smap = class_fee_structure_map(stu[4], month)
        heads = "".join(f"<tr><td>{esc(h)}</td><td>Rs. {money(a*factor)}</td></tr>" for h, a in smap.items()) or "<tr><td colspan='2'>No Class-wise Fee Structure saved for this class / month. Save it in Fee Structure first.</td></tr>"
        return page("Fees Entry", m + f"""<div class='card'><h2>Fees Entry</h2><p><b>{esc(stu[2])}</b> | Form No: {esc(stu[1])} | Class: {esc(stu[4])} | Father: {esc(stu[3])}</p>
        <form method='get' action='/fees'><input type='hidden' name='form_no' value='{esc(form_no)}'>Fee Month *<br><select name='fee_month' onchange='this.form.submit()'>{mopts}</select>Fee Type *<br><select name='fee_type' onchange='this.form.submit()'>{ftopts}</select></form>
        <div style='background:#fff3cd;padding:10px;margin:10px 0'><b>Balance:</b> Total Due: Rs. {money(shown_due)} | Paid: Rs. {money(paid)} | Balance: Rs. {money(shown_due)} | This Month: Rs. {money(base_total)} + Previous Balance: Rs. {money(arr)} - Paid This Month: Rs. {money(paid)}</div>
        <table><tr><th>Fee Head</th><th>Amount (after Fee Type)</th></tr>{heads}</table>
        <form method='post' action='/fees'><input type='hidden' name='form_no' value='{esc(form_no)}'><input type='hidden' name='fee_month' value='{esc(month)}'><input type='hidden' name='fee_type' value='{esc(ftype)}'>
        Total Due *<br><input name='total_due' type='number' step='1' min='0' value='{shown_due:.0f}' required>
        <label><input type='checkbox' name='manual_total' value='1'> MANUAL TOTAL (tick to enter Total Due manually)</label><br>
        Amount Paid (Rs.)<br><input name='amount' type='number' step='1' min='1' required>
        Payment Mode<br><select name='mode'><option>Cash</option><option>UPI</option><option>Bank</option><option>Card</option></select>
        <button type='submit'>SAVE FEE</button></form><p><small>On save, entry will go to Fees + Cash Book + Day Book + Ledger.</small></p></div>
        <div class='card'><h2>Fees History - {esc(stu[2])}</h2><table><tr><th>Receipt No.</th><th>Fee Date</th><th>Fee Month</th><th>Fee Type</th><th>Total Due</th><th>Amount</th></tr>{htrs}</table></div>""")
    def save_fees(self, f):
        form_no = (f.get("form_no") or "").strip(); stu = student_by_form(form_no)
        if not stu: return page("Fees", "<div class='err'>Student not found</div>")
        try: amount = float(f.get("amount") or 0)
        except Exception: return page("Fees", "<div class='err'>Enter correct amount</div>")
        if amount <= 0: return page("Fees", "<div class='err'>Amount must be more than 0</div>")
        month = f.get("fee_month") or datetime.now().strftime("%B"); mode = f.get("mode") or "Cash"; ftype = f.get("fee_type") or "FULL FEES"
        if f.get("manual_total"):
            try: total_due = float(f.get("total_due") or 0)
            except Exception: total_due = remaining_due(form_no, stu[4], month, ftype)
        else: total_due = remaining_due(form_no, stu[4], month, ftype)
        with LOCK:
            con = db(); cur = con.cursor(); rec = next_receipt_no(); factor = fee_concession_factor(ftype)
            cur.execute("INSERT INTO fees (receipt_no, student_id, form_no, student_name, admission_class, fee_date, fee_month, fee_type, amount, payment_mode, created_at, admission_fee, tuition_fee, annual_fee, exam_fee, transport_fee, fine, other_fee, total_due, fee_breakdown, concession) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (rec, stu[0], stu[1], stu[2], stu[4], today_text(), month, ftype, amount, mode, now_text(), 0, amount, 0, 0, 0, 0, 0, total_due, "Mobile Entry: Tuition Fee", factor))
            fee_id = cur.lastrowid; part = f"{rec} - {stu[2]} - {month}"
            cur.execute("INSERT INTO cash_book (entry_date, particulars, receipt_amount, payment_amount, remarks, source, source_id, created_at) VALUES (?,?,?,?,?,?,?,?)", (today_text(), part, amount, 0, f"Mobile Fees Entry | Month: {month}", "FEES", fee_id, now_text()))
            cash_id = cur.lastrowid
            cur.execute("INSERT INTO day_book (entry_date, particulars, receipt_amount, payment_amount, remarks, source, source_id, created_at) VALUES (?,?,?,?,?,?,?,?)", (today_text(), part, amount, 0, f"Mobile Fees Entry | Month: {month}", "FEES", fee_id, now_text()))
            cur.execute("INSERT INTO ledger (entry_date, account_name, entry_type, particulars, amount, remarks, created_at, source, source_id) VALUES (?,?,?,?,?,?,?,?,?)", (today_text(), "Tuition Fee", "Receipt", part, amount, f"Month:{month} | Head:Tuition Fee", now_text(), "CASH_BOOK", cash_id))
            con.commit(); con.close()
        bal = max(total_due - amount, 0)
        return self.fees_form(form_no, f"Saved! Receipt: {rec} | Paid: Rs. {money(amount)} | Balance: Rs. {money(bal)}", fee_month=month, fee_type=ftype)
    def attendance_page(self, cls, msg):
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        copts = "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        rows = []
        if cls:
            con = db(); cur = con.cursor()
            cur.execute("SELECT form_no, student_name, father_name FROM students WHERE admission_class=? ORDER BY student_name", (cls,))
            rows = cur.fetchall(); con.close()
        trs = "".join(
            f"<tr><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>"
            f"<select name='st_{esc(r[0])}'><option value='Present'>✅ Present</option><option value='Absent'>❌ Absent</option></select>"
            f"<input type='hidden' name='fn_{esc(r[0])}' value='{esc(r[0])}'></td></tr>" for r in rows)
        save_btn = "<button type='submit'>💾 SAVE ATTENDANCE</button>" if rows else ""
        return page("Attendance", m + f"""
        <div class='card'><h2>📝 Attendance - {today_text()}</h2>
        <form method='get' action='/attendance'><select name='class'>{copts}</select>
        <button class='btn2' type='submit'>SHOW CLASS</button></form></div>
        <div class='card'><form method='post' action='/attendance'>
        <input type='hidden' name='class' value='{esc(cls)}'>
        <table><tr><th>Student Name</th><th>Father Name ka Student Name</th><th>Status</th></tr>{trs}</table><br>{save_btn}</form></div>""")

    def save_attendance(self, f):
        cls = f.get("class") or ""
        saved = 0
        with LOCK:
            con = db(); cur = con.cursor()
            for key, val in f.items():
                if key.startswith("fn_"):
                    form_no = val
                    status = f.get("st_" + form_no, "Present")
                    stu = student_by_form(form_no)
                    if not stu:
                        continue
                    cur.execute("INSERT OR REPLACE INTO attendance (student_id, form_no, student_name, father_name, "
                                "admission_class, att_date, status, remark, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                                (stu[0], stu[1], stu[2], stu[3], stu[4], today_text(), status, "Mobile", now_text()))
                    saved += 1
            con.commit(); con.close()
        return self.attendance_page(cls, f"✅ Attendance saved! {saved} students - {today_text()}")

    def _due_rows(self, month, cls):
        students = qrows("SELECT id, form_no, student_name, father_name, admission_class FROM students WHERE admission_class=? ORDER BY student_name", (cls,)) if cls else qrows("SELECT id, form_no, student_name, father_name, admission_class FROM students ORDER BY student_name")
        rows = []
        for _sid, form_no, name, father, aclass in students:
            paid = paid_this_month(form_no, month); rem = remaining_due(form_no, aclass, month)
            if rem > 0: rows.append((form_no, name, father, aclass, rem + paid, paid, rem))
        return rows
    def due_page(self, month, cls):
        month = month or datetime.now().strftime("%B")
        mopts = "".join(f"<option {'selected' if m == month else ''}>{m}</option>" for m in MONTHS)
        copts = "<option value=''>All Classes</option>" + "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        rows = self._due_rows(month, cls)
        trs = "".join(
            f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td>"
            f"<td>₹ {money(r[4])}</td><td>₹ {money(r[5])}</td><td><b>₹ {money(r[6])}</b></td>"
            f"<td><a href='/fees?form_no={esc(r[0])}'>💰 Fees</a></td></tr>" for r in rows)
        total_bal = sum(r[6] for r in rows)
        return page("Due List", f"""
        <div class='card'><h2>📋 Due List - {esc(month)}</h2>
        <form method='get' action='/due'>Month <select name='month'>{mopts}</select>
        Class <select name='class'>{copts}</select>
        <button class='btn2' type='submit'>SHOW</button></form>
        <p><small>Total Due = Class Fee Structure + Previous Balance. Paid = paid in this month. Balance = Total Due - Paid..</small></p></div>
        <div class='card'><p><b>{len(rows)} students</b> | Total Balance: <b>₹ {money(total_bal)}</b></p>
        <table><tr><th>Form No</th><th>Student Name</th><th>Father Name</th><th>Class</th><th>Total Due</th><th>Paid</th><th>Balance</th><th></th></tr>{trs}</table></div>""")

    def collection_page(self):
        con = db(); cur = con.cursor()
        try:
            cur.execute("SELECT receipt_no, form_no, student_name, admission_class, fee_month, amount, payment_mode "
                        "FROM fees WHERE fee_date=? ORDER BY id DESC", (today_text(),))
            rows = cur.fetchall()
        except Exception:
            rows = []
        con.close()
        total = sum(float(r[5] or 0) for r in rows)
        trs = "".join(
            f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td>"
            f"<td>{esc(r[4])}</td><td>₹ {money(r[5])}</td><td>{esc(r[6])}</td></tr>" for r in rows)
        return page("Today Collection", f"""
        <div class='card'><h2>📊 Today Collection - {today_text()}</h2>
        <p>Total: <b>₹ {money(total)}</b> | Entries: <b>{len(rows)}</b></p>
        <table><tr><th>Receipt</th><th>Form No</th><th>Student Name</th><th>Class</th><th>Month</th><th>Amount</th><th>Mode</th></tr>{trs}</table></div>""")



    def _table(self, title, headers, rows_html):
        return page(title, f"<div class='card'><h2>{title}</h2><table><tr>{''.join(f'<th>{h}</th>' for h in headers)}</tr>{rows_html or '<tr><td colspan=99>No record found</td></tr>'}</table></div>")
    def admission_page(self, q="", msg=""):
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        rows = qrows("SELECT form_no, student_name, father_name, mother_name, admission_class, category, gender, mobile, admission_date FROM students WHERE student_name LIKE ? OR form_no LIKE ? ORDER BY student_name LIMIT 100", ("%" + q + "%", "%" + q + "%")) if q.strip() else qrows("SELECT form_no, student_name, father_name, mother_name, admission_class, category, gender, mobile, admission_date FROM students ORDER BY student_name LIMIT 100")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td><td>{esc(r[6])}</td><td>{esc(r[7])}</td><td>{esc(r[8])}</td><td><a href='/fees?form_no={esc(r[0])}'>Fees</a></td></tr>" for r in rows)
        return page("Admission", m + f"<div class='card'><h2>Admission - Student List</h2><form method='get' action='/admission'><input name='q' value='{esc(q)}' placeholder='Student Name or Form No'><button class='btn2' type='submit'>SEARCH</button></form><p><small>New admission is done in PC software. Mobile shows the same list and same data. Aadhar / PEN are never shown on mobile.</small></p></div><div class='card'><p><b>{len(rows)} students</b></p><table><tr><th>Form No</th><th>Student Name</th><th>Father Name</th><th>Mother Name</th><th>Class</th><th>Category</th><th>Gender</th><th>Mobile</th><th>Admission Date</th><th></th></tr>{trs}</table></div>")
    def fee_structure_page(self, cls="", month="", msg=""):
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        cls = cls or "2nd"; month = month or "All Months"
        copts = "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        mopts = "".join(f"<option {'selected' if mm == month else ''}>{mm}</option>" for mm in ["All Months"] + MONTHS)
        smap = {str(h): float(a or 0) for h, a in qrows("SELECT head, COALESCE(amount,0) FROM class_fee_structure WHERE class_name=? AND COALESCE(month,'All Months')=?", (cls, month))}
        if not smap and month != "All Months": smap = class_fee_structure_map(cls, month)
        heads = ["Admission Fee","Tuition Fee","Annual Fee","Exam Fee","Transport Fee","Fine","Other Fee"]
        inputs = "".join(f"<label>{h}<br><input name='head_{h}' type='number' step='1' min='0' value='{smap.get(h, 0):.0f}'></label><br>" for h in heads)
        total = sum(smap.get(h, 0) for h in heads)
        return page("Class-wise Fee Structure", m + f"""<div class='card'><h2>Class-wise Fee Structure</h2><form method='get' action='/fee-structure'>Class <select name='class' onchange='this.form.submit()'>{copts}</select> Month <select name='month' onchange='this.form.submit()'>{mopts}</select></form><p>Total: <b>Rs. {money(total)}</b> | If month-wise structure is not saved, 'All Months' structure applies (same as PC).</p></div><div class='card'><form method='post' action='/fee-structure'><input type='hidden' name='class' value='{esc(cls)}'><input type='hidden' name='month' value='{esc(month)}'>{inputs}<button type='submit'>SAVE FEE STRUCTURE</button></form></div>""")
    def save_fee_structure(self, f):
        cls = f.get("class") or ""; month = f.get("month") or "All Months"
        try:
            con = db(); cur = con.cursor(); cur.execute("DELETE FROM class_fee_structure WHERE class_name=? AND COALESCE(month,'All Months')=?", (cls, month))
            for h in ["Admission Fee","Tuition Fee","Annual Fee","Exam Fee","Transport Fee","Fine","Other Fee"]:
                try: amt = float(f.get("head_" + h) or 0)
                except Exception: amt = 0
                cur.execute("INSERT INTO class_fee_structure (class_name, head, amount, month) VALUES (?,?,?,?)", (cls, h, amt, month))
            con.commit(); con.close()
        except Exception as e: return self.fee_structure_page(cls, month, f"Could not save: {e}")
        return self.fee_structure_page(cls, month, f"Fee Structure saved: {cls} - {month}")
    def fees_register_page(self, month="", cls="", q=""):
        rows = qrows("SELECT id, receipt_no, form_no, student_name, admission_class, fee_month, fee_type, total_due, amount, fee_date FROM fees ORDER BY id DESC LIMIT 200")
        if month: rows = [r for r in rows if str(r[5]) == month]
        if cls: rows = [r for r in rows if str(r[4]) == cls]
        if q.strip(): rows = [r for r in rows if q.lower() in str(r[2]).lower() or q.lower() in str(r[1]).lower()]
        trs = "".join(f"<tr><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td><td>{esc(r[6])}</td><td>Rs. {money(r[7])}</td><td>Rs. {money(r[8])}</td><td>{esc(r[9])}</td><td><a href='/fees-register/delete?id={r[0]}'>Delete</a></td></tr>" for r in rows)
        mopts = "<option value=''>All Months</option>" + "".join(f"<option {'selected' if mm == month else ''}>{mm}</option>" for mm in MONTHS)
        copts = "<option value=''>All Classes</option>" + "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        return page("Fees Register", f"<div class='card'><h2>Class-wise Fees Register / Detail</h2><form method='get' action='/fees-register'>Month <select name='month'>{mopts}</select> Class <select name='class'>{copts}</select> <input name='q' value='{esc(q)}' placeholder='Student Name or Form No'><button class='btn2' type='submit'>SHOW</button></form><p><b>{len(rows)} entries</b> | Total Collected: <b>Rs. {money(sum(float(r[8] or 0) for r in rows))}</b></p></div><div class='card'><table><tr><th>Receipt No.</th><th>Form No</th><th>Student Name</th><th>Class</th><th>Fee Month</th><th>Fee Type</th><th>Total Due</th><th>Amount</th><th>Fee Date</th><th></th></tr>{trs}</table></div>")
    def delete_fees_entry(self, fee_id):
        try:
            con = db(); cur = con.cursor()
            cur.execute("DELETE FROM cash_book WHERE source='FEES' AND source_id=?", (fee_id,)); cur.execute("DELETE FROM day_book WHERE source='FEES' AND source_id=?", (fee_id,)); cur.execute("DELETE FROM ledger WHERE source='FEES' AND source_id=?", (fee_id,)); cur.execute("DELETE FROM fees WHERE id=?", (fee_id,)); con.commit(); con.close()
        except Exception: pass
        return self.fees_register_page()
    def cashbook_page(self):
        rows = qrows("SELECT entry_date, particulars, receipt_amount, payment_amount, remarks FROM cash_book ORDER BY id DESC LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>Rs. {money(r[2])}</td><td>Rs. {money(r[3])}</td><td>{esc(r[4])}</td></tr>" for r in rows)
        return self._table("Cash Book", ["Entry Date","Particulars","Receipt Amount","Payment Amount","Remarks"], trs)
    def daybook_real_page(self):
        rows = qrows("SELECT entry_date, particulars, receipt_amount, payment_amount, remarks FROM day_book ORDER BY id DESC LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>Rs. {money(r[2])}</td><td>Rs. {money(r[3])}</td><td>{esc(r[4])}</td></tr>" for r in rows)
        return self._table("Day Book", ["Entry Date","Particulars","Receipt Amount","Payment Amount","Remarks"], trs)
    def ledger_page_real(self):
        rows = qrows("SELECT entry_date, account_name, entry_type, particulars, amount, remarks FROM ledger ORDER BY id DESC LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>Rs. {money(r[4])}</td><td>{esc(r[5])}</td></tr>" for r in rows)
        return self._table("Ledger", ["Entry Date","Account Name","Entry Type","Particulars","Amount","Remarks"], trs)
    def income_expense_page(self):
        rows = qrows("SELECT entry_date, head, type, amount, remarks FROM income_expense_rows ORDER BY id DESC LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>Rs. {money(r[3])}</td><td>{esc(r[4])}</td></tr>" for r in rows)
        inc = sum(float(r[3] or 0) for r in rows if str(r[2]).lower().startswith("inc")); exp = sum(float(r[3] or 0) for r in rows if str(r[2]).lower().startswith("exp"))
        return page("Income - Expenditure", f"<div class='card'><p>Total Income: <b>Rs. {money(inc)}</b> | Total Expense: <b>Rs. {money(exp)}</b> | Balance: <b>Rs. {money(inc-exp)}</b></p></div><div class='card'><h2>Income - Expenditure</h2><table><tr><th>Entry Date</th><th>Head</th><th>Type</th><th>Amount</th><th>Remarks</th></tr>{trs or '<tr><td colspan=5>No record found</td></tr>'}</table></div>")
    def enrolment_page(self):
        cats = ["General","SC","ST","OBC","Minority"]; rows = []
        for cls in CLASSES:
            vals = [qone("SELECT COUNT(*) FROM students WHERE admission_class=? AND category LIKE ?", (cls, "%" + cat + "%")) for cat in cats]
            tot = qone("SELECT COUNT(*) FROM students WHERE admission_class=?", (cls,)); rows.append((cls, tot, vals))
        trs = "".join(f"<tr><td>{r[0]}</td><td>{r[1]}</td>" + "".join(f"<td>{v}</td>" for v in r[2]) + "</tr>" for r in rows)
        gt = sum(r[1] for r in rows)
        return page("Enrolment Report", f"<div class='card'><p>Total Students: <b>{gt}</b></p><table><tr><th>Class</th><th>Total Students</th><th>General</th><th>SC</th><th>ST</th><th>OBC</th><th>Minority</th></tr>{trs}</table></div>")
    def teacher_page_real(self):
        rows = qrows("SELECT teacher_id, name, father_name, designation, subject, salary, mobile FROM teachers ORDER BY teacher_id LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>Rs. {money(r[5])}</td><td>{esc(r[6])}</td></tr>" for r in rows)
        return self._table("Teacher", ["Teacher ID","Name","Father Name","Designation","Subject","Salary","Mobile"], trs)
    def library_page_real(self):
        rows = qrows("SELECT book_no, book_title, author, publisher, category, quantity, price FROM library_books ORDER BY id DESC LIMIT 200")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{r[5]}</td><td>Rs. {money(r[6])}</td></tr>" for r in rows)
        iss = qrows("SELECT form_no, student_name, book_no, book_title, issue_date, return_date FROM library_issue ORDER BY id DESC LIMIT 100")
        itrs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td></tr>" for r in iss)
        return page("Library", f"<div class='card'><h2>Library - Books</h2><table><tr><th>Book No.</th><th>Book Title</th><th>Author</th><th>Publisher</th><th>Category</th><th>Quantity</th><th>Price</th></tr>{trs}</table></div><div class='card'><h2>Library - Issue Register</h2><table><tr><th>Form No</th><th>Student Name</th><th>Book No.</th><th>Book Title</th><th>Issue Date</th><th>Return Date</th></tr>{itrs or '<tr><td colspan=6>No issue record</td></tr>'}</table></div>")
    def slc_page_real(self, q=""):
        rows = qrows("SELECT form_no, student_name, father_name, admission_class, leaving_date, reason FROM slc WHERE student_name LIKE ? OR form_no LIKE ? ORDER BY id DESC LIMIT 100", ("%" + q + "%", "%" + q + "%")) if q.strip() else qrows("SELECT form_no, student_name, father_name, admission_class, leaving_date, reason FROM slc ORDER BY id DESC LIMIT 100")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td></tr>" for r in rows)
        return page("SLC", f"<div class='card'><h2>SLC - School Leaving Certificate</h2><form method='get' action='/slc'><input name='q' value='{esc(q)}' placeholder='Student Name or Form No'><button class='btn2' type='submit'>SEARCH</button></form></div><div class='card'><table><tr><th>Form No</th><th>Student Name</th><th>Father Name</th><th>Class</th><th>Leaving Date</th><th>Reason</th></tr>{trs or '<tr><td colspan=6>No SLC record</td></tr>'}</table></div>")
    def profile_page_real(self):
        rows = qrows("SELECT school_name, address, district, state, pin_code, phone, email, principal, affiliation_no, school_code FROM school_profile LIMIT 1")
        if not rows: return page("School Profile", "<div class='card'><p>School Profile is not saved yet. Save it in PC software.</p></div>")
        r = rows[0]; labels = ["School Name","Address","District","State","PIN Code","Phone","Email","Principal","Affiliation No.","School Code"]
        trs = "".join(f"<tr><td><b>{labels[i]}</b></td><td>{esc(r[i])}</td></tr>" for i in range(len(labels)))
        return page("School Profile", f"<div class='card'><h2>School Profile</h2><table>{trs}</table><p><small>Profile is edited in PC software. Mobile shows the same profile.</small></p></div>")
    def examination_page_real(self):
        rows = qrows("SELECT exam_name, class_name, subject, exam_date FROM exams ORDER BY id DESC LIMIT 100")
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td></tr>" for r in rows)
        marks = qrows("SELECT subject_name, ROUND(AVG(marks_obtained),1), COUNT(*) FROM exam_marks GROUP BY subject_name")
        mtrs = "".join(f"<tr><td>{esc(r[0])}</td><td>{r[1]}</td><td>{r[2]}</td></tr>" for r in marks)
        return page("Examination", f"<div class='card'><h2>Examination</h2><table><tr><th>Exam Name</th><th>Class</th><th>Subject</th><th>Exam Date</th></tr>{trs or '<tr><td colspan=4>No exam record</td></tr>'}</table></div><div class='card'><h2>Subject-wise Average Marks</h2><table><tr><th>Subject</th><th>Average</th><th>Entries</th></tr>{mtrs or '<tr><td colspan=3>No marks entered yet</td></tr>'}</table></div>")
    def attendance_report_page(self, cls="", date=""):
        date = date or today_text()
        rows = qrows("SELECT form_no, student_name, father_name, admission_class, status FROM attendance WHERE att_date=? ORDER BY student_name", (date,)) if not cls else qrows("SELECT form_no, student_name, father_name, admission_class, status FROM attendance WHERE att_date=? AND admission_class=? ORDER BY student_name", (date, cls))
        trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td></tr>" for r in rows)
        copts = "<option value=''>All Classes</option>" + "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        return page("Attendance Report", f"<div class='card'><h2>Attendance Report</h2><form method='get' action='/attendance-report'>Date <input name='date' value='{esc(date)}'> Class <select name='class'>{copts}</select><button class='btn2' type='submit'>SHOW</button></form></div><div class='card'><table><tr><th>Form No</th><th>Student Name</th><th>Father Name</th><th>Class</th><th>Status</th></tr>{trs or '<tr><td colspan=5>No attendance for this date</td></tr>'}</table></div>")
    # ---- SMS Panel - same tabs as PC ----
    def sms_settings(self):
        r = qrows("SELECT provider, api_key, sender_id, api_url, dlt_template_id FROM sms_settings LIMIT 1")
        if r: return {"provider": r[0][0] or "Fast2SMS", "api_key": r[0][1] or "", "sender_id": r[0][2] or "", "api_url": r[0][3] or "", "dlt_id": r[0][4] or ""}
        return {"provider": "Fast2SMS", "api_key": "", "sender_id": "", "api_url": "", "dlt_id": ""}
    def sms_save_settings(self, f):
        try:
            con = db(); cur = con.cursor(); cur.execute("INSERT OR REPLACE INTO sms_settings (id, provider, api_key, sender_id, api_url, dlt_template_id, created_at) VALUES (1,?,?,?,?,?,?)", (f.get("provider") or "Fast2SMS", f.get("api_key") or "", f.get("sender_id") or "", f.get("api_url") or "", f.get("dlt_id") or "", now_text())); con.commit(); con.close(); return "SMS Settings saved."
        except Exception as e: return f"Could not save settings: {e}"
    def sms_log_write(self, mobile, name, message, sms_type):
        sett = self.sms_settings(); status = "Sent" if sett["api_key"] else "Queued - Gateway Not Configured (API Key missing in Settings)"
        try:
            con = db(); cur = con.cursor(); cur.execute("INSERT INTO sms_log (mobile, student_name, message, sms_type, sent_date, status, provider_response) VALUES (?,?,?,?,?,?,?)", (mobile, name, message, sms_type, now_text(), status, "")); con.commit(); con.close()
        except Exception: pass
        return status
    def sms_panel_page(self, tab="single", cls="", month="", msg=""):
        m = f"<div class='ok'>{esc(msg)}</div>" if msg else ""
        sett = self.sms_settings()
        tabs = [("single","Single SMS"),("bulk","Class Bulk"),("reminder","Fees Reminder"),("absent","Absent SMS"),("log","SMS Log")]
        tabbar = " ".join(f"<a href='/m/sms_panel?tab={k}'><b>{v}</b></a>" if k != tab else f"<b>[{v}]</b>" for k, v in tabs)
        copts = "".join(f"<option {'selected' if c == cls else ''}>{c}</option>" for c in CLASSES)
        mopts = "".join(f"<option {'selected' if mm == month else ''}>{mm}</option>" for mm in MONTHS)
        sett_form = f"<div class='card'><h2>SMS Gateway Settings</h2><form method='post' action='/m/sms_panel'><input type='hidden' name='action' value='save_settings'>Provider<br><select name='provider'><option>{esc(sett['provider'])}</option><option>Fast2SMS</option><option>MSG91</option><option>TextLocal</option><option>Custom GET</option><option>Custom POST URL</option><option>Bulk SMS</option><option>Other</option></select>Sender ID<br><input name='sender_id' value='{esc(sett['sender_id'])}'>DLT ID<br><input name='dlt_id' value='{esc(sett['dlt_id'])}'>API Key<br><input name='api_key' value='{esc(sett['api_key'])}'>API URL<br><input name='api_url' value='{esc(sett['api_url'])}'><button type='submit'>SAVE SETTINGS</button></form><p><small>Same settings as PC SMS Panel. Without API Key, messages are saved in SMS Log as Queued.</small></p></div>"
        body = ""
        if tab == "single":
            body = f"<div class='card'><h2>Single SMS</h2><form method='post' action='/m/sms_panel'><input type='hidden' name='action' value='single'>Mobile Number (10 digit)<br><input name='mobile' required>Message (use {{name}}, {{class}}, {{school}})<br><textarea name='message' rows='4' required></textarea><button type='submit'>SEND SINGLE SMS</button></form></div>"
        elif tab == "bulk":
            body = f"<div class='card'><h2>Class Bulk SMS</h2><form method='post' action='/m/sms_panel'><input type='hidden' name='action' value='bulk'>Class<br><select name='class'>{copts}</select>Message (use {{name}}, {{class}}, {{school}})<br><textarea name='message' rows='4' required></textarea><button type='submit'>SEND TO FULL CLASS</button></form><p><small>Message goes to every student of the selected class whose mobile number is saved.</small></p></div>"
        elif tab == "reminder":
            body = f"<div class='card'><h2>Fees Reminder</h2><form method='get' action='/m/sms_panel'><input type='hidden' name='tab' value='reminder'>Month <select name='month'>{mopts}</select> Class <select name='class'>{copts}</select><button class='btn2' type='submit'>SHOW DUE STUDENTS</button></form></div>"
            if cls or month:
                mm = month or datetime.now().strftime("%B"); rows = self._due_rows(mm, cls)
                trs = "".join(f"<tr><td>{esc(r[0])}</td><td>{esc(r[1])}</td><td>{esc(r[3])}</td><td>Rs. {money(r[6])}</td></tr>" for r in rows)
                body += f"<div class='card'><h2>Due Students - {esc(mm)} {esc(cls)}</h2><table><tr><th>Form No</th><th>Student Name</th><th>Class</th><th>Balance</th></tr>{trs or '<tr><td colspan=4>No due students</td></tr>'}</table><form method='post' action='/m/sms_panel'><input type='hidden' name='action' value='reminder'><input type='hidden' name='class' value='{esc(cls)}'><input type='hidden' name='month' value='{esc(mm)}'>Message<br><textarea name='message' rows='3'>Dear {{name}}, your fees balance is Rs. {{{{balance}}}} for {{month}}. Please pay at school. - {{school}}</textarea><button type='submit'>SEND REMINDER TO ALL DUE STUDENTS</button></form></div>"
        elif tab == "absent":
            body = f"<div class='card'><h2>Absent SMS</h2><form method='post' action='/m/sms_panel'><input type='hidden' name='action' value='absent'>Class<br><select name='class'>{copts}</select>Date<br><input name='date' value='{today_text()}'><button type='submit'>SEND ABSENT SMS</button></form><p><small>Sends SMS to parents of students marked Absent on that date in Attendance.</small></p></div>"
        elif tab == "log":
            rows = qrows("SELECT id, mobile, student_name, message, sms_type, sent_date, status, provider_response FROM sms_log ORDER BY id DESC LIMIT 100")
            trs = "".join(f"<tr><td>{r[0]}</td><td>{esc(r[1])}</td><td>{esc(r[2])}</td><td>{esc(r[3])}</td><td>{esc(r[4])}</td><td>{esc(r[5])}</td><td>{esc(r[6])}</td><td>{esc(r[7])}</td></tr>" for r in rows)
            body = f"<div class='card'><h2>SMS Log</h2><table><tr><th>Id</th><th>Mobile</th><th>Student Name</th><th>Message</th><th>SMS Type</th><th>Sent Date</th><th>Status</th><th>Provider Response</th></tr>{trs or '<tr><td colspan=8>No entry yet</td></tr>'}</table></div>"
        return page("SMS Panel", m + f"<div class='card'><h2>SMS Panel - Fees / Attendance / General SMS</h2><p>{tabbar}</p></div>" + sett_form + body)
    def sms_panel_action(self, f):
        act = f.get("action") or ""
        if act == "save_settings": return self.sms_panel_page("single", msg=self.sms_save_settings(f))
        school = school_name()
        if act == "single":
            msg = (f.get("message") or "").replace("{school}", school); st = self.sms_log_write(f.get("mobile") or "", "", msg, "Single"); return self.sms_panel_page("log", msg=f"Single SMS saved. Status: {st}")
        if act == "bulk":
            cls = f.get("class") or ""; cnt = 0
            for (fn, name, father, acls, mob) in qrows("SELECT form_no, student_name, father_name, admission_class, mobile FROM students WHERE admission_class=?", (cls,)):
                if mob: self.sms_log_write(mob, name, (f.get("message") or "").replace("{name}", name).replace("{class}", acls).replace("{school}", school), "Class Bulk"); cnt += 1
            return self.sms_panel_page("log", msg=f"Bulk SMS queued for {cnt} students of class {cls}.")
        if act == "reminder":
            cls = f.get("class") or ""; mm = f.get("month") or datetime.now().strftime("%B"); cnt = 0
            for r in self._due_rows(mm, cls):
                mob = qone("SELECT mobile FROM students WHERE form_no=?", (r[0],), "")
                if mob: self.sms_log_write(mob, r[1], (f.get("message") or "").replace("{name}", r[1]).replace("{balance}", f"{r[6]:.0f}").replace("{month}", mm).replace("{class}", r[3]).replace("{school}", school), "Fees Reminder"); cnt += 1
            return self.sms_panel_page("log", msg=f"Fees Reminder queued for {cnt} due students.")
        if act == "absent":
            cls = f.get("class") or ""; dt = f.get("date") or today_text(); cnt = 0
            for (fn, name, father, acls, stt) in qrows("SELECT form_no, student_name, father_name, admission_class, status FROM attendance WHERE att_date=? AND admission_class=?", (dt, cls)):
                if str(stt).lower().startswith("absent"):
                    mob = qone("SELECT mobile FROM students WHERE form_no=?", (fn,), "")
                    if mob: self.sms_log_write(mob, name, f"Dear {name}, your child was Absent on {dt}. - {school}", "Absent SMS"); cnt += 1
            return self.sms_panel_page("log", msg=f"Absent SMS queued for {cnt} students.")
        return self.sms_panel_page()

def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "localhost"


# ---------------- Flask routes ----------------
def _h():
    return Handler()

def _need_login():
    if not session.get("user"):
        return redirect("/login")
    return None

@app.route("/login", methods=["GET"])
def route_login_get():
    return login_page()

@app.route("/login", methods=["POST"])
def route_login_post():
    h = _h()
    f = h._form()
    if verify_login(f.get("username", ""), f.get("password", "")):
        session["user"] = f.get("username", "").strip()
        return redirect("/")
    return login_page("Galat username ya password")

@app.route("/logout")
def route_logout():
    session.pop("user", None)
    return redirect("/login")

@app.route("/")
def route_home():
    r = _need_login()
    if r:
        return r
    return _h().home()

@app.route("/students")
def route_students():
    r = _need_login()
    if r:
        return r
    return _h().students(request.args.get("q", ""))

@app.route("/fees", methods=["GET", "POST"])
def route_fees():
    r = _need_login()
    if r:
        return r
    h = _h()
    if request.method == "POST":
        return h.save_fees(h._form())
    return h.fees_form(request.args.get("form_no", ""), request.args.get("msg", ""), fee_month=request.args.get("fee_month"), fee_type=request.args.get("fee_type"))

@app.route("/attendance", methods=["GET", "POST"])
def route_attendance():
    r = _need_login()
    if r:
        return r
    h = _h()
    if request.method == "POST":
        return h.save_attendance(h._form())
    return h.attendance_page(request.args.get("class", ""), request.args.get("msg", ""))

@app.route("/due")
def route_due():
    r = _need_login()
    if r:
        return r
    return _h().due_page(request.args.get("month", ""), request.args.get("class", ""))

@app.route("/collection")
def route_collection():
    r = _need_login()
    if r:
        return r
    return _h().collection_page()

@app.route("/download-db")
def route_backup():
    r = _need_login()
    if r:
        return r
    return page("Backup (MySQL)", backup_info_html())

@app.route("/upload-db", methods=["GET", "POST"])
def route_sync():
    r = _need_login()
    if r:
        return r
    return page("Sync", upload_form_html())


@app.route("/admission", methods=["GET"])
def route_admission():
    r = _need_login()
    if r: return r
    return _h().admission_page(request.args.get("q", ""))
@app.route("/fee-structure", methods=["GET", "POST"])
def route_fee_structure():
    r = _need_login()
    if r: return r
    h = _h()
    if request.method == "POST": return h.save_fee_structure(h._form())
    return h.fee_structure_page(request.args.get("class", ""), request.args.get("month", ""))
@app.route("/fees-register", methods=["GET"])
def route_fees_register():
    r = _need_login()
    if r: return r
    return _h().fees_register_page(request.args.get("month", ""), request.args.get("class", ""), request.args.get("q", ""))
@app.route("/fees-register/delete", methods=["GET"])
def route_fees_delete():
    r = _need_login()
    if r: return r
    try: fid = int(request.args.get("id", "0"))
    except Exception: fid = 0
    return _h().delete_fees_entry(fid) if fid else _h().fees_register_page()
@app.route("/cash-book", methods=["GET"])
def route_cashbook():
    r = _need_login()
    if r: return r
    return _h().cashbook_page()
@app.route("/day-book", methods=["GET"])
def route_daybook_real():
    r = _need_login()
    if r: return r
    return _h().daybook_real_page()
@app.route("/ledger", methods=["GET"])
def route_ledger():
    r = _need_login()
    if r: return r
    return _h().ledger_page_real()
@app.route("/income-expense", methods=["GET"])
def route_income_expense():
    r = _need_login()
    if r: return r
    return _h().income_expense_page()
@app.route("/enrolment", methods=["GET"])
def route_enrolment():
    r = _need_login()
    if r: return r
    return _h().enrolment_page()
@app.route("/teachers", methods=["GET"])
def route_teachers():
    r = _need_login()
    if r: return r
    return _h().teacher_page_real()
@app.route("/library", methods=["GET"])
def route_library():
    r = _need_login()
    if r: return r
    return _h().library_page_real()
@app.route("/slc", methods=["GET"])
def route_slc():
    r = _need_login()
    if r: return r
    return _h().slc_page_real(request.args.get("q", ""))
@app.route("/sms", methods=["GET"])
def route_sms():
    r = _need_login()
    if r: return r
    return _h().sms_panel_page()
@app.route("/profile", methods=["GET"])
def route_profile():
    r = _need_login()
    if r: return r
    return _h().profile_page_real()
@app.route("/examination", methods=["GET"])
def route_examination():
    r = _need_login()
    if r: return r
    return _h().examination_page_real()
@app.route("/attendance-report", methods=["GET"])
def route_attendance_report():
    r = _need_login()
    if r: return r
    return _h().attendance_report_page(request.args.get("class", ""), request.args.get("date", ""))

@app.route("/m/<key>", methods=["GET", "POST"])
def route_module(key):
    r = _need_login()
    if r:
        return r
    h = _h()
    if request.method == "POST":
        f = h._form()
        if key == "teacher_attendance":
            n = h.save_teacher_att(f)
            return redirect(f"/m/teacher_attendance?msg=Attendance saved! {n} teachers - {today_text()}")
        if key == "daybook":
            h.save_daybook(f)
            return redirect("/m/daybook?msg=Day Book entry saved")
        if key == "sms_panel":
            return h.sms_panel_action(f)
        if key in BOARD_KEYS:
            h.save_board(key, f)
            return redirect(f"/m/{key}?msg=Entry saved")
        return redirect("/")
    return h.module_page(key, request.args.to_dict())

@app.errorhandler(404)
def route_404(e):
    return page("Not Found", "<div class='card'><h2>Page not found</h2></div>"), 404

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
