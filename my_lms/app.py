from flask import Flask
from flask_login import LoginManager
from flask_migrate import Migrate
from config import Config
from models import db, User, Lesson
import pytz

# Import routes
from routes.auth import register_routes as register_auth_routes
from routes.admin import register_routes as register_admin_routes
from routes.instructor import register_routes as register_instructor_routes
from routes.student import register_routes as register_student_routes
from routes.main import register_routes as register_main_routes

# Flask-Login configuration
login_manager = LoginManager()
login_manager.login_view = 'login'  # Route for the login page
login_manager.login_message_category = 'info'

# Flask application initialization
app = Flask(__name__)
app.config.from_object(Config)

# Initialize extensions
db.init_app(app)
login_manager.init_app(app)
migrate = Migrate(app, db)  # <-- NEW: Flask-Migrate setup

@app.template_filter('kltime')
def kltime_filter(utc_time):
    """Convert UTC datetime to Kuala Lumpur time for display in templates."""
    if utc_time is None:
        return "N/A"
    try:
        kl_tz = pytz.timezone('Asia/Kuala_Lumpur')
        if utc_time.tzinfo is None:
            # Assume naive datetime is UTC
            utc_time = pytz.utc.localize(utc_time)
        else:
            # Normalize to UTC first
            utc_time = utc_time.astimezone(pytz.utc)
        kl_time = utc_time.astimezone(kl_tz)
        return kl_time.strftime('%Y-%m-%d %H:%M')
    except Exception:
        return str(utc_time)

# Register routes
register_auth_routes(app)
register_admin_routes(app)
register_instructor_routes(app)
register_student_routes(app)
register_main_routes(app)

@login_manager.user_loader
def load_user(user_id):
    """Flask-Login user loader."""
    return User.query.get(int(user_id))

# Initialise database and add defaults
with app.app_context():
    db.create_all()
    print("Database tables checked/created successfully!")

    # Create a default admin account if missing
    if not User.query.filter_by(username='admin').first():
        admin_user = User(
            title='Mr',
            first_name='System',
            last_name='Administrator',
            username='admin',
            email='admin@lms.com',
            role='admin',
            status='approved'
        )
        admin_user.set_password('admin123')
        db.session.add(admin_user)
        db.session.commit()
        print("Default admin created: username='admin', password='admin123'")

    # Ensure lessons have a status
    lessons = Lesson.query.all()
    for lesson in lessons:
        if not lesson.status:
            lesson.status = 'approved'
    db.session.commit()

if __name__ == '__main__':
    app.run(debug=True)
