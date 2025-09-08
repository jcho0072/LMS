from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from datetime import datetime
from models import Course, CourseEnrollment, User, Lesson, Quiz, QuizQuestion, QuizOption, db, QuizAnswer, QuizSubmission
from utils.file_handling import save_uploaded_file

def register_routes(app):
    """
    Register all instructor-related routes
    """
    @app.route('/instructor/courses')
    @login_required
    def my_courses():
        """
        Display course page of the instructor
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Display all approved and pending courses
        courses = Course.query.filter(
            Course.instructor_id == current_user.id,
            Course.status.in_(['approved', 'pending'])
        ).all()
        
        # Rendering course page
        return render_template('instructor/my_courses.html', courses=courses)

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
            credits = request.form.get('credits')
            description = request.form.get('description')
            
            # Vertify data
            errors = False
            if not title:
                flash('Course title is required.', 'danger')
                errors = True
            
            if not credits or not credits.isdigit():
                flash('Please select a valid credit value.', 'danger')
                errors = True
            else:
                credits = int(credits)
                if credits < 1 or credits > 6:
                    flash('Credit value must be between 1 and 6.', 'danger')
                    errors = True
            
            # If any errors, return to create course page
            if errors:
                return render_template('instructor/create_course.html')
            
            # Create new course
            new_course = Course(
                title=title,
                credits=credits,
                description=description,
                instructor_id=current_user.id, 
                status='pending'
            )
            
            # Store the new course into the database
            db.session.add(new_course)
            db.session.commit()
            
            flash(f'Course "{title}" ({credits} credits) created successfully! Waiting for administrator approval.', 'info')
            return redirect(url_for('my_courses'))
        
        return render_template('instructor/create_course.html')

    @app.route('/instructor/courses/<int:course_id>')
    @login_required
    def view_course(course_id):
        """
        View details of a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor and is either approved or pending
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status.in_(['approved', 'pending'])
        ).first_or_404()
        
        return render_template('instructor/course_detail.html', course=course)

    @app.route('/instructor/courses/<int:course_id>/students')
    @login_required
    def manage_students(course_id):
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Make sure the course is approved
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status == 'approved'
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

    @app.route('/instructor/courses/<int:course_id>/lessons')
    @login_required
    def course_lessons(course_id):
        """
        Display all lessons of a course
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        # Check the course to ensure it belongs to the current instructor and is either approved or pending
        course = Course.query.filter(
            Course.id == course_id,
            Course.instructor_id == current_user.id,
            Course.status == 'approved'
        ).first_or_404()
        
        # Find out all lessons of the course
        lessons = Lesson.query.filter_by(course_id=course_id).order_by(Lesson.order).all()
        
        return render_template('instructor/course_lessons.html', 
                             course=course, 
                             lessons=lessons,
                             now=datetime.now())

    @app.route('/instructor/courses/<int:course_id>/lessons/create', methods=['GET', 'POST'])
    @app.route('/instructor/lessons/<int:lesson_id>/edit', methods=['GET', 'POST'])
    @login_required
    def create_edit_lesson(course_id=None, lesson_id=None):
        """
        Create or edit a lesson
        """
        # Only approved instructor can visit
        if current_user.role != 'instructor' or current_user.status != 'approved':
            flash('Access denied. Approved instructors only.', 'danger')
            return redirect(url_for('home'))
        
        lesson = None
        course = None
        
        # If editing the lesson, get the lesson to be edited
        if lesson_id:
            lesson = Lesson.query.get_or_404(lesson_id)
            if lesson.course.instructor_id != current_user.id:
                flash('Access denied.', 'danger')
                return redirect(url_for('home'))
            course = lesson.course
        
        # If creating a new lesson, get the course which the lesson belongs to
        if course_id:
            course = Course.query.filter_by(id=course_id, instructor_id=current_user.id).first_or_404()
            if course.status != 'approved':
                flash('You can only create lessons in approved courses.', 'danger')
                return redirect(url_for('view_course', course_id=course_id))
        
        if request.method == 'POST':
            # Get form data
            title = request.form.get('title')
            order = request.form.get('order', 0)
            deadline_str = request.form.get('deadline')
            has_text = request.form.get('has_text') == 'on'
            has_video = request.form.get('has_video') == 'on'
            has_file = request.form.get('has_file') == 'on'
            has_quiz = request.form.get('has_quiz') == 'on'
            content = request.form.get('content') if has_text else None
            video_url = request.form.get('video_url') if has_video else None
            quiz_title = request.form.get('quiz_title') if has_quiz else None
            quiz_description = request.form.get('quiz_description') if has_quiz else None
            
            # Verify data
            errors = False
            if not title:
                flash('Lesson title is required.', 'danger')
                errors = True
            
            if not (has_text or has_video or has_file or has_quiz):
                flash('Please select at least one content type for the lesson.', 'danger')
                errors = True
            
            # Handle file uploading
            file_path = None
            if has_file and 'file' in request.files:
                file = request.files['file']
                if file and file.filename:
                    file_path = save_uploaded_file(file)
                    if not file_path:
                        flash('Invalid file type. Allowed types: PDF, DOC, PPT, images.', 'danger')
                        errors = True
            
            if errors:
                return render_template('instructor/create_lesson.html', course=course, lesson=lesson)
            
            # Editing the current lesson
            if lesson_id and lesson:
                lesson.title = title
                lesson.content = content
                lesson.video_url = video_url
                if file_path:
                    lesson.file_path = file_path
                lesson.order = int(order)
                lesson.deadline = datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M') if deadline_str else None
                lesson.status = 'pending' # The lesson should be pending after editing
                
                # Handle the quiz
                if has_quiz:
                    # Update the current quiz
                    if lesson.quiz:
                        lesson.quiz.title = quiz_title
                        lesson.quiz.description = quiz_description
                    # Create new quiz
                    else:
                        quiz = Quiz(
                            title=quiz_title or f"Quiz for {title}",
                            description=quiz_description,
                            lesson_id=lesson.id
                        )
                        db.session.add(quiz)
                elif lesson.quiz:
                    # Delete the quiz
                    db.session.delete(lesson.quiz)
                
                db.session.commit()
                flash('Lesson updated successfully! Waiting for administrator approval.', 'info')
                return redirect(url_for('course_lessons', course_id=lesson.course_id))
            # Create a new lesson
            else:
                new_lesson = Lesson(
                    title=title,
                    content=content,
                    video_url=video_url,
                    file_path=file_path, 
                    order=int(order),
                    deadline=datetime.strptime(deadline_str, '%Y-%m-%dT%H:%M') if deadline_str else None,
                    course_id=course_id,
                    status='pending' # The lesson should be pending after editing
                )
                
                db.session.add(new_lesson)
                db.session.flush()
                
                # Create quiz
                if has_quiz:
                    quiz = Quiz(
                        title=quiz_title or f"Quiz for {title}",
                        description=quiz_description,
                        lesson_id=new_lesson.id
                    )
                    db.session.add(quiz)
                
                db.session.commit()
                flash(f'Lesson "{title}" created successfully! Waiting for administrator approval.', 'info')
                
                # If need creating quiz, redirct to quiz management page
                if has_quiz:
                    return redirect(url_for('manage_quiz', lesson_id=new_lesson.id))
                else:
                    return redirect(url_for('course_lessons', course_id=course_id))
        
        return render_template('instructor/create_lesson.html', course=course, lesson=lesson)
    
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
        if lesson.course.instructor_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Only pending and approved lessons can be previewed
        if lesson.status not in ['pending', 'approved']:
            flash('Lesson not available for preview.', 'warning')
            return redirect(url_for('course_lessons', course_id=lesson.course_id))
        
        return render_template('instructor/view_lesson.html', lesson=lesson, now=datetime.now(), is_preview=True)

    @app.route('/instructor/lessons/<int:lesson_id>/delete', methods=['POST'])
    @login_required
    def delete_lesson(lesson_id):
        """
        Delete the lesson
        """
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if lesson.course.instructor_id != current_user.id or current_user.role != 'instructor':
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        course_id = lesson.course_id
        
        # Delete all data related to quiz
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
        
        db.session.delete(lesson)
        db.session.commit()
        
        flash('Lesson deleted successfully!', 'success')
        return redirect(url_for('course_lessons', course_id=course_id))

    @app.route('/instructor/lessons/<int:lesson_id>/quiz')
    @login_required
    def manage_quiz(lesson_id):
        """
        Manange the quiz
        """
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if (lesson.course.instructor_id != current_user.id or 
            current_user.role != 'instructor' or 
            lesson.course.status != 'approved'):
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
        if (lesson.course.instructor_id != current_user.id or 
            current_user.role != 'instructor' or 
            lesson.course.status != 'approved'):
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
            option_texts = request.form.getlist('option_text[]')
            correct_options = request.form.getlist('correct_option[]')
            
            # Vertify data
            if not question_text or not option_texts:
                flash('Question text and options are required.', 'danger')
                return render_template('instructor/quiz_question_form.html', lesson=lesson)
            
            # Create a question
            question = QuizQuestion(
                question_text=question_text,
                question_type=question_type,
                order=int(order),
                quiz_id=lesson.quiz.id
            )
            db.session.add(question)
            db.session.flush()
            
            # Create options of the question
            for i, option_text in enumerate(option_texts):
                if option_text.strip():
                    is_correct = str(i) in correct_options
                    option = QuizOption(
                        option_text=option_text.strip(),
                        is_correct=is_correct,
                        question_id=question.id
                    )
                    db.session.add(option)
            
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
        if (lesson.course.instructor_id != current_user.id or 
            current_user.role != 'instructor' or 
            lesson.course.status != 'approved'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        if request.method == 'POST':
            # Update form data
            question.question_text = request.form.get('question_text')
            question.question_type = request.form.get('question_type')
            question.order = int(request.form.get('order', 0))
            
            # Delete the current options
            for option in question.options:
                db.session.delete(option)
            
            # Add new options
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
        if (lesson.course.instructor_id != current_user.id or 
            current_user.role != 'instructor' or 
            lesson.course.status != 'approved'):
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Delete the question
        db.session.delete(question)
        db.session.commit()
        flash('Question deleted successfully!', 'success')
        return redirect(url_for('manage_quiz', lesson_id=lesson.id))

    @app.route('/instructor/lessons/<int:lesson_id>')
    @login_required
    def view_lesson(lesson_id):
        """
        View the details of the lesson
        """
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if the lesson belongs to the current instructor
        if lesson.course.instructor_id != current_user.id or current_user.role != 'instructor':
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        return render_template('instructor/view_lesson.html', lesson=lesson, now=datetime.now())
    