from datetime import datetime, time, timedelta, timezone
import pytz
from models import db, Classroom
from apscheduler.schedulers.background import BackgroundScheduler

KL = pytz.timezone("Asia/Kuala_Lumpur")

def close_overdue_classrooms():
    """Mark classrooms 'completed' when their stored UTC end_date has passed."""
    now_utc = datetime.now(timezone.utc)

    active = Classroom.query.filter(Classroom.status == "active").all()
    to_complete = [c.id for c in active if c.end_date and c.end_date <= now_utc]

    if to_complete:
        (db.session.query(Classroom)
         .filter(Classroom.id.in_(to_complete))
         .update({"status": "completed"}, synchronize_session=False))
        db.session.commit()