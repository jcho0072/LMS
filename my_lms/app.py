from apscheduler.schedulers.background import BackgroundScheduler
import atexit
import os
from flask import Flask, redirect, url_for, flash
from flask_login import LoginManager
from config import Config
from models import db, User, Lesson, Notification
import pytz
from utils.scheduler import close_overdue_classrooms


# ----------------------------
# Flask app & configuration
# ----------------------------
app = Flask(__name__)
app.config.from_object(Config)

if not app.config.get("SECRET_KEY"):
    app.config["SECRET_KEY"] = "fallback-secret-key"
app.secret_key = app.config["SECRET_KEY"]

# ----------------------------
# Extensions
# ----------------------------
db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"                 # endpoint name from routes/auth.py
login_manager.login_message_category = "warning"

# Redirect unauthenticated users to /login instead of 401/403
@login_manager.unauthorized_handler
def unauthorized():
    flash("Please log in to continue.", "warning")
    return redirect(url_for(login_manager.login_view))

@login_manager.user_loader
def load_user(user_id):
    """Flask-Login user loader."""
    try:
        return User.query.get(int(user_id))
    except Exception:
        return None

# ----------------------------
# Template filters
# ----------------------------
@app.template_filter("kltime")
def kltime_filter(utc_time):
    """Convert UTC datetime to Kuala Lumpur time for display in templates."""
    if utc_time is None:
        return "N/A"
    try:
        kl_tz = pytz.timezone("Asia/Kuala_Lumpur")
        # Normalize to UTC then convert
        if utc_time.tzinfo is None:
            utc_time = pytz.utc.localize(utc_time)
        else:
            utc_time = utc_time.astimezone(pytz.utc)
        kl_time = utc_time.astimezone(kl_tz)
        return kl_time.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(utc_time)

# ----------------------------
# Route registration (ONLY here)
# ----------------------------
from routes.auth import register_routes as register_auth_routes
from routes.admin import register_routes as register_admin_routes
from routes.instructor import register_routes as register_instructor_routes
from routes.student import register_routes as register_student_routes
from routes.main import register_routes as register_main_routes
from routes.classroom import register_routes as register_classroom_routes
from routes.instructor_grading import bp as grading_bp

register_auth_routes(app)
register_admin_routes(app)
register_instructor_routes(app)
register_student_routes(app)
register_main_routes(app)
register_classroom_routes(app)
app.register_blueprint(grading_bp)

# ----------------------------
# DB bootstrap (dev convenience)
# ----------------------------
with app.app_context():
    db.create_all()
    print("Database tables checked/created successfully!")

    # Create a default admin if missing
    if not User.query.filter_by(username="admin").first():
        admin_user = User(
            title="Mr",
            first_name="System",
            last_name="Administrator",
            username="admin",
            email="admin@lms.com",
            role="admin",
            status="approved",
        )
        admin_user.set_password("admin123")
        db.session.add(admin_user)
        db.session.commit()
        print("Default admin created: username='admin', password='admin123'")

    # Ensure lessons have a status (backfill)
    lessons = Lesson.query.all()
    updated = False
    for lesson in lessons:
        if not getattr(lesson, "status", None):
            lesson.status = "approved"
            updated = True
    if updated:
        db.session.commit()

# ---- Scheduler (auto-close classrooms) ----
def start_scheduler(app):
    # Avoid double-start when using Flask reloader in debug
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return

    scheduler = BackgroundScheduler(timezone="Asia/Kuala_Lumpur")

    # Run daily just after midnight KL time
    scheduler.add_job(
        func=lambda: (app.app_context().push(), close_overdue_classrooms()),
        trigger="cron",
        hour=0,
        minute=5,
        id="close_overdue_classrooms_daily",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    # Optional: also run hourly as a safety net
    # scheduler.add_job(lambda: (app.app_context().push(), close_overdue_classrooms()),
    #                   "cron", minute=15, id="close_overdue_classrooms_hourly", replace_existing=True)

    scheduler.start()
    atexit.register(lambda: scheduler.shutdown(wait=False))

start_scheduler(app)

# ----------------------------
# Entrypoint
# ----------------------------
if __name__ == "__main__":
    app.run(debug=True)
