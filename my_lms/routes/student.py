from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from datetime import datetime
from models import Course, CourseEnrollment, Lesson, QuizSubmission, QuizAnswer, QuizOption, db, CourseLesson

def register_routes(app):
    """
    Register all student-related routes
    """
    @app.route('/student/courses')
    @login_required
    def student_my_courses():
        """
        Display all courses enrolled by the student
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out all enrollments of the student
        enrollments = db.session.query(CourseEnrollment, Course).\
            join(Course, CourseEnrollment.course_id == Course.id).\
            filter(CourseEnrollment.student_id == current_user.id).\
            all()
        
        # Collect all approved lessons of the course
        courses_with_approved_lessons = []
        for enrollment, course in enrollments:
            # Count approved lessons assigned to this course using the many-to-many relationship
            approved_lessons_count = db.session.query(Lesson).join(CourseLesson).filter(
                CourseLesson.course_id == course.id,
                Lesson.status == 'approved'
            ).count()
            courses_with_approved_lessons.append((enrollment, course, approved_lessons_count))
        
        # Calculate total and average credits
        total_credits = sum(course.credits for enrollment, course in enrollments)
        average_credits = total_credits // len(enrollments) if enrollments else 0
        
        return render_template('student/my_courses.html', 
                            courses_with_approved_lessons=courses_with_approved_lessons,
                            total_credits=total_credits,
                            average_credits=average_credits)

    @app.route('/student/courses/browse')
    @login_required
    def browse_courses():
        """
        Allow students to browse all approved courses
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out all published courses (approved status)
        available_courses = Course.query.filter_by(status='approved').all()
        return render_template('student/browse_courses.html', available_courses=available_courses)

    @app.route('/student/courses/enroll/<int:course_id>', methods=['POST'])
    @login_required
    def enroll_course(course_id):
        """
        Allow students to enroll the approved course
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the course and ensure it's published
        course = Course.query.filter_by(id=course_id, status='approved').first_or_404()
        
        # Check if the course has been enrolled before by the student
        existing_enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()
        if existing_enrollment:
            flash('You are already enrolled in this course.', 'warning')
        else:
            # Create the new enrollment of the course by the student
            new_enrollment = CourseEnrollment(
                course_id=course_id,
                student_id=current_user.id)
            db.session.add(new_enrollment)
            db.session.commit()
            flash(f'Successfully enrolled in "{course.title}"!', 'success')
        
        return redirect(url_for('browse_courses'))

    @app.route('/student/courses/drop/<int:course_id>', methods=['POST'])
    @login_required
    def drop_course(course_id):
        """
        Allow the student to drop an enrolled course and resets their progress.
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the enrollment of course by the student
        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()
        
        # Check if the enrollment exists
        if enrollment:
            # Find all lesson IDs for the course being dropped to identify related progress.
            lessons_in_course = db.session.query(Lesson.id).filter_by(course_id=course_id).all()
            lesson_ids = [lesson.id for lesson in lessons_in_course]

            if lesson_ids:
                # Find all quiz submissions by the student for these lessons.
                submissions = QuizSubmission.query.filter(
                    QuizSubmission.student_id == current_user.id,
                    QuizSubmission.lesson_id.in_(lesson_ids)
                ).all()
                
                if submissions:
                    submission_ids = [sub.id for sub in submissions]
                    
                    # 1. Delete all answers associated with these submissions.
                    QuizAnswer.query.filter(
                        QuizAnswer.submission_id.in_(submission_ids)
                    ).delete(synchronize_session=False)

                    # 2. Delete the quiz submissions to fully reset progress.
                    QuizSubmission.query.filter(
                        QuizSubmission.id.in_(submission_ids)
                    ).delete(synchronize_session=False)

            # 3. Delete the enrollment record itself.
            db.session.delete(enrollment)
            db.session.commit()
            flash('Course dropped successfully. Your progress has been reset.', 'info')
        else:
            flash('You are not enrolled in this course.', 'warning')
        
        return redirect(url_for('student_my_courses'))

    @app.route('/student/courses/<int:course_id>/lessons')
    @login_required
    def view_course_lessons(course_id):
        """
        Allow student to view all approved lessons of the course
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the enrollment of the course by the student
        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id).first()
        
        # Check if the enrollment exists
        if not enrollment:
            flash('You are not enrolled in this course.', 'danger')
            return redirect(url_for('student_my_courses'))
        
        # Find the course which the lessons belong to (can be published or archived)
        course = Course.query.filter(
            Course.id == course_id,
            Course.status.in_(['approved', 'archived'])).first_or_404()
        
        # Find out the lessons assigned to this course (using the new many-to-many relationship)
        lessons = db.session.query(Lesson).join(CourseLesson).filter(
            CourseLesson.course_id == course_id,
            Lesson.status == 'approved').order_by(Lesson.order).all()
        
        return render_template('student/course_lessons.html', 
                             course=course, 
                             lessons=lessons,
                             now=datetime.now())

    @app.route('/student/lessons/<int:lesson_id>/quiz')
    @login_required
    def take_quiz(lesson_id):
        """
        Allow students to take quiz
        """
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # If the current user is instructor, only previewing is allowed
        if current_user.role == 'instructor':
            if lesson.instructor_id != current_user.id:
                flash('Access denied.', 'danger')
                return redirect(url_for('home'))
            is_preview = True # Mark it as previewing quiz
        else:
            # Only approved student can take quiz
            if current_user.role != 'student' or current_user.status != 'approved':
                flash('Access denied. Approved students only.', 'danger')
                return redirect(url_for('home'))
            
            # Check if student is enrolled in any course that has this lesson
            enrollment = db.session.query(CourseEnrollment).join(
                CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id
            ).filter(
                CourseEnrollment.student_id == current_user.id,
                CourseLesson.lesson_id == lesson_id).first()
            
            if not enrollment:
                flash('You are not enrolled in any course that contains this lesson.', 'danger')
                return redirect(url_for('student_my_courses'))
            
            # Check if the quiz has been submitted by the student before
            existing_submission = QuizSubmission.query.filter_by(
                student_id=current_user.id, lesson_id=lesson_id, course_id=enrollment.course_id
            ).first()
            if existing_submission:
                flash('You have already submitted this quiz.', 'info')
                return redirect(url_for('quiz_results', submission_id=existing_submission.id))
            
            # Mark it as normal quiz
            is_preview = False
        
        # Check if the lesson has quiz
        if not lesson.quiz:
            flash('This lesson is not a quiz.', 'danger')
            return redirect(url_for('student_my_courses'))
        
        # Calculate the total points of the quiz
        total_points = len(lesson.quiz.questions)
        
        return render_template('student/take_quiz.html', 
                             lesson=lesson, 
                             total_points=total_points,
                             now=datetime.now(),
                             is_preview=is_preview)

    @app.route('/student/lessons/<int:lesson_id>/quiz/submit', methods=['POST'])
    @login_required
    def submit_quiz(lesson_id):
        """
        Allow the student to submit the quiz
        """
        # Only approved student can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the lesson which the quiz belongs to
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if student is enrolled in any course that has this lesson
        enrollment = db.session.query(CourseEnrollment).join(
            CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id
        ).filter(
            CourseEnrollment.student_id == current_user.id,
            CourseLesson.lesson_id == lesson_id).first()
        
        if not enrollment:
            flash('You are not enrolled in any course that contains this lesson.', 'danger')
            return redirect(url_for('student_my_courses'))
        
        # Check if the quiz is overdue
        if lesson.deadline and lesson.deadline < datetime.now():
            flash('Quiz submission is past the deadline.', 'danger')
            return redirect(url_for('view_course_lessons', course_id=enrollment.course_id))
        
        # Create a submission
        submission = QuizSubmission(
            student_id=current_user.id,
            quiz_id=lesson.quiz.id,
            lesson_id=lesson_id,
            course_id=enrollment.course_id,
            score=0
        )
        db.session.add(submission)
        db.session.flush()
        
        correct_answers = 0 # Count the number of correct answers
        user_answers = {} # Collect the student answers
        
        # Traverse and check all answers
        for question in lesson.quiz.questions:
            answer_key = f'question_{question.id}'
            answer_value = request.form.get(answer_key)
            
            if answer_value:
                is_correct = False
                option_text = ""
                
                # Handle mutiple choice
                if question.question_type == 'multiple_choice':
                    selected_option = QuizOption.query.get(int(answer_value))
                    if selected_option:
                        is_correct = selected_option.is_correct
                        option_text = selected_option.option_text
                        answer_value = str(selected_option.id)
                
                # Handle true/false
                elif question.question_type == 'true_false':
                    correct_answer = any(opt.is_correct and opt.option_text.lower() == answer_value.lower() 
                                       for opt in question.options)
                    is_correct = correct_answer
                    option_text = answer_value.capitalize()
                
                if is_correct:
                    correct_answers += 1
                
                # Create the answer record
                answer = QuizAnswer(
                    submission_id=submission.id,
                    question_id=question.id,
                    answer_value=answer_value,
                    option_text=option_text,
                    is_correct=is_correct
                )
                db.session.add(answer)
                
                user_answers[str(question.id)] = answer
        
        # Calculate the correct percentage
        total_questions = len(lesson.quiz.questions)
        score_percentage = round((correct_answers / total_questions) * 100, 2) if total_questions > 0 else 0
        
        submission.score = score_percentage
        db.session.commit()
        
        flash(f'Quiz submitted successfully! Your score: {score_percentage}%', 'success')
        return redirect(url_for('quiz_results', submission_id=submission.id))

    @app.route('/student/quiz/results/<int:submission_id>')
    @login_required
    def quiz_results(submission_id):
        """
        Allow students to view quiz result
        """
        # Only approved student can visst
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the submission which the quiz result belongs to
        submission = QuizSubmission.query.get_or_404(submission_id)
        
        # Check if it is the correct corresponding student
        if submission.student_id != current_user.id:
            flash('Access denied.', 'danger')
            return redirect(url_for('home'))
        
        # Get related data
        lesson = submission.lesson
        correct_answers = sum(1 for answer in submission.answers if answer.is_correct)
        total_questions = len(lesson.quiz.questions)
        score_percentage = submission.score
        
        user_answers = {str(answer.question_id): answer for answer in submission.answers}
        
        return render_template('student/quiz_result.html',
                             lesson=lesson,
                             course_id=submission.course_id,
                             correct_answers=correct_answers,
                             total_questions=total_questions,
                             score_percentage=score_percentage,
                             user_answers=user_answers)

    @app.route('/student/lessons/<int:lesson_id>')
    @login_required
    def student_view_lesson(lesson_id):
        """
        Allow students to view details of a lesson
        """
        # Only approved students can visit
        if current_user.role != 'student' or current_user.status != 'approved':
            flash('Access denied. Approved students only.', 'danger')
            return redirect(url_for('home'))
        
        # Find out the lesson
        lesson = Lesson.query.get_or_404(lesson_id)
        
        # Check if student is enrolled in any course that has this lesson
        enrollment = db.session.query(CourseEnrollment).join(
            CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id
        ).filter(
            CourseEnrollment.student_id == current_user.id,
            CourseLesson.lesson_id == lesson_id
        ).first()
        
        if not enrollment:
            flash('You are not enrolled in any course that contains this lesson.', 'danger')
            return redirect(url_for('student_my_courses'))
        
        return render_template('student/view_lesson.html', lesson=lesson, course_id=enrollment.course_id, now=datetime.now())