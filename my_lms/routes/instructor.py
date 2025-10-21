from flask import render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_required, current_user
from datetime import datetime
import pytz
import os
from werkzeug.utils import secure_filename
from models import (Course, CourseEnrollment, User, Lesson, Quiz, QuizQuestion, 
                   QuizOption, db, QuizAnswer, QuizSubmission, CourseLesson, 
                   Classroom, ClassroomEnrollment, Notification, Rubric, 
                   RubricCriterion, Assignment, AssignmentSubmission, AssignmentQuestion, Grade, AssignmentOption,
                   AssignmentResource)
from utils.file_handling import save_uploaded_file
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from flask import jsonify, abort

def _allowed_file(filename):
    """Check if file extension is allowed"""
    ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx', 'txt', 'png', 'jpg', 'jpeg', 'gif'}
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def _secure_filename(filename):
    """Generate secure filename"""
    return secure_filename(filename)

def parse_deadline_with_timezone(deadline_str):
    """
    Parse deadline string and convert to UTC for storage
    """
    if not deadline_str:
        return None
    
    # Parse the datetime string (assumes it's in local time)
    naive_dt = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M')
    # Get Kuala Lumpur timezone
    kl_tz = pytz.timezone('Asia/Kuala_Lumpur')
    # Localize the naive datetime to KL timezone
    kl_dt = kl_tz.localize(naive_dt)
    # Convert to UTC for storage
    utc_dt = kl_dt.astimezone(pytz.utc)
    
    return utc_dt

def _parse_credits(raw: str | None, min_value: int = 1, max_value: int = 6) -> int | None:
    """Return an int within [min_value, max_value], or None if invalid/out of range."""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    return v if min_value <= v <= max_value else None

def _parse_grade(raw):
    try:
        g = int(raw)
    except (TypeError, ValueError):
        return None
    return g if 0 <= g <= 100 else None

def recompute_course_credits(course_id: int) -> None:
    total = db.session.query(func.coalesce(func.sum(Lesson.credits), 0)) \
        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id) \
        .filter(CourseLesson.course_id == course_id) \
        .scalar()
    course = Course.query.get(course_id)
    if course is not None:
        course.credits = int(total or 0)
        db.session.commit()

def _owns_classroom(classroom_id: int):
    """
    Return classroom if current user (instructor/admin) owns it; else None.
    """
    c = Classroom.query.get_or_404(classroom_id)
    if current_user.role == "admin":
        return c
    if current_user.role == "instructor" and current_user.status == "approved" and c.instructor_id == current_user.id:
        return c
    return None

def _owns_lesson_or_403(lesson_id: int) -> Lesson:
    lesson = Lesson.query.get_or_404(lesson_id)
    if current_user.role != "instructor" or current_user.status != "approved" or lesson.instructor_id != current_user.id:
        flash('Access denied.', 'danger')
        abort(403)
    return lesson


def _notify_enrollment(student: User, classroom: Classroom):
    """
    Create an in-app notification for a newly enrolled student.
    """
    title = f'Enrolled in "{classroom.name}"'
    msg = (
        f'You have been enrolled in the classroom "{classroom.name}". '
        f'Course ID: {classroom.course_id}.'
    )
    n = Notification(
        user_id=student.id,
        title=title,
        message=msg,
        notification_type="classroom_enrollment",
        related_classroom_id=classroom.id,
        related_course_id=classroom.course_id,
        is_read=False,
    )
    db.session.add(n)

def check_lesson_status_for_publish(course_id):
    """
    Helper function to check if all lessons in a course are approved
    """
    course_lessons = db.session.query(Lesson).join(CourseLesson).filter(
        CourseLesson.course_id == course_id
    ).all()
    
    for lesson in course_lessons:
        if lesson.status in ['pending', 'rejected']:
            return False, lesson
    return True, None




def register_routes(app):
    """
    Register all instructor-related routes
    """
    
    # =====================================================================
    # SEARCH ROUTES
    # =====================================================================
    
    @app.route('/instructor/search')
    @login_required
    def instructor_search():
        """
        Search across classrooms, courses, and lessons for the current instructor
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        query = request.args.get('q', '').strip()
        
        # Initialize empty results
        classrooms = []
        courses = []
        lessons = []
        
        if query:
            # Search classrooms
            classrooms = Classroom.query.filter(
                Classroom.instructor_id == current_user.id,
                Classroom.name.ilike(f'%{query}%')
            ).order_by(Classroom.created_at.desc()).all()
            
            # Search courses
            courses = Course.query.filter(
                Course.instructor_id == current_user.id,
                Course.title.ilike(f'%{query}%')
            ).order_by(Course.created_at.desc()).all()
            
            # Search lessons
            lessons = Lesson.query.filter(
                Lesson.instructor_id == current_user.id,
                Lesson.title.ilike(f'%{query}%')
            ).order_by(Lesson.created_at.desc()).all()
        
        return render_template(
            'instructor/search_results.html',
            query=query,
            classrooms=classrooms,
            courses=courses,
            lessons=lessons,
            total_results=len(classrooms) + len(courses) + len(lessons)
        )

    # =====================================================================
    # COURSE MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route('/instructor/courses')
    @login_required
    def my_courses():
        """
        Display course page of the instructor with three categories: Draft, Published, Archived
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Get courses by status
        draft_courses = Course.query.filter(
            Course.instructor_id == current_user.id,
            Course.status.in_(['draft', 'pending'])
        ).order_by(Course.created_at.desc()).all()
        
        published_courses = Course.query.filter(
            Course.instructor_id == current_user.id,
            Course.status == 'approved'
        ).order_by(Course.published_at.desc()).all()
        
        archived_courses = Course.query.filter(
            Course.instructor_id == current_user.id,
            Course.status == 'archived'
        ).order_by(Course.archived_at.desc()).all()
        
        # Rendering course page
        return render_template('instructor/my_courses.html', 
                             draft_courses=draft_courses,
                             published_courses=published_courses,
                             archived_courses=archived_courses)

    @app.route('/instructor/courses/create', methods=['GET', 'POST'])
    @login_required
    def create_course():
        """
        Allow instructor to create a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            # Obtain form data
            title = request.form.get('title')
            description = request.form.get('description')
            
            # Verify data
            errors = False
            if not title:
                flash('Course title is required.', 'danger')
                errors = True
            
            # If any errors, return to create course page
            if errors:
                return render_template('instructor/create_course.html')
            
            # Create new course as draft with default credit value of 0
            new_course = Course(
                title=title,
                credits=0,  # Default credit value
                description=description,
                instructor_id=current_user.id, 
                status='draft'
            )
            
            # Store the new course into the database
            db.session.add(new_course)
            db.session.commit()
            
            flash(f'Course "{title}" created successfully as draft!', 'success')
            return redirect(url_for('my_courses'))
        
        return render_template('instructor/create_course.html')

    @app.route('/instructor/courses/<int:course_id>')
    @login_required
    def view_course(course_id):
        """
        View details of a course (draft, published, or archived)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id
        ).first_or_404()
        
        return render_template('instructor/course_detail.html', course=course)

    @app.route('/instructor/courses/<int:course_id>/edit', methods=['GET', 'POST'])
    @login_required
    def edit_course(course_id):
        """
        Edit a course (draft, published, or archived)
        Instructors can update title and description for courses in any status
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor
        # Allow editing for draft, approved (published), and archived courses
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status.in_(['draft', 'approved', 'archived'])
        ).first_or_404()
        
        if request.method == 'POST':
            # Obtain form data
            title = request.form.get('title')
            description = request.form.get('description')
            
            # Verify data
            errors = False
            if not title:
                flash('Course title is required.', 'danger')
                errors = True
            
            # If any errors, return to edit course page
            if errors:
                return render_template('instructor/edit_course.html', course=course)
            
            # Update course (keep existing credits value and status)
            course.title = title
            course.description = description
            db.session.commit()
            
            flash(f'Course "{title}" updated successfully!', 'success')
            return redirect(url_for('view_course', course_id=course.id))
        
        return render_template('instructor/edit_course.html', course=course)

    @app.route('/instructor/courses/<int:course_id>/delete', methods=['POST'])
    @login_required
    def delete_course(course_id):
        """
        Delete a draft or pending course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor and is draft or pending
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status.in_(['draft', 'pending'])
        ).first_or_404()
        
        # Delete all related data
        CourseLesson.query.filter_by(course_id=course_id).delete()
        CourseEnrollment.query.filter_by(course_id=course_id).delete()
        
        db.session.delete(course)
        db.session.commit()
        
        flash(f'Course "{course.title}" deleted successfully!', 'success')
        return redirect(url_for('my_courses'))

    @app.route('/instructor/courses/<int:course_id>/publish', methods=['POST'])
    @login_required
    def publish_course(course_id):
        """
        Publish a draft course (requires admin approval)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor and is draft
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status == 'draft'
        ).first_or_404()
        
        # Check if course has any lessons with pending or rejected status
        course_lessons = db.session.query(Lesson).join(CourseLesson).filter(
            CourseLesson.course_id == course_id
        ).all()
        
        for lesson in course_lessons:
            if lesson.status in ['pending', 'rejected']:
                flash(f'Cannot publish course. Lesson "{lesson.title}" is {lesson.status}. Please ensure all lessons are approved before publishing.', 'danger')
                return redirect(url_for('my_courses'))
        
        # Change status to pending for admin approval
        course.status = 'pending'
        db.session.commit()
        
        flash(f'Course "{course.title}" submitted for publication. Waiting for administrator approval.', 'info')
        return redirect(url_for('my_courses'))

    @app.route('/instructor/courses/<int:course_id>/archive', methods=['POST'])
    @login_required
    def archive_course(course_id):
        """
        Archive a published course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor and is approved
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status == 'approved'
        ).first_or_404()
        
        # Archive the course
        course.status = 'archived'
        course.archived_at = datetime.utcnow()
        db.session.commit()
        
        flash(f'Course "{course.title}" archived successfully!', 'success')
        return redirect(url_for('my_courses'))
    
    @app.route('/instructor/courses/<int:course_id>/republish', methods=['POST'])
    @login_required
    def republish_course(course_id):
        # gate
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))

        # must be your archived course
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status == 'archived'
        ).first_or_404()

        # ensure lessons are still OK to be visible
        ok, bad = check_lesson_status_for_publish(course_id)
        if not ok:
            flash(f'Cannot republish. Lesson "{bad.title}" is {bad.status}.', 'danger')
            return redirect(url_for('view_course', course_id=course.id))

        course.status = 'approved'
        course.published_at = datetime.utcnow()
        course.archived_at = None
        db.session.commit()

        flash(f'Course "{course.title}" republished successfully!', 'success')
        return redirect(url_for('my_courses'))

    # =====================================================================
    # COURSE STUDENT MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route('/instructor/courses/<int:course_id>/students')
    @login_required
    def manage_students(course_id):
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Make sure the course belongs to the instructor and is published or archived
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status.in_(['approved', 'archived'])
        ).first_or_404()
        
        # Check all enrollment records and the corresponding students
        enrollments_with_students = db.session.query(CourseEnrollment, User).\
            join(User, CourseEnrollment.student_id == User.id).\
            filter(CourseEnrollment.course_id == course_id).\
            all()
        
        # Total credits = course credit * students number
        total_credits = course.credits * len(enrollments_with_students)
        
        return render_template('instructor/course_students.html', 
                             course=course,
                             enrollments=enrollments_with_students,
                             total_credits=total_credits)

    @app.route('/instructor/courses/<int:course_id>/remove-student/<int:student_id>', methods=['POST'])
    @login_required
    def remove_student(course_id, student_id):
        """
        Remove a student from a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check if the current course exists and belongs to the current instructor
        course_exists = Course.query.filter_by(id=course_id, instructor_id=current_user.id).first()
        if not course_exists:
            flash('Course not found or access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the enrollment of the student
        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=student_id
        ).first()
        
        if enrollment:
            # Delete the enrollment of the student
            db.session.delete(enrollment)
            db.session.commit()
            flash('Student removed from course successfully.', 'success')
        else:
            flash('Student is not enrolled in this course.', 'warning')
        
        return redirect(url_for('manage_students', course_id=course_id))

    @app.route('/instructor/courses/<int:course_id>/grade/<int:student_id>', methods=['POST'])
    @login_required
    def set_course_grade(course_id, student_id):
        # gate
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))

        course = Course.query.filter_by(id=course_id, instructor_id=current_user.id).first_or_404()

        enr = CourseEnrollment.query.filter_by(course_id=course.id, student_id=student_id).first_or_404()

        grade = _parse_grade(request.form.get('grade'))
        if grade is None:
            # Support JSON clients too
            j = request.get_json(silent=True) or {}
            grade = _parse_grade(j.get('grade'))

        if grade is None:
            # HTML fallback
            if request.content_type and 'json' in request.content_type:
                return jsonify({'ok': False, 'error': 'Grade must be an integer 0–100.'}), 400
            flash('Grade must be an integer between 0 and 100.', 'danger')
            return redirect(url_for('manage_students', course_id=course.id))

        enr.grade = grade
        db.session.commit()

        # JSON for AJAX; redirect for normal form
        if request.content_type and 'json' in request.content_type:
            return jsonify({'ok': True, 'grade': grade})
        flash('Grade updated.', 'success')
        return redirect(url_for('manage_students', course_id=course.id))

    # =====================================================================
    # COURSE LESSON MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route('/instructor/courses/<int:course_id>/lessons')
    @login_required
    def instructor_course_lessons(course_id):
        """
        Display all lessons of a course and manage lesson assignments
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id
        ).first_or_404()
        
        # Find out all lessons assigned to this course
        lessons = db.session.query(Lesson).join(CourseLesson).filter(
            CourseLesson.course_id == course_id
        ).order_by(Lesson.order).all()
        
        # Find all approved lessons created by this instructor that are not yet assigned to this course
        assigned_lesson_ids = [lesson.id for lesson in lessons]
        available_lessons = Lesson.query.filter(
            Lesson.instructor_id == current_user.id,
            Lesson.status == 'approved',
            ~Lesson.id.in_(assigned_lesson_ids) if assigned_lesson_ids else True
        ).order_by(Lesson.title).all()
        
        return render_template('instructor/instructor_course_lessons.html', 
                             course=course, 
                             lessons=lessons,
                             available_lessons=available_lessons,
                             now=datetime.now())

    @app.route('/instructor/courses/<int:course_id>/lessons/add/<int:lesson_id>', methods=['POST'])
    @login_required
    def add_lesson_to_course(course_id, lesson_id):
        """
        Add a lesson to a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course belongs to the instructor
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id
        ).first_or_404()
        
        # Check the lesson belongs to the instructor and is approved
        lesson = Lesson.query.filter(
            Lesson.id == lesson_id,
            Lesson.instructor_id == current_user.id,
            Lesson.status == 'approved'
        ).first_or_404()
        
        # Check if lesson is already assigned to this course
        existing_assignment = CourseLesson.query.filter_by(
            course_id=course_id, lesson_id=lesson_id
        ).first()
        
        if existing_assignment:
            flash('This lesson is already assigned to this course.', 'warning')
        else:
            # Add lesson to course
            course_lesson = CourseLesson(course_id=course_id, lesson_id=lesson_id)
            db.session.add(course_lesson)
            db.session.commit()
            recompute_course_credits(course_id)
            flash(f'Lesson "{lesson.title}" has been added to the course.', 'success')
        
        return redirect(url_for('instructor_course_lessons', course_id=course_id))

    @app.route('/instructor/courses/<int:course_id>/lessons/remove/<int:lesson_id>', methods=['POST'])
    @login_required
    def remove_lesson_from_course(course_id, lesson_id):
        """
        Remove a lesson from a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course belongs to the instructor
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id
        ).first_or_404()
        
        # Find and remove the lesson assignment
        course_lesson = CourseLesson.query.filter_by(
            course_id=course_id, lesson_id=lesson_id
        ).first()
        
        if course_lesson:
            lesson = Lesson.query.get(lesson_id)
            db.session.delete(course_lesson)
            db.session.commit()
            recompute_course_credits(course_id)
            flash(f'Lesson "{lesson.title}" has been removed from the course.', 'info')
        else:
            flash('This lesson is not assigned to this course.', 'warning')
        
        return redirect(url_for('instructor_course_lessons', course_id=course_id))

    # =====================================================================
    # LESSON MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route('/instructor/lessons')
    @login_required
    def my_lessons():
        """
        Display all lessons created by the instructor
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Display all lessons created by the instructor
        lessons = Lesson.query.filter_by(instructor_id=current_user.id).order_by(Lesson.created_at.desc()).all()
        
        return render_template('instructor/my_lessons.html', lessons=lessons)

    @app.route('/instructor/lessons/<int:lesson_id>')
    @login_required
    def instructor_view_lesson(lesson_id):
        """
        View lesson details (instructor_view_lesson.html)
        Shows lesson overview with submission counts
        """
        lesson = Lesson.query.get_or_404(lesson_id)

        # Gate: only instructor who owns it
        if current_user.role != 'instructor' or lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))

        # Load quiz submissions
        quiz_submissions = []
        if lesson.quiz:
            quiz_submissions = (
                db.session.query(QuizSubmission, User)
                .join(User, QuizSubmission.student_id == User.id)
                .filter(QuizSubmission.quiz_id == lesson.quiz.id)
                .order_by(QuizSubmission.submitted_at.desc())
                .all()
            )
        
        # Load assignment submissions
        assignment_submissions = []
        if lesson.assignments:
            assignment_ids = [a.id for a in lesson.assignments]
            assignment_submissions = (
                db.session.query(AssignmentSubmission, User)
                .join(User, AssignmentSubmission.student_id == User.id)
                .filter(AssignmentSubmission.assignment_id.in_(assignment_ids))
                .order_by(AssignmentSubmission.submitted_at.desc())
                .all()
            )

        return render_template(
            'instructor/instructor_view_lesson.html',
            lesson=lesson,
            quiz_submissions=quiz_submissions,
            assignment_submissions=assignment_submissions,
            now=datetime.now(),
            is_preview=False
        )

    @app.route('/instructor/lessons/<int:lesson_id>/preview')
    @login_required
    def preview_pending_lesson(lesson_id):
        """
        Preview the pending lesson
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        return render_template('instructor/instructor_view_lesson.html', 
                            lesson=lesson, 
                            quiz_submissions=[],
                            assignment_submissions=[],
                            now=datetime.now(), 
                            is_preview=True)

    @app.route('/instructor/lessons/create', methods=['GET', 'POST'])
    @login_required
    def create_lesson():
        """
        Create a new lesson
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            # Get form data
            title = request.form.get('title')
            description = request.form.get('description')
            order = request.form.get('order', 0)
            deadline_str = request.form.get('deadline')
            has_text = request.form.get('has_text') == 'on'
            has_video = request.form.get('has_video') == 'on'
            has_file = request.form.get('has_file') == 'on'
            has_quiz = request.form.get('has_quiz') == 'on'
            # assignments are managed separately now (not part of lesson creation form)
            content = request.form.get('content', '').strip() if has_text else None
            video_url = request.form.get('video_url', '').strip() if has_video else None
            quiz_title = request.form.get('quiz_title', '').strip() if has_quiz else None
            quiz_description = request.form.get('quiz_description', '').strip() if has_quiz else None
            
            # Verify data
            errors = False
            if not title:
                flash('Lesson title is required.', 'danger')
                errors = True
            
            if not description:
                flash('Lesson description is required.', 'danger')
                errors = True
            
            if not (has_text or has_video or has_file or has_quiz):
                flash('Please select at least one content type for the lesson.', 'danger')
                errors = True
            
            # Validate content fields if selected
            if has_text and not content:
                flash('Text content is required when text content is selected.', 'danger')
                errors = True
            
            if has_video and not video_url:
                flash('Video URL is required when video content is selected.', 'danger')
                errors = True
            
            if has_quiz and not quiz_title:
                flash('Quiz title is required when quiz is selected.', 'danger')
                errors = True
            
            if has_quiz and not quiz_description:
                flash('Quiz description is required when quiz is selected.', 'danger')
                errors = True

            credits_raw = request.form.get('credits')
            credits = _parse_credits(credits_raw, min_value=1, max_value=6)
            if credits is None:
                flash('Credits must be an integer between 1 and 6.', 'danger')
                errors = True

            # Handle file uploading
            file_path = None
            if has_file:
                # Check if file was uploaded
                if 'file' not in request.files:
                    flash('File is required when file content is selected.', 'danger')
                    errors = True
                else:
                    file = request.files['file']
                    if not file or not file.filename:
                        flash('File is required when file content is selected.', 'danger')
                        errors = True
                    else:
                        file_path = save_uploaded_file(file)
                        if not file_path:
                            flash('Invalid file type. Allowed types: PDF, DOC, PPT, images.', 'danger')
                            errors = True
            
            if errors:
                # Preserve form data when validation fails
                form_data = {
                    'title': title,
                    'description': description,
                    'order': order,
                    'deadline': deadline_str,
                    'has_text': has_text,
                    'has_video': has_video,
                    'has_file': has_file,
                    'has_quiz': has_quiz,
                    'content': content,
                    'video_url': video_url,
                    'quiz_title': quiz_title,
                    'quiz_description': quiz_description,
                    'credits' : credits_raw
                }
                return render_template('instructor/create_lesson_standalone.html', **form_data)
            
            # Create new lesson
            new_lesson = Lesson(
                title=title,
                description=description,
                content=content,
                video_url=video_url,
                file_path=file_path, 
                order=int(order),
                deadline=parse_deadline_with_timezone(deadline_str),
                instructor_id=current_user.id,
                status='pending',
                credits=credits,
                is_readonly=request.form.get('is_readonly') == 'on'
            )
            db.session.add(new_lesson)
            db.session.flush()
            
            # Create quiz if needed
            if has_quiz:
                quiz = Quiz(title=quiz_title or f"Quiz for {title}", 
                            description=quiz_description, 
                            lesson_id=new_lesson.id)
                db.session.add(quiz)
            
            db.session.commit()
            
            # If quiz was created, redirect to manage quiz questions
            if has_quiz and new_lesson.quiz:
                flash(f'Lesson "{title}" created successfully! Now you can add quiz questions.', 'info')
                return redirect(url_for('manage_quiz', lesson_id=new_lesson.id))
            else:
                flash(f'Lesson "{title}" created successfully! Waiting for administrator approval.', 'info')
                return redirect(url_for('my_lessons'))
        
        return render_template('instructor/create_lesson_standalone.html')

    @app.route('/instructor/lessons/<int:lesson_id>/toggle_readonly', methods=['POST'])
    @login_required
    def toggle_lesson_readonly(lesson_id):
        """
        Toggle lesson readonly mode without changing lesson status
        """
        lesson = _owns_lesson_or_403(lesson_id)
        
        # Toggle readonly status
        lesson.is_readonly = not lesson.is_readonly
        
        # Don't change lesson status - this is just a mode toggle
        db.session.commit()
        
        status_text = "enabled" if lesson.is_readonly else "disabled"
        flash(f'Read-only mode {status_text} for lesson "{lesson.title}".', 'success')
        
        return redirect(url_for('instructor_view_lesson', lesson_id=lesson.id))

    @app.route('/instructor/lessons/<int:lesson_id>/edit', methods=['GET', 'POST'])
    @login_required
    def edit_lesson(lesson_id):
        """
        Edit a lesson (supports Text, Video, File, Quiz, Assignment)
        """
        # Access control
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))

        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))

        if request.method == 'POST':
            # -------------------- Read flags --------------------
            has_text       = request.form.get('has_text') == 'on'
            has_video      = request.form.get('has_video') == 'on'
            has_file       = request.form.get('has_file') == 'on'
            has_quiz       = request.form.get('has_quiz') == 'on'
            # assignments handled separately

            # -------------------- Read fields -------------------
            title        = (request.form.get('title') or '').strip()
            description  = (request.form.get('description') or '').strip()
            order_raw    = request.form.get('order', 0)
            deadline_str = request.form.get('deadline')

            content         = (request.form.get('content') or '').strip() if has_text else None
            video_url       = (request.form.get('video_url') or '').strip() if has_video else None
            quiz_title      = (request.form.get('quiz_title') or '').strip() if has_quiz else None
            quiz_description= (request.form.get('quiz_description') or '').strip() if has_quiz else None

            # no assignment meta in lesson form

            # -------------------- Validate ----------------------
            errors = False
            if not title:
                flash('Lesson title is required.', 'danger'); errors = True
            if not description:
                flash('Lesson description is required.', 'danger'); errors = True

            # Include assignment in the at-least-one check
            if not (has_text or has_video or has_file or has_quiz):
                flash('Please select at least one content type for the lesson.', 'danger'); errors = True

            if has_text and not content:
                flash('Text content is required when text content is selected.', 'danger'); errors = True
            if has_video and not video_url:
                flash('Video URL is required when video content is selected.', 'danger'); errors = True
            if has_quiz and (not quiz_title or not quiz_description):
                flash('Quiz title and description are required when quiz is selected.', 'danger'); errors = True

            credits_raw = request.form.get('credits')
            credits = _parse_credits(credits_raw, min_value=1, max_value=6)
            if credits is None:
                flash('Credits must be an integer between 1 and 6.', 'danger'); errors = True

            # File handling (keep old file if none uploaded)
            file_path = lesson.file_path
            if has_file:
                if 'file' not in request.files:
                    if not file_path:
                        flash('File is required when file content is selected.', 'danger'); errors = True
                else:
                    up = request.files['file']
                    if up and up.filename:
                        file_path = save_uploaded_file(up)
                        if not file_path:
                            flash('Invalid file type. Allowed types: PDF, DOC, PPT, images.', 'danger'); errors = True
                    else:
                        if not file_path:
                            flash('File is required when file content is selected.', 'danger'); errors = True

            if errors:
                # Re-render with current values so the user doesn't lose inputs
                return render_template(
                    'instructor/create_lesson_standalone.html',
                    lesson=lesson,
                    title=title,
                    description=description,
                    order=order_raw,
                    deadline=deadline_str,
                    has_text=has_text,
                    has_video=has_video,
                    has_file=has_file,
                    has_quiz=has_quiz,
                    content=content,
                    video_url=video_url,
                    quiz_title=quiz_title,
                    quiz_description=quiz_description,
                    credits=credits_raw
                )

            # -------------------- Persist lesson ----------------
            lesson.title = title
            lesson.description = description
            lesson.order = int(order_raw or 0)
            # is_readonly is now managed via toggle_lesson_readonly route
            lesson.deadline = parse_deadline_with_timezone(deadline_str)
            lesson.status = 'pending'
            lesson.credits = credits

            # content fields
            lesson.content   = content if has_text else None
            lesson.video_url = video_url if has_video else None
            lesson.file_path = file_path if has_file else None

            # -------------------- Quiz --------------------------
            quiz_was_created = False
            if has_quiz:
                if lesson.quiz:
                    lesson.quiz.title = quiz_title or f"Quiz for {title}"
                    lesson.quiz.description = quiz_description
                else:
                    db.session.add(Quiz(
                        title=quiz_title or f"Quiz for {title}",
                        description=quiz_description,
                        lesson_id=lesson.id
                    ))
                    quiz_was_created = True
            else:
                if lesson.quiz:
                    # Clean up dependent rows first to satisfy FKs
                    for q in list(lesson.quiz.questions):
                        QuizAnswer.query.filter_by(question_id=q.id).delete()
                    QuizSubmission.query.filter_by(quiz_id=lesson.quiz.id).delete()
                    db.session.delete(lesson.quiz)

            # assignments are managed in dedicated pages; nothing to do here

            db.session.commit()

            # Recompute affected course credits if you use course<->lesson mapping
            affected_course_ids = [
                cid for (cid,) in db.session.query(CourseLesson.course_id)
                    .filter_by(lesson_id=lesson.id).all()
            ]
            for cid in set(affected_course_ids):
                recompute_course_credits(cid)

            if has_quiz and quiz_was_created:
                flash('Lesson updated successfully! Now you can add quiz questions.', 'info')
                return redirect(url_for('manage_quiz', lesson_id=lesson.id))

            flash('Lesson updated successfully! Waiting for administrator approval.', 'info')
            return redirect(url_for('my_lessons'))

        # -------------------- GET: prefill form ----------------
        lesson_deadline_display = None
        if lesson.deadline:
            kl_tz = pytz.timezone('Asia/Kuala_Lumpur')
            lesson_deadline_display = lesson.deadline.astimezone(kl_tz).strftime('%Y-%m-%dT%H:%M')

        return render_template(
            'instructor/create_lesson_standalone.html',
            lesson=lesson,
            lesson_deadline_display=lesson_deadline_display,
            # Prefill toggles from existing data
            has_text=bool(lesson.content),
            has_video=bool(lesson.video_url),
            has_file=bool(lesson.file_path),
            has_quiz=bool(lesson.quiz),
            # assignment creation/management moved to dedicated pages
        )

    @app.route('/instructor/lessons/<int:lesson_id>/delete', methods=['POST'])
    @login_required
    def delete_lesson_standalone(lesson_id):
        """
        Delete a lesson
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Delete all related data
        if lesson.quiz:
            QuizAnswer.query.filter(QuizAnswer.submission_id.in_(
                db.session.query(QuizSubmission.id).filter_by(quiz_id=lesson.quiz.id)
            )).delete(synchronize_session=False)
            
            QuizSubmission.query.filter_by(quiz_id=lesson.quiz.id).delete(synchronize_session=False)
            
            QuizOption.query.filter(QuizOption.question_id.in_(
                db.session.query(QuizQuestion.id).filter_by(quiz_id=lesson.quiz.id)
            )).delete(synchronize_session=False)
            
            QuizQuestion.query.filter_by(quiz_id=lesson.quiz.id).delete(synchronize_session=False)
            
            db.session.delete(lesson.quiz)
        
        # Delete assignment submissions
        if lesson.assignment:
            AssignmentSubmission.query.filter_by(assignment_id=lesson.assignment.id).delete(synchronize_session=False)
        
        affected_course_ids = [
            cid for (cid,) in db.session.query(CourseLesson.course_id)
                .filter_by(lesson_id=lesson_id).all()
        ]

        # Remove lesson from all courses
        CourseLesson.query.filter_by(lesson_id=lesson_id).delete()
        
        db.session.delete(lesson)
        db.session.commit()

        for cid in set(affected_course_ids):
            recompute_course_credits(cid)
        
        flash('Lesson deleted successfully!', 'success')
        return redirect(url_for('my_lessons'))
    
    # =====================================================================
    # Assignment Management ROUTES (Unified View)
    # =====================================================================

    @app.route('/instructor/lessons/<int:lesson_id>/assignments', methods=['GET', 'POST'])
    @login_required
    def list_or_create_assignments(lesson_id):
        lesson = _owns_lesson_or_403(lesson_id)

        if request.method == 'POST':
            # Create a new assignment for this lesson
            instructional_notes = (request.form.get('instructional_notes') or '').strip()
            allow_file = request.form.get('allow_file') == 'on'
            is_published = request.form.get('is_published') == 'on'
            
            a = Assignment(
                lesson_id=lesson.id, 
                description=instructional_notes,  # Use instructional_notes as description
                instructional_notes=instructional_notes,
                allow_file=allow_file,
                is_published=is_published
            )
            # Assignment creation doesn't require lesson approval
            db.session.add(a)
            db.session.commit()
            
            # Handle reading list file upload
            if 'reading_list_file' in request.files:
                file = request.files['reading_list_file']
                if file and file.filename and file.filename != '':
                    if file and _allowed_file(file.filename):
                        filename = _secure_filename(file.filename)
                        file_path = os.path.join(current_app.config['UPLOAD_FOLDER'], filename)
                        file.save(file_path)
                        
                        # Create resource entry for reading list
                        resource = AssignmentResource(
                            assignment_id=a.id,
                            resource_type='file',
                            title='Reading List',
                            file_path=filename,
                            sort_order=0
                        )
                        db.session.add(resource)
                        db.session.commit()
            
            # Handle marker rubric file upload
            if 'marker_rubric' in request.files:
                marker_rubric_file = request.files['marker_rubric']
                if marker_rubric_file and marker_rubric_file.filename:
                    rubric_path = save_uploaded_file(marker_rubric_file, subfolder="rubrics")
                    if rubric_path:
                        a.marker_rubric_path = rubric_path
                        flash('Marker rubric uploaded successfully.', 'success')
                    else:
                        flash('Invalid marker rubric file type.', 'danger')
            
            # Commit all changes including marker rubric
            db.session.commit()
            flash('Assignment created.', 'success')
            return redirect(url_for('list_or_create_assignments', lesson_id=lesson.id))

        assignments = getattr(lesson, 'assignments', [])
        return render_template(
            'instructor/manage_assignments.html',
            lesson=lesson,
            assignments=assignments,
            now=datetime.now()
        )

    @app.route('/instructor/assignments/<int:assignment_id>', methods=['GET', 'POST'])
    @login_required
    def edit_assignment(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = _owns_lesson_or_403(a.lesson_id)

        if request.method == 'POST':
            instructional_notes = (request.form.get('instructional_notes') or '').strip()
            a.description = instructional_notes  # Use instructional_notes as description
            a.instructional_notes = instructional_notes
            a.allow_file = request.form.get('allow_file') == 'on'
            if 'is_published' in request.form:
                a.is_published = request.form.get('is_published') == 'on'
            
            # Note: Marker rubric upload is only available during assignment creation
            # To replace marker rubric, delete and recreate the assignment
            
            # Assignment editing doesn't require lesson approval
            db.session.commit()
            flash('Assignment updated.', 'success')
            return redirect(url_for('edit_assignment', assignment_id=a.id))

        resources = getattr(a, 'resources', [])
        questions = (
            AssignmentQuestion.query
            .filter_by(assignment_id=a.id)
            .order_by(AssignmentQuestion.order.asc(), AssignmentQuestion.id.asc())
            .all()
        )
        return render_template(
            'instructor/manage_assignment.html',
            lesson=lesson,
            assignment=a,
            resources=resources,
            questions=questions,
            now=datetime.now()
        )

    @app.route('/instructor/assignments/<int:assignment_id>/questions', methods=['GET', 'POST'])
    @login_required
    def manage_assignment_questions(assignment_id):
        """Manage questions for an assignment"""
        a = Assignment.query.get_or_404(assignment_id)
        lesson = _owns_lesson_or_403(a.lesson_id)

        if request.method == 'POST':
            action = request.form.get('action')
            
            if action == 'add_question':
                question_type = request.form.get('question_type')
                prompt = request.form.get('prompt', '').strip()
                max_points = float(request.form.get('max_points', 5.0))
                model_answer = request.form.get('model_answer', '').strip() if question_type == 'free_text' else ''
                
                if not prompt:
                    flash('Question prompt is required.', 'danger')
                else:
                    # Get next order number
                    max_order = db.session.query(func.max(AssignmentQuestion.order)).filter_by(assignment_id=a.id).scalar() or 0
                    
                    question = AssignmentQuestion(
                        assignment_id=a.id,
                        prompt=prompt,
                        max_points=max_points,
                        model_answer=model_answer,
                        question_type=question_type,
                        order=max_order + 1
                    )
                    db.session.add(question)
                    db.session.flush()  # Get the question ID
                    
                    # Add options for MCQ and True/False
                    if question_type in ['multiple_choice', 'true_false']:
                        option_texts = request.form.getlist('option_text[]')
                        correct_options = request.form.getlist('correct_option[]')
                        
                        for i, option_text in enumerate(option_texts):
                            if option_text.strip():  # Only add non-empty options
                                option = AssignmentOption(
                                    question_id=question.id,
                                    option_text=option_text.strip(),
                                    is_correct=(str(i) in correct_options),
                                    sort_order=i
                                )
                                db.session.add(option)
                    
                    # Assignment question management doesn't require lesson approval
                    db.session.commit()
                    flash('Question added successfully.', 'success')
            
            elif action == 'delete_question':
                question_id = request.form.get('question_id')
                question = AssignmentQuestion.query.filter_by(id=question_id, assignment_id=a.id).first()
                if question:
                    db.session.delete(question)
                    # Assignment question deletion doesn't require lesson approval
                    db.session.commit()
                    flash('Question deleted successfully.', 'success')
            
            return redirect(url_for('manage_assignment_questions', assignment_id=a.id))

        # Get all questions for this assignment
        questions = (
            AssignmentQuestion.query
            .filter_by(assignment_id=a.id)
            .options(selectinload(AssignmentQuestion.options))
            .order_by(AssignmentQuestion.order.asc())
            .all()
        )

        return render_template(
            'instructor/manage_assignment_questions.html',
            lesson=lesson,
            assignment=a,
            questions=questions
        )

    @app.route('/instructor/assignments/<int:assignment_id>/questions/<int:question_id>/edit', methods=['GET', 'POST'])
    @login_required
    def edit_assignment_question(assignment_id, question_id):
        """Edit a specific assignment question"""
        a = Assignment.query.get_or_404(assignment_id)
        lesson = _owns_lesson_or_403(a.lesson_id)
        question = AssignmentQuestion.query.filter_by(id=question_id, assignment_id=a.id).first_or_404()

        if request.method == 'POST':
            question.prompt = request.form.get('prompt', '').strip()
            question.max_points = float(request.form.get('max_points', 5.0))
            if question.question_type == 'free_text':
                question.model_answer = request.form.get('model_answer', '').strip()
            
            # Update options for MCQ and True/False
            if question.question_type in ['multiple_choice', 'true_false']:
                # Delete existing options
                AssignmentOption.query.filter_by(question_id=question.id).delete()
                
                option_texts = request.form.getlist('option_text[]')
                correct_options = request.form.getlist('correct_option[]')
                
                for i, option_text in enumerate(option_texts):
                    if option_text.strip():  # Only add non-empty options
                        option = AssignmentOption(
                            question_id=question.id,
                            option_text=option_text.strip(),
                            is_correct=(str(i) in correct_options),
                            sort_order=i
                        )
                        db.session.add(option)
            
            # Assignment question editing doesn't require lesson approval
            db.session.commit()
            flash('Question updated successfully.', 'success')
            return redirect(url_for('manage_assignment_questions', assignment_id=a.id))

        # Load options for MCQ and True/False
        options = AssignmentOption.query.filter_by(question_id=question.id).order_by(AssignmentOption.sort_order).all()
        
        return render_template(
            'instructor/edit_assignment_question.html',
            lesson=lesson,
            assignment=a,
            question=question,
            options=options
        )

    @app.post('/instructor/assignments/<int:assignment_id>/delete')
    @login_required
    def delete_assignment(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = _owns_lesson_or_403(a.lesson_id)
        db.session.delete(a)
        # Assignment deletion doesn't require lesson approval
        db.session.commit()
        flash('Assignment deleted.', 'info')
        return redirect(url_for('list_or_create_assignments', lesson_id=lesson.id))

    @app.route('/instructor/lessons/<int:lesson_id>/assignment', methods=['GET'])
    @login_required
    def manage_assignment(lesson_id):
        # Backward-compat: redirect to list view
        _ = _owns_lesson_or_403(lesson_id)
        return redirect(url_for('list_or_create_assignments', lesson_id=lesson_id))
    
    @app.post('/instructor/assignments/<int:assignment_id>/publish')
    @login_required
    def publish_assignment(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = a.lesson
        _ = _owns_lesson_or_403(lesson.id)

        a.is_published = True
        # Assignment publishing doesn't require lesson approval
        db.session.commit()
        flash('Assignment published.', 'success')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))

    @app.post('/instructor/assignments/<int:assignment_id>/unpublish')
    @login_required
    def unpublish_assignment(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = a.lesson
        _ = _owns_lesson_or_403(lesson.id)

        a.is_published = False
        db.session.commit()
        flash('Assignment unpublished.', 'info')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))
    
    @app.post('/instructor/assignments/<int:assignment_id>/questions')
    @login_required
    def add_assignment_question(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = a.lesson
        _ = _owns_lesson_or_403(lesson.id)

        qtype = (request.form.get('question_type') or 'free_text').strip()
        prompt = (request.form.get('prompt') or '').strip()
        max_points = float(request.form.get('max_points') or 5.0)
        order = int(request.form.get('order') or 0)

        if not prompt:
            flash('Prompt is required.', 'danger')
            return redirect(url_for('manage_assignment', lesson_id=lesson.id))

        q = AssignmentQuestion(
            assignment_id=a.id, prompt=prompt, max_points=max_points,
            question_type=qtype, order=order
        )
        db.session.add(q); db.session.flush()

        # For MCQ/TF, create options
        if qtype in ('multiple_choice', 'true_false'):
            opt_texts = request.form.getlist('option_text[]')
            correct_idxs = set(request.form.getlist('correct_option[]'))  # indices as strings
            if qtype == 'true_false' and not opt_texts:
                opt_texts = ['True', 'False']
            for i, t in enumerate(opt_texts):
                t = (t or '').strip()
                if not t: continue
                db.session.add(AssignmentOption(
                    question_id=q.id,
                    option_text=t,
                    is_correct=(str(i) in correct_idxs)
                ))

        # Assignment question addition doesn't require lesson approval
        db.session.commit()
        flash('Assignment question added.', 'success')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))
    

    @app.post('/instructor/assignment-questions/<int:question_id>/update')
    @login_required
    def update_assignment_question(question_id):
        q = AssignmentQuestion.query.get_or_404(question_id)
        lesson = q.assignment.lesson
        _ = _owns_lesson_or_403(lesson.id)

        q.prompt = (request.form.get('prompt') or '').strip()
        q.max_points = float(request.form.get('max_points') or q.max_points or 5.0)
        q.order = int(request.form.get('order') or q.order or 0)

        new_type = (request.form.get('question_type') or q.question_type).strip()
        # If type changes or options provided, replace options
        if new_type != q.question_type or 'option_text[]' in request.form:
            q.question_type = new_type
            # delete old
            for opt in list(q.options):
                db.session.delete(opt)
            # add new (MCQ/TF)
            if new_type in ('multiple_choice', 'true_false'):
                opt_texts = request.form.getlist('option_text[]')
                correct_idxs = set(request.form.getlist('correct_option[]'))
                if new_type == 'true_false' and not opt_texts:
                    opt_texts = ['True', 'False']
                for i, t in enumerate(opt_texts):
                    t = (t or '').strip()
                    if not t: continue
                    db.session.add(AssignmentOption(
                        question_id=q.id,
                        option_text=t,
                        is_correct=(str(i) in correct_idxs)
                    ))

        # Assignment question update doesn't require lesson approval
        db.session.commit()
        flash('Assignment question updated.', 'success')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))
    

    @app.post('/instructor/assignment-questions/<int:question_id>/delete')
    @login_required
    def delete_assignment_question(question_id):
        q = AssignmentQuestion.query.get_or_404(question_id)
        lesson = q.assignment.lesson
        _ = _owns_lesson_or_403(lesson.id)

        db.session.delete(q)
        # Assignment question deletion doesn't require lesson approval
        db.session.commit()
        flash('Assignment question deleted.', 'info')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))


    @app.post('/instructor/assignments/<int:assignment_id>/resources')
    @login_required
    def add_assignment_resource(assignment_id):
        a = Assignment.query.get_or_404(assignment_id)
        lesson = a.lesson
        _ = _owns_lesson_or_403(lesson.id)

        rtype = (request.form.get('resource_type') or 'note').strip()  # note|link|file
        title = (request.form.get('title') or '').strip()
        body = (request.form.get('body') or '').strip() if rtype == 'note' else None
        url  = (request.form.get('url') or '').strip()  if rtype == 'link' else None
        sort = int(request.form.get('sort_order') or 0)
        visible = request.form.get('is_visible') == 'on'

        file_path = None
        if rtype == 'file' and 'file' in request.files:
            up = request.files['file']
            if up and up.filename:
                file_path = save_uploaded_file(up, subfolder="resources")
                if not file_path:
                    flash('Invalid file type for resource.', 'danger')
                    return redirect(url_for('manage_assignment', lesson_id=lesson.id))

        res = AssignmentResource(
            assignment_id=a.id,
            resource_type=rtype,
            title=title,
            body=body,
            url=url,
            file_path=file_path,
            sort_order=sort,
            is_visible=visible
        )
        # Assignment resource addition doesn't require lesson approval
        db.session.add(res); db.session.commit()
        flash('Resource added.', 'success')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))


    @app.post('/instructor/resources/<int:resource_id>/update')
    @login_required
    def update_assignment_resource(resource_id):
        r = AssignmentResource.query.get_or_404(resource_id)
        lesson = r.assignment.lesson
        _ = _owns_lesson_or_403(lesson.id)

        r.title = (request.form.get('title') or '').strip()
        r.sort_order = int(request.form.get('sort_order') or r.sort_order or 0)
        r.is_visible = request.form.get('is_visible') == 'on'

        if r.resource_type == 'note':
            r.body = (request.form.get('body') or '').strip()
        elif r.resource_type == 'link':
            r.url = (request.form.get('url') or '').strip()
        elif r.resource_type == 'file' and 'file' in request.files:
            up = request.files['file']
            if up and up.filename:
                new_path = save_uploaded_file(up, subfolder="resources")
                if not new_path:
                    flash('Invalid file type for resource.', 'danger')
                    return redirect(url_for('manage_assignment', lesson_id=lesson.id))
                r.file_path = new_path

        # Assignment resource update doesn't require lesson approval
        db.session.commit()
        flash('Resource updated.', 'success')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))


    @app.post('/instructor/resources/<int:resource_id>/delete')
    @login_required
    def delete_assignment_resource(resource_id):
        r = AssignmentResource.query.get_or_404(resource_id)
        lesson = r.assignment.lesson
        _ = _owns_lesson_or_403(lesson.id)

        db.session.delete(r)
        # Assignment resource deletion doesn't require lesson approval
        db.session.commit()
        flash('Resource deleted.', 'info')
        return redirect(url_for('manage_assignment', lesson_id=lesson.id))





    # =====================================================================
    # SUBMISSIONS VIEWING ROUTES (Unified View)
    # =====================================================================
    
    @app.route('/instructor/lessons/<int:lesson_id>/submissions')
    @login_required
    def instructor_view_all_submissions(lesson_id):
        """
        View all quiz and assignment submissions for a lesson in one unified page (view_submissions.html)
        Shows all submissions from all students with grade buttons
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if current user is the instructor of this lesson
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Load quiz submissions
        quiz_submissions = []
        if lesson.quiz:
            quiz_submissions = (
                db.session.query(QuizSubmission, User)
                .join(User, QuizSubmission.student_id == User.id)
                .filter(QuizSubmission.quiz_id == lesson.quiz.id)
                .order_by(QuizSubmission.submitted_at.desc())
                .all()
            )
        
        # Load assignment submissions
        assignment_submissions = []
        if lesson.assignments:
            assignment_ids = [a.id for a in lesson.assignments]
            assignment_submissions = (
                db.session.query(AssignmentSubmission, User)
                .join(User, AssignmentSubmission.student_id == User.id)
                .filter(AssignmentSubmission.assignment_id.in_(assignment_ids))
                .order_by(AssignmentSubmission.submitted_at.desc())
                .all()
            )
        
        return render_template(
            'instructor/view_submissions.html',
            lesson=lesson,
            quiz_submissions=quiz_submissions,
            assignment_submissions=assignment_submissions,
            now=datetime.now()
        )

    @app.route('/instructor/lessons/<int:lesson_id>/assignment-submissions')
    @login_required
    def instructor_view_assignment_submissions(lesson_id):
        """
        View only assignment submissions for a lesson
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if current user is the instructor of this lesson
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Load only assignment submissions
        assignment_submissions = []
        if lesson.assignments:
            assignment_ids = [a.id for a in lesson.assignments]
            assignment_submissions = (
                db.session.query(AssignmentSubmission, User)
                .join(User, AssignmentSubmission.student_id == User.id)
                .filter(AssignmentSubmission.assignment_id.in_(assignment_ids))
                .order_by(AssignmentSubmission.submitted_at.desc())
                .all()
            )
        
        return render_template(
            'instructor/view_submissions.html',
            lesson=lesson,
            quiz_submissions=[],  # Empty quiz submissions
            assignment_submissions=assignment_submissions,
            now=datetime.now()
        )

    # =====================================================================
    # QUIZ GRADING ROUTES
    # =====================================================================
    
    @app.route('/instructor/quiz-submission/<int:submission_id>')
    @login_required
    def instructor_view_quiz_submission(submission_id):
        """
        View and grade a quiz submission (view_quiz_submission.html / grade_quiz.html)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        submission = QuizSubmission.query.get_or_404(submission_id)
        
        # Check if current user is the instructor of this lesson
        if submission.lesson.instructor_id != current_user.id:
            flash('You do not have permission to view this submission.', 'danger')
            return redirect(url_for('home'))
        
        lesson = submission.lesson
        
        return render_template(
            'instructor/view_quiz_submission.html',
            submission=submission,
            lesson=lesson,
            now=datetime.now()
        )

    @app.route('/instructor/grade-quiz/<int:submission_id>', methods=['GET', 'POST'])
    @login_required
    def grade_quiz_submission(submission_id):
        """
        Grade a quiz submission (uses existing template)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        submission = QuizSubmission.query.get_or_404(submission_id)
        lesson = submission.lesson
        
        # Check if current user is the instructor of this lesson
        if lesson.instructor_id != current_user.id:
            flash('You do not have permission to view this submission.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            try:
                # Get form data
                total_points = float(request.form.get('total_points', 0))
                max_points = float(request.form.get('max_points', 100))
                feedback = request.form.get('feedback', '').strip()
                
                # Validate points
                if max_points <= 0:
                    flash('Maximum points must be greater than 0.', 'danger')
                    return redirect(url_for('grade_quiz_submission', submission_id=submission_id))
                
                if total_points < 0:
                    flash('Points earned cannot be negative.', 'danger')
                    return redirect(url_for('grade_quiz_submission', submission_id=submission_id))
                
                # Calculate percentage and pass/fail
                percent = (total_points / max_points * 100) if max_points > 0 else 0
                passed = percent >= 50
                
                # Check if grade already exists
                grade = Grade.query.filter_by(quiz_submission_id=submission.id).first()
                
                if grade:
                    # Update existing grade
                    grade.total_points = total_points
                    grade.max_points = max_points
                    grade.percent = percent
                    grade.passed = passed
                    grade.feedback = feedback
                    grade.graded_by = current_user.id
                    grade.graded_at = datetime.now()
                    flash('Grade updated successfully!', 'success')
                else:
                    # Create new grade
                    grade = Grade(
                        quiz_submission_id=submission.id,
                        total_points=total_points,
                        max_points=max_points,
                        percent=percent,
                        passed=passed,
                        feedback=feedback,
                        graded_by=current_user.id,
                        graded_at=datetime.now()
                    )
                    db.session.add(grade)
                    flash('Quiz graded successfully!', 'success')
                
                db.session.commit()
                return redirect(url_for('instructor_view_all_submissions', lesson_id=lesson.id))
                
            except ValueError:
                flash('Invalid grade values. Please enter valid numbers.', 'danger')
            except Exception as e:
                db.session.rollback()
                flash(f'Error grading quiz: {str(e)}', 'danger')
        
        return render_template(
            'instructor/grade_quiz_submission.html',
            submission=submission,
            lesson=lesson,
            now=datetime.now()
        )

    # =====================================================================
    # ASSIGNMENT GRADING ROUTES
    # =====================================================================
    
    @app.route('/instructor/assignment-submission/<int:submission_id>')
    @login_required
    def instructor_view_assignment_submission(submission_id):
        """
        View and grade an assignment submission (view_assignment_submission.html / grade_assignment.html)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        submission = AssignmentSubmission.query.get_or_404(submission_id)
        
        # Check if current user is the instructor of this lesson
        if submission.assignment.lesson.instructor_id != current_user.id:
            flash('You do not have permission to view this submission.', 'danger')
            return redirect(url_for('home'))
        
        lesson = submission.assignment.lesson
        
        # Get the course (for breadcrumb navigation)
        course_lesson = CourseLesson.query.filter_by(lesson_id=lesson.id).first()
        course = Course.query.get(course_lesson.course_id) if course_lesson else None     

        return render_template(
            'instructor/view_assignment_submission.html',
            submission=submission,
            lesson=lesson,
            course=course,
            now=datetime.now()
        )

    @app.route('/instructor/grade-assignment/<int:submission_id>', methods=['GET', 'POST'])
    @login_required
    def grade_assignment_submission(submission_id):
        """
        Grade an assignment submission (uses existing template)
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        submission = AssignmentSubmission.query.get_or_404(submission_id)
        lesson = submission.assignment.lesson
        
        # Check if current user is the instructor of this lesson
        if lesson.instructor_id != current_user.id:
            flash('You do not have permission to view this submission.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            try:
                # Get form data
                total_points = float(request.form.get('total_points', 0))
                max_points = float(request.form.get('max_points', 100))
                feedback = request.form.get('feedback', '').strip()
                
                # Validate points
                if max_points <= 0:
                    flash('Maximum points must be greater than 0.', 'danger')
                    return redirect(url_for('grade_assignment_submission', submission_id=submission_id))
                
                if total_points < 0:
                    flash('Points earned cannot be negative.', 'danger')
                    return redirect(url_for('grade_assignment_submission', submission_id=submission_id))
                
                # Calculate percentage and pass/fail
                percent = (total_points / max_points * 100) if max_points > 0 else 0
                passed = percent >= 50
                
                # Check if grade already exists
                grade = Grade.query.filter_by(assignment_submission_id=submission.id).first()
                
                if grade:
                    # Update existing grade
                    grade.total_points = total_points
                    grade.max_points = max_points
                    grade.percent = percent
                    grade.passed = passed
                    grade.feedback = feedback
                    grade.graded_by = current_user.id
                    grade.graded_at = datetime.now()
                    flash('Grade updated successfully!', 'success')
                else:
                    # Create new grade
                    grade = Grade(
                        assignment_submission_id=submission.id,
                        total_points=total_points,
                        max_points=max_points,
                        percent=percent,
                        passed=passed,
                        feedback=feedback,
                        graded_by=current_user.id,
                        graded_at=datetime.now()
                    )
                    db.session.add(grade)
                    flash('Assignment graded successfully!', 'success')
                
                db.session.commit()
                return redirect(url_for('instructor_view_all_submissions', lesson_id=lesson.id))
                
            except ValueError:
                flash('Invalid grade values. Please enter valid numbers.', 'danger')
            except Exception as e:
                db.session.rollback()
                flash(f'Error grading assignment: {str(e)}', 'danger')
        
        # Get the course (for breadcrumb navigation)
        course_lesson = CourseLesson.query.filter_by(lesson_id=lesson.id).first()
        course = Course.query.get(course_lesson.course_id) if course_lesson else None
        
        return render_template(
            'instructor/grade_assignment_submission.html',
            submission=submission,
            lesson=lesson,
            course=course,
            now=datetime.now()
        )

    # =====================================================================
    # QUIZ MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route('/instructor/lessons/<int:lesson_id>/quiz/preview')
    @login_required
    def preview_quiz(lesson_id):
        """
        Preview quiz for instructor
        """
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if (lesson.instructor_id != current_user.id or 
            current_user.role != 'instructor'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        return render_template('instructor/preview_quiz.html', lesson=lesson)

    @app.route('/instructor/lessons/<int:lesson_id>/quiz')
    @login_required
    def manage_quiz(lesson_id):
        """
        Manage the quiz
        """
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if (lesson.instructor_id != current_user.id or 
            current_user.role != 'instructor'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        return render_template('instructor/manage_quiz.html', lesson=lesson)

    @app.route('/instructor/lessons/<int:lesson_id>/quiz/questions/add', methods=['GET', 'POST'])
    @login_required
    def add_quiz_question(lesson_id):
        """
        Add quiz questions
        """
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the quiz belongs to the current instructor
        if (lesson.instructor_id != current_user.id or 
            current_user.role != 'instructor'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # If the lesson doesn't have quiz, create a new one
        if not lesson.quiz:
            quiz = Quiz(
                title=f"Quiz for {lesson.title}",
                description="Auto-generated quiz",
                lesson_id=lesson_id
            )
            db.session.add(quiz)
            db.session.commit()
        
        if request.method == 'POST':
            # Get form data
            question_text = request.form.get('question_text')
            question_type = request.form.get('question_type')
            order = request.form.get('order', 0)
            max_points = float(request.form.get('max_points', 5.0))
            word_limit = request.form.get('word_limit')
            option_texts = request.form.getlist('option_text[]')
            correct_options = request.form.getlist('correct_option[]')
            
            # Verify data
            if not question_text:
                flash('Question text is required.', 'danger')
                return render_template('instructor/quiz_question_form.html', lesson=lesson)
            
            # For multiple choice and true/false, options are required
            if question_type in ['multiple_choice', 'true_false'] and not option_texts:
                flash('Options are required for multiple choice and true/false questions.', 'danger')
                return render_template('instructor/quiz_question_form.html', lesson=lesson)
            
            # Create a question
            question = QuizQuestion(
                question_text=question_text,
                question_type=question_type,
                order=int(order),
                max_points=max_points,
                word_limit=int(word_limit) if word_limit and word_limit.strip() else None,
                quiz_id=lesson.quiz.id
            )
            db.session.add(question)
            db.session.flush()
            
            # Create options for multiple choice and true/false questions
            if question_type in ['multiple_choice', 'true_false']:
                for i, option_text in enumerate(option_texts):
                    if option_text.strip():
                        is_correct = str(i) in correct_options
                        option = QuizOption(
                            option_text=option_text.strip(),
                            is_correct=is_correct,
                            question_id=question.id
                        )
                        db.session.add(option)
            
            # Quiz question addition doesn't require lesson approval
            db.session.commit()
            flash('Question added successfully!', 'success')
            return redirect(url_for('manage_quiz', lesson_id=lesson_id))
        
        return render_template('instructor/quiz_question_form.html', lesson=lesson)

    @app.route('/instructor/questions/<int:question_id>/edit', methods=['GET', 'POST'])
    @login_required
    def edit_quiz_question(question_id):
        """
        Edit quiz questions
        """
        # Find out the lesson which the question belongs to
        question = QuizQuestion.query.get_or_404(question_id)
        lesson = question.quiz.lesson
        
        # Check if the question belongs to the current instructor
        if (lesson.instructor_id != current_user.id or 
            current_user.role != 'instructor'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            # Update form data
            question.question_text = request.form.get('question_text')
            question.question_type = request.form.get('question_type')
            question.order = int(request.form.get('order', 0))
            question.max_points = float(request.form.get('max_points', 5.0))
            word_limit = request.form.get('word_limit')
            question.word_limit = int(word_limit) if word_limit and word_limit.strip() else None
            
            # Delete the current options
            for option in question.options:
                db.session.delete(option)
            
            # Add new options for multiple choice and true/false questions
            if question.question_type in ['multiple_choice', 'true_false']:
                option_texts = request.form.getlist('option_text[]')
                correct_options = request.form.getlist('correct_option[]')
                for i, option_text in enumerate(option_texts):
                    if option_text.strip():
                        is_correct = str(i) in correct_options
                        option = QuizOption(
                            option_text=option_text.strip(),
                            is_correct=is_correct,
                            question_id=question.id
                        )
                        db.session.add(option)
            
            # Quiz question editing doesn't require lesson approval
            db.session.commit()
            flash('Question updated successfully!', 'success')
            return redirect(url_for('manage_quiz', lesson_id=lesson.id))
        
        return render_template('instructor/quiz_question_form.html', lesson=lesson, question=question)

    @app.route('/instructor/questions/<int:question_id>/delete', methods=['POST'])
    @login_required
    def delete_quiz_question(question_id):
        """
        Delete the quiz questions
        """
        # Find out the lesson which the question belongs to
        question = QuizQuestion.query.get_or_404(question_id)
        lesson = question.quiz.lesson
        
        # Check if the question belongs to the current instructor
        if (lesson.instructor_id != current_user.id or 
            current_user.role != 'instructor'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Delete the question
        db.session.delete(question)
        # Quiz question deletion doesn't require lesson approval
        db.session.commit()
        flash('Question deleted successfully!', 'success')
        return redirect(url_for('manage_quiz', lesson_id=lesson.id))

    @app.route('/instructor/lessons/<int:lesson_id>/quiz/submissions')
    @login_required
    def quiz_submissions(lesson_id):
        """View all quiz submissions for a lesson"""
        lesson = _owns_lesson_or_403(lesson_id)
        
        if not lesson.quiz:
            flash('This lesson does not have a quiz.', 'warning')
            return redirect(url_for('instructor_view_lesson', lesson_id=lesson.id))
        
        # Get all submissions for this quiz
        submissions = QuizSubmission.query.filter_by(quiz_id=lesson.quiz.id).order_by(QuizSubmission.submitted_at.desc()).all()
        
        return render_template('instructor/quiz_submissions.html', 
                             lesson=lesson, 
                             submissions=submissions)

    @app.route('/instructor/lessons/<int:lesson_id>/grades')
    @login_required
    def instructor_lesson_grades(lesson_id):
        """
        Show per-student quiz grades for this lesson.
        """
        # Gate: instructor & ownership
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))

        lesson = Lesson.query.get_or_404(lesson_id)
        if lesson.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))

        # If no quiz, nothing to grade
        if not lesson.quiz:
            flash('This lesson has no quiz to grade.', 'warning')
            return redirect(url_for('instructor_view_lesson', lesson_id=lesson.id))

        # Pull submissions joined with student
        submissions = (
            db.session.query(QuizSubmission, User)
            .join(User, QuizSubmission.student_id == User.id)
            .filter(QuizSubmission.quiz_id == lesson.quiz.id)
            .order_by(QuizSubmission.submitted_at.desc())
            .all()
        )

        return render_template(
            'instructor/view_student_grades.html',
            lesson=lesson,
            submissions=submissions
        )

    # =====================================================================
    # CLASSROOM MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route("/instructor/api/classrooms/<int:classroom_id>/students", methods=["GET"])
    @login_required
    def list_classroom_students_api(classroom_id):
        classroom = _owns_classroom(classroom_id)
        if not classroom:
            return jsonify({"error": "Forbidden"}), 403

        rows = (
            db.session.query(ClassroomEnrollment, User)
            .join(User, ClassroomEnrollment.student_id == User.id)
            .filter(ClassroomEnrollment.classroom_id == classroom_id)
            .order_by(User.first_name.asc(), User.last_name.asc())
            .all()
        )
        roster = [{
            "student_id": u.id,
            "name": f"{u.first_name} {u.last_name}".strip(),
            "email": u.email,
            "enrolled_at": e.enrolled_at.isoformat() if e.enrolled_at else None,
            "role": e.role,
            "active": bool(e.active),
        } for e, u in rows]
        return jsonify({"classroom_id": classroom_id, "students": roster}), 200
    
    @app.route("/instructor/api/classrooms/<int:classroom_id>/students", methods=["POST"])
    @login_required
    def add_classroom_students_api(classroom_id):
        classroom = _owns_classroom(classroom_id)
        if not classroom:
            return jsonify({"error": "Forbidden"}), 403

        payload = request.get_json(silent=True) or {}
        ids = payload.get("student_ids") or []
        if not ids or not all(isinstance(i, int) for i in ids):
            return jsonify({"error": "student_ids must be a non-empty list of integers"}), 400

        # Only approved students
        students = (
            User.query
            .filter(User.id.in_(ids), User.role == "student", User.status == "approved")
            .all()
        )
        valid_ids = {s.id for s in students}
        if not valid_ids:
            return jsonify({"added": [], "skipped": ids, "reason": "no valid students"}), 200

        # Avoid duplicates
        existing = {
            e.student_id
            for e in ClassroomEnrollment.query.filter(
                ClassroomEnrollment.classroom_id == classroom_id,
                ClassroomEnrollment.student_id.in_(list(valid_ids))
            ).all()
        }

        added = []
        for s in students:
            if s.id in existing:
                continue
            db.session.add(ClassroomEnrollment(
                classroom_id=classroom_id,
                student_id=s.id,
                role="student",
                active=True
            ))
            added.append(s.id)
            _notify_enrollment(s, classroom)

        db.session.commit()
        skipped = [i for i in ids if i not in added]
        return jsonify({"added": added, "skipped": skipped}), 200

    @app.route("/instructor/api/classrooms/<int:classroom_id>/students/<int:student_id>", methods=["DELETE"])
    @login_required
    def remove_classroom_student_api(classroom_id, student_id):
        classroom = _owns_classroom(classroom_id)
        if not classroom:
            return jsonify({"error": "Forbidden"}), 403

        e = ClassroomEnrollment.query.filter_by(
            classroom_id=classroom_id, student_id=student_id
        ).first()
        if not e:
            return jsonify({"removed": False}), 200

        db.session.delete(e)
        db.session.commit()
        return jsonify({"removed": True}), 200
    
    # =====================================================================
    # RUBRIC MANAGEMENT ROUTES
    # =====================================================================
    
    @app.route("/instructor/lessons/<int:lesson_id>/rubric", methods=["GET", "POST"])
    @login_required
    def instructor_edit_rubric(lesson_id):
        # Only instructors allowed
        if current_user.role != "instructor":
            abort(403)
        
        lesson = Lesson.query.get_or_404(lesson_id)

        # Check instructor owns this lesson
        if lesson.instructor_id != current_user.id:
            abort(403)

        # Handle POST: create/update rubric
        if request.method == "POST":
            title = request.form.get("title", "Essay Rubric")
            pass_percent = float(request.form.get("pass_percent", 60.0))

            # Delete old rubric if exists (for simplicity)
            existing = Rubric.query.filter_by(lesson_id=lesson.id).first()
            if existing:
                db.session.delete(existing)
                db.session.commit()

            rubric = Rubric(lesson_id=lesson.id, title=title, pass_percent=pass_percent)
            db.session.add_all([
                rubric,
                RubricCriterion(rubric=rubric, description="Thesis clarity", max_points=10, order=1),
                RubricCriterion(rubric=rubric, description="Evidence & analysis", max_points=15, order=2),
                RubricCriterion(rubric=rubric, description="Structure & style", max_points=10, order=3),
            ])
            db.session.commit()
            flash("Rubric created successfully.", "success")
            return redirect(url_for("instructor_edit_rubric", lesson_id=lesson.id))

        # Handle GET: show rubric (if exists)
        rubric = Rubric.query.filter_by(lesson_id=lesson.id).first()
        return render_template("instructor/edit_rubric.html", lesson=lesson, rubric=rubric)