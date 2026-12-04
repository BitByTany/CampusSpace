import os, csv, io, re
from functools import wraps
from flask import Flask, jsonify, request, session, send_from_directory
from db import q
from status import statuses, now
app = Flask(__name__, static_folder="static", static_url_path="")

# Security credentials and environment validation
INSECURE_DEFAULTS = {"dev-secret", "change-this-too", "change-me", "admin", "secret", "password"}
raw_secret = (os.getenv("SECRET_KEY") or "").strip()
raw_admin_pw = (os.getenv("ADMIN_PASSWORD") or "").strip()

is_production = any(
    os.getenv(flag, "").strip().lower() in ("production", "prod", "1", "true")
    for flag in ("FLASK_ENV", "APP_ENV", "ENV", "PRODUCTION")
)

if is_production:
    if not raw_secret or raw_secret in INSECURE_DEFAULTS:
        raise RuntimeError(
            "CRITICAL SECURITY CONFIGURATION ERROR: Application cannot start in production because "
            "SECRET_KEY is missing or still set to a development default. "
            "Please configure a strong, unique SECRET_KEY in your production environment."
        )
    if not raw_admin_pw or raw_admin_pw in INSECURE_DEFAULTS:
        raise RuntimeError(
            "CRITICAL SECURITY CONFIGURATION ERROR: Application cannot start in production because "
            "ADMIN_PASSWORD is missing or still set to an insecure default ('admin' / 'change-me'). "
            "Please configure a strong, unique ADMIN_PASSWORD in your production environment."
        )

app.secret_key = raw_secret or "dev-secret"
ADMIN_PASSWORD = raw_admin_pw or "admin"

@app.get("/")
def home(): return send_from_directory("static", "index.html")
@app.get("/admin")
def admin_page(): return send_from_directory("static", "admin.html")

# ---------- student API ----------
@app.get("/api/student/me")
def student_me():
    s = session.get("student")
    return jsonify(logged_in=bool(s), student=s)

@app.post("/api/student/login")
def student_login():
    d = request.json or {}
    name = str(d.get("name", "")).strip()
    identifier = str(d.get("identifier", "")).strip()
    if not name:
        return jsonify(error="Student name is required."), 400
    if not identifier:
        return jsonify(error="Roll number or email address is required."), 400
    if len(name) > 120 or len(identifier) > 255:
        return jsonify(error="Please use a name under 120 characters and a campus ID under 255 characters."), 400
    if "@" in identifier and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", identifier):
        return jsonify(error="Please enter a valid email address."), 400
    student_data = {"name": name, "identifier": identifier}
    session["student"] = student_data
    return jsonify(ok=True, student=student_data)

@app.post("/api/student/logout")
def student_logout():
    session.pop("student", None)
    return jsonify(ok=True)

def _student_key():
    student = session.get("student") or {}
    identifier = str(student.get("identifier") or "").strip()
    return identifier.casefold() if identifier else None

@app.get("/api/student/check-in")
def student_checkin_state():
    key = _student_key()
    if not key:
        return jsonify(logged_in=False, active=None)
    active = q("""SELECT a.classroom_id room_id,c.room_no,a.checked_in_at
                  FROM active_checkins a JOIN classrooms c ON c.id=a.classroom_id WHERE a.student_key=%s""", (key,), one=True)
    return jsonify(logged_in=True, active=active)

@app.post("/api/rooms/<int:rid>/check-in")
def room_checkin(rid):
    key = _student_key()
    student = session.get("student") or {}
    if not key:
        return jsonify(error="Sign in as a student to check in."), 401
    room = statuses(room_id=rid)
    if not room:
        return jsonify(error="Room not found."), 404
    if room[0]["status"] == "Class Ongoing":
        return jsonify(error="Check-in is closed while a scheduled class is in session."), 409
    if room[0]["count"] is not None and room[0]["count"] >= room[0]["capacity"]:
        return jsonify(error="This room is at capacity and cannot accept another check-in."), 409
    active = q("""SELECT a.classroom_id,c.room_no FROM active_checkins a JOIN classrooms c ON c.id=a.classroom_id
                  WHERE a.student_key=%s""", (key,), one=True)
    if active:
        return jsonify(error=f"You are checked into CR {active['room_no']}. Check out there before checking into another room."), 409
    try:
        q("INSERT INTO active_checkins(student_key,student_identifier,student_name,classroom_id,checked_in_at) VALUES(%s,%s,%s,%s,%s)",
          (key, str(student.get("identifier", ""))[:255], str(student.get("name", "Student"))[:120], rid, now()), write=True)
    except Exception:
        # The primary key protects the one-room rule if two requests arrive together.
        active = q("""SELECT c.room_no FROM active_checkins a JOIN classrooms c ON c.id=a.classroom_id
                      WHERE a.student_key=%s""", (key,), one=True)
        if active:
            return jsonify(error=f"You are checked into CR {active['room_no']}. Check out there before checking into another room."), 409
        raise
    return jsonify(ok=True, message=f"Checked into CR {room[0]['room_no']}.")

@app.post("/api/rooms/<int:rid>/check-out")
def room_checkout(rid):
    key = _student_key()
    if not key:
        return jsonify(error="Sign in as a student to check out."), 401
    active = q("SELECT classroom_id FROM active_checkins WHERE student_key=%s", (key,), one=True)
    if not active:
        return jsonify(error="You are not currently checked into a room."), 409
    if active["classroom_id"] != rid:
        room = q("SELECT room_no FROM classrooms WHERE id=%s", (active["classroom_id"],), one=True)
        label = room["room_no"] if room else "your active room"
        return jsonify(error=f"Check out of CR {label} before changing rooms."), 409
    q("DELETE FROM active_checkins WHERE student_key=%s AND classroom_id=%s", (key, rid), write=True)
    return jsonify(ok=True, message="Checked out. You can now check into another room.")

@app.post("/api/rooms/<int:rid>/empty")
def room_confirm_empty(rid):
    key = _student_key()
    student = session.get("student") or {}
    if not key:
        return jsonify(error="Sign in as a student to update room availability."), 401
    room = statuses(room_id=rid)
    if not room:
        return jsonify(error="Room not found."), 404
    if room[0]["status"] == "Class Ongoing":
        return jsonify(error="A room cannot be marked empty while a scheduled class is in session."), 409
    active = q("SELECT COUNT(*) n FROM active_checkins WHERE classroom_id=%s", (rid,), one=True)["n"]
    if active:
        return jsonify(error=f"{active} student check-in(s) are active here. The room cannot be marked empty yet."), 409
    q("""INSERT INTO student_updates(classroom_id,student_count,created_at,verified_empty)
         VALUES(%s,0,%s,1)""", (rid, now()), write=True)
    return jsonify(ok=True, message="Room confirmed empty. This update is now shared with other students.")

@app.get("/api/departments")
def departments(): return jsonify(q("SELECT code,name FROM departments ORDER BY code"))

@app.get("/api/rooms")
def rooms():
    a = request.args; text = a.get("q", "").strip().lower(); dept = a.get("dept", ""); stat = a.get("status", "")
    cap = int(a.get("min_capacity") or 0)
    res = [r for r in statuses() if (not text or text in r["room_no"].lower()) and (not dept or dept in r["depts"])
           and (not stat or r["status"] == stat) and r["capacity"] >= cap]
    for r in res: r.pop("schedule")
    return jsonify(rooms=res, time=now().strftime("%a %H:%M"), demo=os.getenv("DB_DRIVER", "sqlite").lower() == "sqlite")

@app.get("/api/rooms/<int:rid>")
def room(rid):
    r = statuses(room_id=rid)
    return jsonify(r[0]) if r else (jsonify(error="Room not found"), 404)

@app.post("/api/rooms/<int:rid>/update")
def update(rid):
    r = statuses(room_id=rid)
    if not r: return jsonify(error="Room not found"), 404
    try: n = int(request.json.get("student_count"))
    except (TypeError, ValueError): return jsonify(error="Enter the number of students present."), 400
    if not 0 <= n <= r[0]["capacity"]: return jsonify(error=f"Count must be between 0 and {r[0]['capacity']}."), 400
    q("INSERT INTO student_updates(classroom_id,student_count,created_at) VALUES(%s,%s,%s)", (rid, n, now()), write=True)
    return jsonify(ok=True)

@app.post("/api/rooms/<int:rid>/report")
def report(rid):
    r = statuses(room_id=rid)
    if not r: return jsonify(error="Room not found"), 404
    q("INSERT INTO reports(classroom_id,shown_status,note,created_at) VALUES(%s,%s,%s,%s)",
      (rid, r[0]["status"], (request.json.get("note") or "")[:200], now()), write=True)
    return jsonify(ok=True)

# ---------- admin API ----------
def admin(f):
    @wraps(f)
    def w(*a, **k):
        return f(*a, **k) if session.get("admin") else (jsonify(error="Login required"), 401)
    return w

@app.post("/api/admin/login")
def login():
    if request.json.get("password") == ADMIN_PASSWORD: session["admin"] = True; return jsonify(ok=True)
    return jsonify(error="Wrong password"), 401
@app.post("/api/admin/logout")
def logout(): session.clear(); return jsonify(ok=True)
@app.get("/api/admin/me")
def me(): return jsonify(admin=bool(session.get("admin")))

@app.get("/api/admin/rooms")
@admin
def a_rooms(): return jsonify(q("SELECT id,room_no,capacity FROM classrooms ORDER BY room_no"))
@app.post("/api/admin/rooms")
@admin
def a_room_add():
    d = request.json or {}
    room_no = str(d.get("room_no", "")).strip()
    if not room_no: return jsonify(error="Room number cannot be empty"), 400
    try: cap = int(d.get("capacity") or 60)
    except (TypeError, ValueError): cap = 60
    try:
        q("INSERT INTO classrooms(room_no,capacity) VALUES(%s,%s)", (room_no, cap), write=True)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(error=str(e)), 400

@app.put("/api/admin/rooms/<int:rid>")
@admin
def a_room_edit(rid):
    d = request.json or {}
    room_no = str(d.get("room_no", "")).strip()
    if not room_no: return jsonify(error="Room number cannot be empty"), 400
    try: cap = int(d.get("capacity") or 60)
    except (TypeError, ValueError): cap = 60
    try:
        q("UPDATE classrooms SET room_no=%s,capacity=%s WHERE id=%s", (room_no, cap, rid), write=True)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(error=str(e)), 400

@app.delete("/api/admin/rooms/<int:rid>")
@admin
def a_room_del(rid): q("DELETE FROM classrooms WHERE id=%s", (rid,), write=True); return jsonify(ok=True)

@app.post("/api/admin/departments")
@admin
def a_dept():
    d = request.json or {}
    code = str(d.get("code", "")).strip().upper()
    name = str(d.get("name", "")).strip()
    if not code or not name: return jsonify(error="Department code and name are required"), 400
    try:
        q("INSERT INTO departments(code,name) VALUES(%s,%s) ON DUPLICATE KEY UPDATE name=VALUES(name)", (code, name), write=True)
        return jsonify(ok=True)
    except Exception as e:
        return jsonify(error=str(e)), 400

def add_slot(d):
    room = str(d.get("room_no", "")).strip()
    if not room: raise ValueError("Room number is required.")
    q("INSERT IGNORE INTO classrooms(room_no) VALUES(%s)", (room,), write=True)
    r = q("SELECT id FROM classrooms WHERE room_no=%s", (room,), one=True)
    if not r: raise ValueError(f"Could not find or create classroom '{room}'.")
    rid = r["id"]
    day = d.get("day_of_week") if "day_of_week" in d else (d.get("day") or d.get("day_of_week(0=Mon)"))
    if day is None: raise ValueError("day_of_week is required.")
    q("INSERT INTO timetable_slots(dept_code,classroom_id,day_of_week,start_time,end_time,subject,faculty) VALUES(%s,%s,%s,%s,%s,%s,%s)",
      (str(d["dept_code"]).strip().upper(), rid, int(day), d["start_time"], d["end_time"], d["subject"], d.get("faculty", "")), write=True)

@app.get("/api/admin/slots")
@admin
def a_slots():
    d = request.args.get("dept", "")
    return jsonify(q("""SELECT s.id,s.dept_code,c.room_no,s.day_of_week,TIME_FORMAT(start_time,'%H:%i') start_time,
        TIME_FORMAT(end_time,'%H:%i') end_time,s.subject,s.faculty FROM timetable_slots s JOIN classrooms c ON c.id=s.classroom_id
        WHERE (%s='' OR s.dept_code=%s) ORDER BY s.dept_code,s.day_of_week,s.start_time""", (d, d)))
@app.post("/api/admin/slots")
@admin
def a_slot_add():
    try: add_slot(request.json); return jsonify(ok=True)
    except Exception as e: return jsonify(error=str(e)), 400
@app.delete("/api/admin/slots/<int:sid>")
@admin
def a_slot_del(sid): q("DELETE FROM timetable_slots WHERE id=%s", (sid,), write=True); return jsonify(ok=True)
@app.post("/api/admin/timetable/upload")
@admin
def a_upload():
    """CSV header: dept_code,room_no,day_of_week(0=Mon),start_time,end_time,subject,faculty"""
    n = 0
    try:
        for row in csv.DictReader(io.StringIO(request.files["file"].read().decode("utf-8-sig"))): add_slot(row); n += 1
    except Exception as e: return jsonify(error=f"Stopped after {n} rows: {e}"), 400
    return jsonify(ok=True, rows=n)

@app.get("/api/admin/reports")
@admin
def a_reports():
    rows = q("SELECT r.id,c.room_no,r.shown_status,r.note,r.created_at FROM reports r JOIN classrooms c ON c.id=r.classroom_id WHERE r.resolved=0 ORDER BY r.created_at DESC")
    for r in rows:
        value = r["created_at"]
        value = value if hasattr(value, "strftime") else __import__("datetime").datetime.fromisoformat(str(value))
        r["created_at"] = value.strftime("%d %b %H:%M")
    return jsonify(rows)
@app.post("/api/admin/reports/<int:rid>/resolve")
@admin
def a_resolve(rid): q("UPDATE reports SET resolved=1 WHERE id=%s", (rid,), write=True); return jsonify(ok=True)

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() in ("true", "1")
    app.run(host="0.0.0.0", port=port, debug=debug)
