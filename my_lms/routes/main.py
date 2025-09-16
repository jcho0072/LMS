from models import User, Course, Lesson, CourseEnrollment, CourseLesson, db
from flask import render_template, redirect, url_for, flash, request, send_from_directory
from flask_login import login_required, current_user
import os

def register_routes(app):
    """
    Register main page routes
    """
    @app.route('/')
    def home():
        """
        Redirct to the correct main page
        """
        # Check if the user has loged in
        if current_user.is_authenticated:
            if current_user.role == 'admin':
                return redirect(url_for('admin_dashboard'))
            elif current_user.role == 'instructor':
                return redirect(url_for('instructor_dashboard'))
            else:
                return redirect(url_for('student_dashboard'))
        else:
            return render_template('index.html')
    
    @app.route('/dashboard/student')
    @login_required
    def student_dashboard():
        """
        Display the student dashboard
        """
        # Only student can visit
        if current_user.role != 'student':
            flash('Access denied. Student area only.', 'danger')
            return redirect(url_for('home'))
        return render_template('dashboard/student.html')

    @app.route('/dashboard/instructor')
    @login_required
    def instructor_dashboard():
        """
        Display the instructor dashboard
        """
        # Only student can visit
        if current_user.role != 'instructor':
            flash('Access denied. Instructor area only.', 'danger')
            return redirect(url_for('home'))
        return render_template('dashboard/instructor.html')

    @app.route('/dashboard/admin')
    @login_required
    def admin_dashboard():
        """
        Display the admin dashboard
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Admin area only.', 'danger')
            return redirect(url_for('home'))
        
        # Count the numbers of data should be displayed
        pending_count = User.query.filter_by(status='pending').count() # Pending accounts number
        pending_course_count = Course.query.filter_by(status='pending').count() # Pending course number
        total_users = User.query.filter_by(status='approved').count() # Total approved users number
        student_count = User.query.filter_by(role='student', status='approved').count() # Approved students number
        instructor_count = User.query.filter_by(role='instructor', status='approved').count() # Approved instructors number
        approved_course_count = Course.query.filter_by(status='approved').count() # Approved courses number
        rejected_course_count = Course.query.filter_by(status='rejected').count() # Rejected courses number
        total_course_count = Course.query.count() # Total courses number
        pending_lesson_count = Lesson.query.filter_by(status='pending').count() # Pending lessons number
        total_lesson_count = Lesson.query.count() # Total lessons number
        
        return render_template('dashboard/admin.html', 
                             pending_count=pending_count,
                             pending_course_count=pending_course_count,
                             total_users=total_users,
                             student_count=student_count,
                             instructor_count=instructor_count,
                             approved_course_count=approved_course_count,
                             rejected_course_count=rejected_course_count,
                             total_course_count=total_course_count,
                             pending_lesson_count=pending_lesson_count,
                             total_lesson_count=total_lesson_count)

    @app.route('/download/<filename>')
    @login_required
    def download_file(filename):
        """
        Allow user to download file
        """
        try:
            # Build file path
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            full_path = os.path.join(app.root_path, file_path)
            
            # Check if the file exists
            if not os.path.exists(full_path):
                flash('File not found.', 'danger')
                return redirect(request.referrer or url_for('home'))
            
            # If the current user is student, make sure the student has enrolled the course which the lesson belongs to
            if current_user.role == 'student':
                lesson = Lesson.query.filter(Lesson.file_path.contains(filename)).first()
                if lesson:
                    # Find courses that contain this lesson through CourseLesson relationship
                    courses_with_lesson = db.session.query(CourseLesson.course_id).filter(
                        CourseLesson.lesson_id == lesson.id
                    ).all()
                    course_ids = [course_id for (course_id,) in courses_with_lesson]
                    
                    # Check if student is enrolled in any of these courses
                    enrollment = CourseEnrollment.query.filter(
                        CourseEnrollment.course_id.in_(course_ids),
                        CourseEnrollment.student_id == current_user.id
                    ).first()
                    if not enrollment:
                        flash('You are not enrolled in any course that contains this lesson.', 'danger')
                        return redirect(url_for('student_my_courses'))
            
            # Send files to users for download
            return send_from_directory(
                directory=os.path.join(app.root_path, app.config['UPLOAD_FOLDER']),
                path=filename,
                as_attachment=True
            )
            
        except Exception as e:
            # Handle exceptions during the download process
            flash(f'Error downloading file: {str(e)}', 'danger')
            return redirect(request.referrer or url_for('home'))