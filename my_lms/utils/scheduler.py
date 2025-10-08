from datetime import datetime, timedelta
import pytz
from models import db, Classroom
from apscheduler.schedulers.background import BackgroundScheduler

KL = pytz.timezone("Asia/Kuala_Lumpur")

def close_overdue_classrooms():
    now_utc = datetime.utcnow().replace(tzinfo=pytz.UTC)
    opens = Classroom.query.filter_by(status='open').all()
    to_close = []

    for cls in opens:
        # end date = start_date + duration_weeks
        end_date = cls.start_date + timedelta(weeks=cls.duration_weeks or 0)
        # close after local end-of-day
        local_eod = KL.localize(datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59))
        if now_utc >= local_eod.astimezone(pytz.UTC):
            to_close.append(cls.id)

    if to_close:
        (db.session.query(Classroom)
         .filter(Classroom.id.in_(to_close))
         .update({"status": "closed", "closed_at": datetime.utcnow()}, synchronize_session=False))
        db.session.commit()
