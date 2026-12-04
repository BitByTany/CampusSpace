"""Small database adapter: zero-setup SQLite locally, optional MySQL for deployment."""
import os
import re
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

DRIVER = os.getenv("DB_DRIVER", "sqlite").strip().lower()
_MYSQL_CHECKINS_READY = False


def _sqlite_path():
    return Path(os.getenv("SQLITE_PATH", Path(__file__).with_name("campusspace.sqlite3")))


def _sqlite_connect():
    path = _sqlite_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.create_function("TIME_FORMAT", 2, lambda value, fmt: str(value or "")[:5])
    return c


def _bootstrap_sqlite():
    c = _sqlite_connect()
    c.executescript("""
      CREATE TABLE IF NOT EXISTS departments (code TEXT PRIMARY KEY, name TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS classrooms (id INTEGER PRIMARY KEY AUTOINCREMENT, room_no TEXT NOT NULL UNIQUE, capacity INTEGER NOT NULL DEFAULT 60);
      CREATE TABLE IF NOT EXISTS timetable_slots (id INTEGER PRIMARY KEY AUTOINCREMENT, dept_code TEXT NOT NULL REFERENCES departments(code) ON DELETE CASCADE,
        classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE, day_of_week INTEGER NOT NULL, start_time TEXT NOT NULL,
        end_time TEXT NOT NULL, subject TEXT NOT NULL, faculty TEXT DEFAULT '');
      CREATE TABLE IF NOT EXISTS student_updates (id INTEGER PRIMARY KEY AUTOINCREMENT, classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
        student_count INTEGER NOT NULL, created_at TEXT NOT NULL, verified_empty INTEGER NOT NULL DEFAULT 0);
      CREATE TABLE IF NOT EXISTS active_checkins (student_key TEXT PRIMARY KEY, student_identifier TEXT NOT NULL, student_name TEXT NOT NULL,
        classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE, checked_in_at TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, classroom_id INTEGER NOT NULL REFERENCES classrooms(id) ON DELETE CASCADE,
        shown_status TEXT, note TEXT, created_at TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
    """)
    update_columns = {row["name"] for row in c.execute("PRAGMA table_info(student_updates)").fetchall()}
    if "verified_empty" not in update_columns:
        c.execute("ALTER TABLE student_updates ADD COLUMN verified_empty INTEGER NOT NULL DEFAULT 0")
    empty = c.execute("SELECT COUNT(*) FROM classrooms").fetchone()[0] == 0
    if empty:
        from timetable_data import DEPARTMENTS, TIMETABLES
        from datetime import datetime
        c.executemany("INSERT INTO departments(code,name) VALUES(?,?)", DEPARTMENTS.items())
        for code, slots in TIMETABLES.items():
            for day, start, end, room, subject, faculty in slots:
                c.execute("INSERT OR IGNORE INTO classrooms(room_no,capacity) VALUES(?,60)", (room,))
                rid = c.execute("SELECT id FROM classrooms WHERE room_no=?", (room,)).fetchone()[0]
                c.execute("INSERT INTO timetable_slots(dept_code,classroom_id,day_of_week,start_time,end_time,subject,faculty) VALUES(?,?,?,?,?,?,?)",
                          (code, rid, day, start, end, subject, faculty))
        # Explicit demo observations keep the first visit useful; these are labeled sample data in the UI.
        observed = datetime.now().replace(microsecond=0).isoformat(sep=" ")
        for room, count in (("37", 0), ("11", 12), ("33", 8), ("12", 0), ("40", 28), ("16", 0)):
            rid = c.execute("SELECT id FROM classrooms WHERE room_no=?", (room,)).fetchone()
            if rid:
                c.execute("INSERT INTO student_updates(classroom_id,student_count,created_at) VALUES(?,?,?)", (rid[0], count, observed))
    c.commit()
    c.close()


def conn(db=True):
    global _MYSQL_CHECKINS_READY
    if DRIVER == "sqlite":
        _bootstrap_sqlite()
        return _sqlite_connect()
    import mysql.connector
    ssl_ca = (os.getenv("DB_SSL_CA") or "").strip()
    ssl_kwargs = {"ssl_ca": ssl_ca, "ssl_verify_cert": True, "ssl_verify_identity": True} if ssl_ca else {}
    kwargs = {"host": os.getenv("DB_HOST", "localhost"), "user": os.getenv("DB_USER", "root"),
              "password": os.getenv("DB_PASSWORD", ""), "port": int(os.getenv("DB_PORT", 3306)), **ssl_kwargs}
    if db:
        kwargs["database"] = os.getenv("DB_NAME", "campusspace")
    c = mysql.connector.connect(**kwargs)
    if not _MYSQL_CHECKINS_READY:
        cur = c.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS active_checkins (
          student_key VARCHAR(255) PRIMARY KEY, student_identifier VARCHAR(255) NOT NULL,
          student_name VARCHAR(120) NOT NULL, classroom_id INT NOT NULL, checked_in_at DATETIME NOT NULL,
          FOREIGN KEY (classroom_id) REFERENCES classrooms(id) ON DELETE CASCADE, INDEX (classroom_id))""")
        cur.execute("SHOW COLUMNS FROM student_updates LIKE 'verified_empty'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE student_updates ADD COLUMN verified_empty TINYINT NOT NULL DEFAULT 0")
        c.commit()
        cur.close()
        _MYSQL_CHECKINS_READY = True
    return c


def _sqlite_sql(sql):
    sql = re.sub(r"%s", "?", sql)
    sql = re.sub(r"ON DUPLICATE KEY UPDATE name=VALUES\(name\)", "ON CONFLICT(code) DO UPDATE SET name=excluded.name", sql, flags=re.I)
    return sql


def q(sql, args=(), one=False, write=False):
    c = conn()
    try:
        if DRIVER == "sqlite":
            cur = c.execute(_sqlite_sql(sql), args)
            if write:
                c.commit()
                return cur.lastrowid
            rows = cur.fetchall()
            result = [dict(row) for row in rows]
            return (result[0] if result else None) if one else result
        cur = c.cursor(dictionary=True)
        try:
            cur.execute(sql, args)
            if write:
                c.commit()
                return cur.lastrowid
            return cur.fetchone() if one else cur.fetchall()
        finally:
            cur.close()
    finally:
        c.close()
