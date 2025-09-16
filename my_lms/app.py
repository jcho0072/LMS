from flask import Flask
from flask_login import LoginManager
from config import Config
from models import db, User, Lesson
import pytz

from routes.auth import register_routes as register_auth_routes
from routes.admin import register_routes as register_admin_routes
from routes.instructor import register_routes as register_instructor_routes
from routes.student import register_routes as register_student_routes
from routes.main import register_routes as register_main_routes


# Flask-Login configuration
login_manager = LoginManager()
login_manager.login_view = 'login' # Set the route for the login page
login_manager.login_message_category = 'info' # Set the category of the login prompt message

# Flask application initialization
app = Flask(__name__)
app.config.from_object(Config) # Load the configuration from config.py

# Initialize the extension
db.init_app(app)
login_manager.init_app(app)

@app.template_filter('kltime')
def kltime_filter(utc_time):
    """
    A template filter for converting UTC time to Kuala Lumpur time
    """
    if utc_time is None:
        return "N/A"
    
    try:
        kl_tz = pytz.timezone('Asia/Kuala_Lumpur')
        
        if utc_time.tzinfo is None:
            # If no timezone, assume it's UTC time and convert to KL time
            utc_time = pytz.utc.localize(utc_time)
            kl_time = utc_time.astimezone(kl_tz)
            return kl_time.strftime('%Y-%m-%d %H:%M')
        else:
            # If has timezone, convert to Kuala Lumpur time
            utc_time = utc_time.astimezone(pytz.utc)
            kl_time = utc_time.astimezone(kl_tz)
            return kl_time.strftime('%Y-%m-%d %H:%M')
    except Exception as e:
        return str(utc_time)

register_auth_routes(app) # Authenticate related routes (login, register)
register_admin_routes(app) # Admin routes
register_instructor_routes(app) # Instructor routes
register_student_routes(app) # Student routes
register_main_routes(app) # Main page routes

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Initialise database and migrate data
with app.app_context():
    db.create_all()
    print("Database tables have been created successfully!")

    # Create a default admin account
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
        print("Default admin account created: username='admin', password='admin123'")
    
    # Set the default state for the existing lesson
    lessons = Lesson.query.all()
    for lesson in lessons:
        if not lesson.status:
            lesson.status = 'approved'
    db.session.commit()

if __name__ == '__main__':
    app.run(debug=True)