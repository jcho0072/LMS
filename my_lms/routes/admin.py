from flask import render_template, redirect, url_for, flash, request, send_from_directory
from flask_login import login_required, current_user
from models import db, User, Course, Lesson
import os

def register_routes(app):
    """
    Register all admin-related routes
    """
    @app.route('/admin/pending-approvals')
    @login_required
    def pending_approvals():
        """
        Display all pending accounts newly created
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Collect all accounts which are pending
        pending_users = User.query.filter_by(status='pending').order_by(User.role, User.username).all()
        return render_template('admin/pending_approvals.html', pending_users=pending_users)

    @app.route('/admin/all-users')
    @login_required
    def all_users():
        """
        Display all approved accounts
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Obtain the role filtering conditions
        role_filter = request.args.get('role')
        
        if role_filter:
            # Filter all approved accounts according to the roles (student, instructor, admin)
            all_users = User.query.filter_by(role=role_filter, status='approved').order_by(User.username).all()
        else:
            # Order and display all approved accounts
            all_users = User.query.filter_by(status='approved').order_by(User.role, User.username).all()
        
        return render_template('admin/all_users.html', all_users=all_users, role_filter=role_filter)

    @app.route('/admin/approve-user/<int:user_id>', methods=['POST'])
    @login_required
    def approve_user(user_id):
        """
        Approve the user account newly created
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the user
        user = User.query.get_or_404(user_id)
        if user.status == 'pending':
            user.status = 'approved' # Change the status to approved
            db.session.commit()
            flash(f'User {user.username} ({user.role}) has been approved successfully!', 'success')
        else:
            flash('Invalid operation.', 'warning')
        
        return redirect(url_for('pending_approvals'))

    @app.route('/admin/reject-user/<int:user_id>', methods=['POST'])
    @login_required
    def reject_user(user_id):
        """
        Reject the user account newly created
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the user
        user = User.query.get_or_404(user_id)
        if user.status == 'pending':
            user.status = 'rejected' # Change the status to rejected
            db.session.commit()
            flash(f'User application for {user.username} has been rejected.', 'info')
        else:
            flash('Invalid operation.', 'warning')
        
        return redirect(url_for('pending_approvals'))

    @app.route('/admin/pending-lessons')
    @login_required
    def pending_lessons():
        """
        Display all pending lessons
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # View all pending lessons ordered by created time
        pending_lessons = Lesson.query.filter_by(status='pending').order_by(Lesson.created_at).all()
        return render_template('admin/pending_lessons.html', pending_lessons=pending_lessons)

    @app.route('/admin/approve-lesson/<int:lesson_id>', methods=['POST'])
    @login_required
    def approve_lesson(lesson_id):
        """
        Approve the lesson newly created by an instructor
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.status == 'pending':
            # Check whether the request is creating or editing
            if lesson.original_version_id:
                # Handle lesson edit requests
                original_lesson = Lesson.query.get(lesson.original_version_id)
                if original_lesson:
                    original_lesson.title = lesson.title
                    original_lesson.content = lesson.content
                    original_lesson.video_url = lesson.video_url
                    original_lesson.file_path = lesson.file_path
                    original_lesson.order = lesson.order
                    original_lesson.deadline = lesson.deadline
                    db.session.delete(lesson) # Delete the request
                    db.session.commit()
                    flash(f'Lesson modification approved! Original lesson has been updated.', 'success')
                else:
                    # The original lesson does not exist. Approve the new lesson directly
                    lesson.status = 'approved'
                    db.session.commit()
                    flash(f'Lesson "{lesson.title}" has been approved successfully!', 'success')
            else:
                # Approve the newly created chapter
                lesson.status = 'approved'
                db.session.commit()
                flash(f'Lesson "{lesson.title}" has been approved successfully!', 'success')
        else:
            flash('Invalid operation.', 'warning')
        
        # Determine the redirect direction based on the source page
        if request.referrer and 'pending-lessons' in request.referrer:
            return redirect(url_for('pending_lessons'))
        return redirect(url_for('pending_lessons'))

    @app.route('/admin/reject-lesson/<int:lesson_id>', methods=['POST'])
    @login_required
    def reject_lesson(lesson_id):
        """
        Reject the lesson created or edited by an instructor
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.status == 'pending':
            if lesson.original_version_id:
                # Reject lesson edit request and retain the original lesson
                db.session.delete(lesson)
                db.session.commit()
                flash(f'Lesson modification has been rejected. The original lesson remains unchanged.', 'info')
            else:
                # Reject newly created lesson
                lesson.status = 'rejected'
                db.session.commit()
                flash(f'Lesson "{lesson.title}" has been rejected.', 'info')
        else:
            flash('Invalid operation.', 'warning')
        
        # Determine the redirect direction based on the source page
        if request.referrer and 'pending-lessons' in request.referrer:
            return redirect(url_for('pending_lessons'))
        return redirect(url_for('pending_lessons'))

    @app.route('/admin/pending-courses')
    @login_required
    def pending_courses():
        """
        Display all pending courses
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        pending_courses = Course.query.filter_by(status='pending').all()
        # Obtain course statistics for dashboard display
        approved_course_count = Course.query.filter_by(status='approved').count()
        rejected_course_count = Course.query.filter_by(status='rejected').count()
        total_course_count = Course.query.count()
        
        return render_template('admin/pending_courses.html', 
                             pending_courses=pending_courses,
                             approved_course_count=approved_course_count,
                             rejected_course_count=rejected_course_count,
                             total_course_count=total_course_count)

    @app.route('/admin/approve-course/<int:course_id>', methods=['POST'])
    @login_required
    def approve_course(course_id):
        """
        Approve the course newly created by an instructor
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the course
        course = Course.query.get_or_404(course_id)
        if course.status == 'pending':
            course.status = 'approved' # Change the status of the course to approved
            db.session.commit()
            flash(f'Course "{course.title}" has been approved successfully!', 'success')
        else:
            flash('Invalid operation.', 'warning')
        
        # Determine the redirect direction based on the source page
        if request.referrer and 'pending-courses' in request.referrer:
            return redirect(url_for('pending_courses'))
        return redirect(url_for('pending_courses'))

    @app.route('/admin/reject-course/<int:course_id>', methods=['POST'])
    @login_required
    def reject_course(course_id):
        """
        Reject the course newly created by an instructor
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the course
        course = Course.query.get_or_404(course_id)
        if course.status == 'pending':
            course.status = 'rejected'
            db.session.commit()
            flash(f'Course "{course.title}" has been rejected.', 'info')
        else:
            flash('Invalid operation.', 'warning')
        
        # Determine the redirect direction based on the source page
        if request.referrer and 'pending-courses' in request.referrer:
            return redirect(url_for('pending_courses'))
        return redirect(url_for('pending_courses'))

    @app.route('/admin/pending-courses/<int:course_id>')
    @login_required
    def view_pending_course(course_id):
        """
        View the details of pending courses
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the course
        course = Course.query.get_or_404(course_id)
        if course.status != 'pending':
            flash('This course is not pending approval.', 'warning')
            return redirect(url_for('pending_courses'))
        
        return render_template('admin/view_pending_course.html', course=course)

    @app.route('/admin/pending-lessons/<int:lesson_id>')
    @login_required
    def view_pending_lesson(lesson_id):
        """
        View the details of pending lessons
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.status != 'pending':
            flash('This lesson is not pending approval.', 'warning')
            return redirect(url_for('pending_lessons'))
        
        return render_template('admin/view_pending_lesson.html', lesson=lesson)
    
    @app.route('/admin/download/<filename>')
    @login_required
    def admin_download_file(filename):
        """
        Allow the admin to download the file when the admin view the pending lesson
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        try:
            # Build the file path and check if the file exists
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            full_path = os.path.join(app.root_path, file_path)
            
            if not os.path.exists(full_path):
                flash('File not found.', 'danger')
                return redirect(request.referrer or url_for('home'))
            
            # Send the file to the client for download
            return send_from_directory(
                directory=os.path.join(app.root_path, app.config['UPLOAD_FOLDER']),
                path=filename,
                as_attachment=True
            )
            
        except Exception as e:
            flash(f'Error downloading file: {str(e)}', 'danger')
            return redirect(request.referrer or url_for('home'))
        
    @app.route('/admin/pending-lessons/<int:lesson_id>/quiz')
    @login_required
    def view_pending_lesson_quiz(lesson_id):
        """
        View the details of quiz in the pending lesson
        """
        # Only admin can visit
        if current_user.role != 'admin':
            flash('Access denied. Administrator privileges required.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.status != 'pending':
            flash('This lesson is not pending approval.', 'warning')
            return redirect(url_for('pending_lessons'))
        
        # Check whether the lesson has quiz
        if not lesson.quiz:
            flash('This lesson does not have a quiz.', 'warning')
            return redirect(url_for('view_pending_lesson', lesson_id=lesson_id))
        
        return render_template('admin/view_pending_quiz.html', lesson=lesson)