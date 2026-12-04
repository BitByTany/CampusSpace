# CampusSpace – Smart Campus Classroom Availability (Flask PWA)
## Run
1. Install Python 3.10+ and the dependencies: `pip install -r requirements.txt`
2. Run `python app.py` -> http://localhost:5000. SQLite is used automatically and creates `campusspace.sqlite3` with a sample timetable and clearly labeled preview occupancy.
3. Open `/admin` to manage rooms, schedules and reports. In local preview mode the default admin password is `admin`.

### Use MySQL instead
Set `DB_DRIVER=mysql` and the MySQL connection variables from `.env.example`, then run `python seed.py` once before `python app.py`. Set a private `ADMIN_PASSWORD` and `SECRET_KEY` for shared or deployed use. SQLite is intended for a local single-user preview.
## Notes
- Statuses: timetable (Class Ongoing) > latest valid update (<=30 min) > Unverified (none / expired / last two updates disagree / 3+ open reports).
- Times are Asia/Kolkata. Install as PWA from the browser menu (service worker needs localhost or HTTPS).
- Capacities are placeholders (60). Set real ones in /admin. Add departments in /admin or `timetable_data.py`.
- Students sign in with their name and campus ID to check into a room. One active check-in is allowed per ID; check out before moving rooms. Check-in is disabled during a scheduled class and each active check-in adds one person to that room's displayed headcount.
- Signed-in students can confirm a room is empty to share a fresh availability update. Empty confirmations are blocked during scheduled classes and while anyone is checked into that room.
- Labs and TG slots have no CR number, so they are not in the data.
