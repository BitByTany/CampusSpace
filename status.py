from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from db import q

IST = ZoneInfo("Asia/Kolkata")
WINDOW_MIN = 30
REPORT_LIMIT = 3


def now():
    return datetime.now(IST).replace(tzinfo=None)


def _as_datetime(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def statuses(t=None, room_id=None):
    """Build room status from today's timetable, recent reports, and student updates."""
    t = t or now()
    sec = t.hour * 3600 + t.minute * 60
    since = t - timedelta(minutes=WINDOW_MIN)
    rooms = q("""SELECT c.id,c.room_no,c.capacity,
                 (SELECT GROUP_CONCAT(DISTINCT dept_code) FROM timetable_slots s WHERE s.classroom_id=c.id) depts
                 FROM classrooms c WHERE (%s IS NULL OR c.id=%s) ORDER BY c.room_no""", (room_id, room_id))
    slots = q("SELECT classroom_id,dept_code,subject,faculty,day_of_week,start_time,end_time FROM timetable_slots WHERE day_of_week=%s ORDER BY start_time", (t.weekday(),))
    updates = q("SELECT classroom_id,student_count,created_at,verified_empty FROM student_updates ORDER BY created_at DESC,id DESC")
    checkins = q("SELECT classroom_id,COUNT(*) n FROM active_checkins GROUP BY classroom_id")
    checked_in_by_room = {r["classroom_id"]: r["n"] for r in checkins}
    reports = q("SELECT classroom_id,COUNT(*) n FROM reports WHERE created_at >= %s AND resolved=0 GROUP BY classroom_id", (since,))
    report_counts = {r["classroom_id"]: r["n"] for r in reports}
    out = []
    for room in rooms:
        mine = []
        for row in slots:
            if row["classroom_id"] != room["id"]:
                continue
            slot = dict(row)
            start = str(slot["start_time"])[:5]
            end = str(slot["end_time"])[:5]
            slot["st"], slot["et"] = start, end
            slot["a"] = int(start[:2]) * 3600 + int(start[3:5]) * 60
            slot["b"] = int(end[:2]) * 3600 + int(end[3:5]) * 60
            mine.append(slot)
        current = next((s for s in mine if s["a"] <= sec < s["b"]), None)
        upcoming = next((s for s in mine if s["a"] > sec), None)
        recent = [u for u in updates if u["classroom_id"] == room["id"] and _as_datetime(u["created_at"]) >= since]
        checked_in = checked_in_by_room.get(room["id"], 0)
        counts, detail = None, ""
        if current:
            state = "Class Ongoing"
            detail = f"{current['subject']} ({current['dept_code']}) until {current['et']}"
            if checked_in:
                counts = checked_in
                detail += f" · {checked_in} checked in"
        elif recent and recent[0].get("verified_empty") and not checked_in:
            state = "Vacant"
            counts = 0
            detail = "A student recently confirmed this room is empty."
        elif not recent:
            if checked_in:
                state = "Occupied"
                counts = checked_in
                detail = f"{checked_in} checked in · no other recent occupancy update."
            else:
                state = "Unverified"
                detail = "No update in the last 30 minutes."
        elif len(recent) > 1 and (recent[0]["student_count"] > 0) != (recent[1]["student_count"] > 0):
            state = "Unverified"
            detail = "Recent updates disagree."
            counts = recent[0]["student_count"] + checked_in
        elif report_counts.get(room["id"], 0) >= REPORT_LIMIT:
            state = "Unverified"
            detail = "Reported as incorrect; under review."
            counts = recent[0]["student_count"] + checked_in
        else:
            counts = recent[0]["student_count"] + checked_in
            state = "Occupied" if counts > 0 else "Vacant"
            detail = "Recent occupancy update" + (f" · {checked_in} checked in" if checked_in else ".")
        if upcoming and state != "Class Ongoing":
            detail = (detail + " " if detail else "") + f"Next lecture {upcoming['st']} ({upcoming['dept_code']})."
        capacity = room["capacity"]
        out.append({"id": room["id"], "room_no": room["room_no"], "capacity": capacity,
                    "depts": (room["depts"] or "").split(",") if room["depts"] else [], "status": state,
                    "count": counts, "pct": round(counts * 100 / capacity) if counts is not None and capacity else None,
                    "detail": detail,
                    "schedule": [{"time": f"{s['st']}-{s['et']}", "subject": s["subject"], "dept": s["dept_code"], "faculty": s["faculty"]} for s in mine]})
    return out
