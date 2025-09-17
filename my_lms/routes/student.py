# routes/student.py

from flask import render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from datetime import datetime
from sqlalchemy.orm import selectinload
from sqlalchemy import func
from models import (
    db,
    Course,
    CourseEnrollment,
    Lesson,
    CourseLesson,
    QuizSubmission,
    QuizAnswer,
    QuizOption,
)
from .progress import update_enrollment_status


def register_routes(app):
    """
    Student-facing routes: my courses, browse, enroll/drop, lessons, quizzes.
    """

    # -----------------------
    # My Courses
    # -----------------------
    @app.route("/student/courses")
    @login_required
    def student_my_courses():
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        # Enrollment + course (one query)
        enrollments = (
            db.session.query(CourseEnrollment, Course)
            .join(Course, CourseEnrollment.course_id == Course.id)
            .filter(CourseEnrollment.student_id == current_user.id)
            .all()
        )

        # Count approved lessons per course
        courses_with_approved_lessons = []
        for enrollment, course in enrollments:
            approved_lessons_count = (
                db.session.query(Lesson)
                .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
                .filter(CourseLesson.course_id == course.id, Lesson.status == "approved")
                .count()
            )
            courses_with_approved_lessons.append(
                (enrollment, course, approved_lessons_count)
            )

        total_credits = sum(course.credits for _, course in enrollments)
        average_credits = total_credits // len(enrollments) if enrollments else 0

        return render_template(
            "student/my_courses.html",
            courses_with_approved_lessons=courses_with_approved_lessons,
            total_credits=total_credits,
            average_credits=average_credits,
        )

    # -----------------------
    # Browse all approved courses
    # -----------------------
    @app.route("/student/courses/browse")
    @login_required
    def browse_courses():
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        courses = (
            Course.query.filter_by(status="approved")
            .order_by(Course.created_at.desc())
            .all()
        )

        # Map of course_id -> enrollment (to show buttons/state)
        my_enrollments = {
            e.course_id: e
            for e in CourseEnrollment.query.filter_by(
                student_id=current_user.id
            ).all()
        }

        return render_template(
            "student/browse_courses.html",
            available_courses=courses,
            enrollments=my_enrollments,
        )

    # -----------------------
    # Enroll / Drop
    # -----------------------
    @app.route("/student/courses/enroll/<int:course_id>", methods=["POST"])
    @login_required
    def enroll_course(course_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        course = Course.query.filter_by(id=course_id, status="approved").first_or_404()

        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()

        if enrollment:
            if getattr(enrollment, "must_reenroll", False):
                enrollment.status = "in_progress"
                enrollment.must_reenroll = False
                db.session.commit()
                flash("Re-enrolled successfully. You can continue the course now.", "success")
            else:
                flash("You are already enrolled in this course.", "info")
        else:
            db.session.add(
                CourseEnrollment(course_id=course_id, student_id=current_user.id)
            )
            db.session.commit()
            flash(f'Successfully enrolled in "{course.title}"!', "success")

        # Take student straight to the lessons page for that course
        return redirect(url_for("view_course_lessons", course_id=course_id))

    @app.route("/student/courses/drop/<int:course_id>", methods=["POST"])
    @login_required
    def drop_course(course_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()

        if enrollment:
            db.session.delete(enrollment)
            db.session.commit()
            flash("Course dropped successfully.", "info")
        else:
            flash("You are not enrolled in this course.", "warning")

        return redirect(url_for("student_my_courses"))

    # -----------------------
    # Course lessons (student view)
    # -----------------------
    @app.route("/student/courses/<int:course_id>/lessons")
    @login_required
    def view_course_lessons(course_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()

        if not enrollment:
            flash("You are not enrolled in this course.", "danger")
            return redirect(url_for("student_my_courses"))

        if enrollment.must_reenroll:
            flash("You must re-enroll in this course to continue after failing.", "danger")
            return redirect(url_for("student_my_courses"))

        course = (
            Course.query.filter(
                Course.id == course_id, Course.status.in_(["approved", "archived"])
            )
            .options(selectinload(Course.lessons))
            .first_or_404()
        )

        lessons = (
            db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == course_id, Lesson.status == "approved")
            .order_by(Lesson.order)
            .all()
        )

        return render_template(
            "student/course_lessons.html",
            course=course,
            lessons=lessons,
            enrollment=enrollment,  # so the template can show grade/status safely
            now=datetime.now(),
        )

    # -----------------------
    # Quizzes
    # -----------------------
    @app.route("/student/lessons/<int:lesson_id>/quiz")
    @login_required
    def take_quiz(lesson_id):
        lesson = Lesson.query.get_or_404(lesson_id)

        # Instructors can preview their own quiz
        if current_user.role == "instructor":
            if lesson.instructor_id != current_user.id:
                flash("Access denied.", "danger")
                return redirect(url_for("home"))
            is_preview = True
        else:
            # Students must be approved & enrolled in a course that contains this lesson
            if current_user.role != "student" or current_user.status != "approved":
                flash("Access denied. Approved students only.", "danger")
                return redirect(url_for("home"))

            enrollment = (
                db.session.query(CourseEnrollment)
                .join(CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id)
                .filter(
                    CourseEnrollment.student_id == current_user.id,
                    CourseLesson.lesson_id == lesson_id,
                )
                .first()
            )
            if not enrollment:
                flash(
                    "You are not enrolled in any course that contains this lesson.",
                    "danger",
                )
                return redirect(url_for("student_my_courses"))

            if enrollment.must_reenroll:
                flash(
                    "You must re-enroll in this course to continue after failing.",
                    "danger",
                )
                return redirect(url_for("student_my_courses"))

            existing_submission = QuizSubmission.query.filter_by(
                student_id=current_user.id,
                lesson_id=lesson_id,
                course_id=enrollment.course_id,
            ).first()
            if existing_submission:
                flash("You have already submitted this quiz.", "info")
                return redirect(url_for("quiz_results", submission_id=existing_submission.id))

            is_preview = False

        if not lesson.quiz:
            flash("This lesson is not a quiz.", "danger")
            return redirect(url_for("student_my_courses"))

        total_points = len(lesson.quiz.questions)

        return render_template(
            "student/take_quiz.html",
            lesson=lesson,
            total_points=total_points,
            now=datetime.now(),
            is_preview=is_preview,
        )

    @app.route("/student/lessons/<int:lesson_id>/quiz/submit", methods=["POST"])
    @login_required
    def submit_quiz(lesson_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)

        enrollment = (
            db.session.query(CourseEnrollment)
            .join(CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id)
            .filter(
                CourseEnrollment.student_id == current_user.id,
                CourseLesson.lesson_id == lesson_id,
            )
            .first()
        )
        if not enrollment:
            flash(
                "You are not enrolled in any course that contains this lesson.", "danger"
            )
            return redirect(url_for("student_my_courses"))

        if lesson.deadline and lesson.deadline < datetime.now():
            flash("Quiz submission is past the deadline.", "danger")
            return redirect(url_for("view_course_lessons", course_id=enrollment.course_id))

        submission = QuizSubmission(
            student_id=current_user.id,
            quiz_id=lesson.quiz.id,
            lesson_id=lesson_id,
            course_id=enrollment.course_id,
            score=0,
        )
        db.session.add(submission)
        db.session.flush()

        correct_answers = 0

        for question in lesson.quiz.questions:
            answer_key = f"question_{question.id}"
            answer_value = request.form.get(answer_key)

            if answer_value:
                is_correct = False
                option_text = ""

                if question.question_type == "multiple_choice":
                    selected = QuizOption.query.get(int(answer_value))
                    if selected:
                        is_correct = selected.is_correct
                        option_text = selected.option_text
                        answer_value = str(selected.id)

                elif question.question_type == "true_false":
                    correct_answer = any(
                        opt.is_correct
                        and opt.option_text.lower() == answer_value.lower()
                        for opt in question.options
                    )
                    is_correct = correct_answer
                    option_text = answer_value.capitalize()

                if is_correct:
                    correct_answers += 1

                db.session.add(
                    QuizAnswer(
                        submission_id=submission.id,
                        question_id=question.id,
                        answer_value=answer_value,
                        option_text=option_text,
                        is_correct=is_correct,
                    )
                )

        total_questions = len(lesson.quiz.questions)
        score_percentage = (
            round((correct_answers / total_questions) * 100, 2) if total_questions else 0
        )

        submission.score = score_percentage
        db.session.commit()
        update_enrollment_status(course_id=enrollment.course_id, student_id=current_user.id)

        flash(f"Quiz submitted successfully! Your score: {score_percentage}%", "success")
        return redirect(url_for("quiz_results", submission_id=submission.id))

    @app.route("/student/quiz/results/<int:submission_id>")
    @login_required
    def quiz_results(submission_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        submission = QuizSubmission.query.get_or_404(submission_id)

        if submission.student_id != current_user.id:
            flash("Access denied.", "danger")
            return redirect(url_for("home"))

        lesson = submission.lesson
        correct_answers = sum(1 for a in submission.answers if a.is_correct)
        total_questions = len(lesson.quiz.questions)
        score_percentage = submission.score
        user_answers = {str(a.question_id): a for a in submission.answers}

        return render_template(
            "student/quiz_result.html",
            lesson=lesson,
            course_id=submission.course_id,
            correct_answers=correct_answers,
            total_questions=total_questions,
            score_percentage=score_percentage,
            user_answers=user_answers,
        )

    @app.route("/student/lessons/<int:lesson_id>")
    @login_required
    def student_view_lesson(lesson_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)

        enrollment = (
            db.session.query(CourseEnrollment)
            .join(CourseLesson, CourseEnrollment.course_id == CourseLesson.course_id)
            .filter(
                CourseEnrollment.student_id == current_user.id,
                CourseLesson.lesson_id == lesson_id,
            )
            .first()
        )
        if not enrollment:
            flash(
                "You are not enrolled in any course that contains this lesson.", "danger"
            )
            return redirect(url_for("student_my_courses"))

        if enrollment.must_reenroll:
            flash("You must re-enroll in this course to continue after failing.", "danger")
            return redirect(url_for("student_my_courses"))

        return render_template(
            "student/view_lesson.html",
            lesson=lesson,
            course_id=enrollment.course_id,
            now=datetime.now(),
        )
