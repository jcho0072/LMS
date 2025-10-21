# student_routes.py

from __future__ import annotations

from datetime import datetime, timezone

from flask import render_template, redirect, url_for, flash, request, jsonify, abort, send_from_directory
from flask_login import login_required, current_user
from sqlalchemy.orm import selectinload
from sqlalchemy import func
from pathlib import Path

from models import (
    db,
    Course,
    CourseEnrollment,
    CourseLesson,
    Lesson,
    QuizSubmission,
    QuizAnswer,
    QuizOption,
    Classroom,
    ClassroomEnrollment,
    ClassroomLesson,  
    User,
    Grade,  # manual grading records; one-to-one with either QuizSubmission or AssignmentSubmission
    Assignment,
    AssignmentQuestion,
    AssignmentSubmission,
    AssignmentAnswer,
    AssignmentOption,
    AssignmentResource,
)
from utils.file_handling import save_uploaded_file

from .progress import (
    update_enrollment_status,  
    course_progress_percent,
    lessons_in_course,
    is_lesson_unlocked,
    lesson_completed,           # completion strictly via manual grades (and LessonCompletion for pure content)
)

# ------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------
def classroom_completed_for(student_id: int, lesson_id: int) -> bool:
    q = (
        db.session.query(Classroom.id)
        .join(ClassroomEnrollment, ClassroomEnrollment.classroom_id == Classroom.id)
        .join(ClassroomLesson, ClassroomLesson.classroom_id == Classroom.id)
        .filter(
            ClassroomEnrollment.student_id == student_id,
            ClassroomLesson.lesson_id == lesson_id,
            Classroom.status == "completed",
        )
        .limit(1)
    )
    return db.session.query(q.exists()).scalar()


def _is_student_in_classroom_for_course(course_id: int, student_id: int) -> bool:
    """
    Check if a student is enrolled (active) in ANY classroom mapped to this course.
    """
    classroom_enrollment = (
        db.session.query(ClassroomEnrollment)
        .join(Classroom, ClassroomEnrollment.classroom_id == Classroom.id)
        .filter(
            ClassroomEnrollment.student_id == student_id,
            Classroom.course_id == course_id,
            ClassroomEnrollment.active.is_(True),
        )
        .first()
    )
    return classroom_enrollment is not None


def _compute_manual_avg_percent(course_id: int, student_id: int) -> float | None:
    """
    Average of manually graded percentages across this student's graded QUIZ and
    ASSIGNMENT submissions within the course. Returns None if none graded.
    """
    quiz_percents = [
        p for (p,) in (
            db.session.query(Grade.percent)
            .join(QuizSubmission, Grade.quiz_submission_id == QuizSubmission.id)
            .filter(
                QuizSubmission.course_id == course_id,
                QuizSubmission.student_id == student_id,
                Grade.passed.in_([True, False]),
            )
            .all()
        )
        if p is not None
    ]

    asg_percents = [
        p for (p,) in (
            db.session.query(Grade.percent)
            .join(AssignmentSubmission, Grade.assignment_submission_id == AssignmentSubmission.id)
            .filter(
                AssignmentSubmission.course_id == course_id,
                AssignmentSubmission.student_id == student_id,
                Grade.passed.in_([True, False]),
            )
            .all()
        )
        if p is not None
    ]

    all_percents = quiz_percents + asg_percents
    if not all_percents:
        return None
    return round(sum(all_percents) / len(all_percents), 2)


def _build_unlock_map(course_id: int, student_id: int) -> dict[int, bool]:
    """
    For ordered lessons: first is unlocked; lesson i>0 unlocks iff lesson i-1 is completed.
    """
    ordered = lessons_in_course(course_id)
    unlock: dict[int, bool] = {}
    for i, l in enumerate(ordered):
        unlock[l.id] = True if i == 0 else lesson_completed(course_id, student_id, ordered[i - 1])
    return unlock


def _course_for_lesson(lesson_id: int) -> Course | None:
    """
    Return the first course that contains this lesson (many-to-many is possible; pick one).
    """
    return (
        db.session.query(Course)
        .join(CourseLesson, CourseLesson.course_id == Course.id)
        .filter(CourseLesson.lesson_id == lesson_id)
        .first()
    )


def _deadline_passed(deadline_dt: datetime | None) -> bool:
    """Handle naive/aware deadline comparisons safely."""
    if not deadline_dt:
        return False
    now_utc = datetime.now(timezone.utc)
    if deadline_dt.tzinfo is None:
        # Treat naive as UTC
        return deadline_dt < now_utc.replace(tzinfo=None)
    return deadline_dt < now_utc


# ------------------------------------------------------------------------------
# Route registration
# ------------------------------------------------------------------------------
def register_routes(app):
    """
    Student-facing routes: my courses, browse, enroll/drop, lessons, quizzes, assignments, progress API.
    """

    # ======================
    # My Courses
    # ======================
    @app.route("/student/courses")
    @login_required
    def student_my_courses():
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollments = (
            db.session.query(CourseEnrollment, Course)
            .join(Course, CourseEnrollment.course_id == Course.id)
            .filter(CourseEnrollment.student_id == current_user.id)
            .all()
        )

        courses_with_info = []
        for enrollment, course in enrollments:
            approved_lessons_count = (
                db.session.query(Lesson)
                .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
                .filter(CourseLesson.course_id == course.id, Lesson.status == "approved")
                .count()
            )

            classroom = (
                db.session.query(Classroom)
                .join(ClassroomEnrollment, ClassroomEnrollment.classroom_id == Classroom.id)
                .filter(
                    ClassroomEnrollment.student_id == current_user.id,
                    Classroom.course_id == course.id,
                    ClassroomEnrollment.active.is_(True),
                )
                .first()
            )

            has_access = classroom is not None
            courses_with_info.append((enrollment, course, approved_lessons_count, classroom, has_access))

        total_credits = sum(course.credits for _, course, _, _, _ in courses_with_info)
        average_credits = total_credits // len(courses_with_info) if courses_with_info else 0

        return render_template(
            "student/my_courses.html",
            courses_with_approved_lessons=courses_with_info,
            total_credits=total_credits,
            average_credits=average_credits,
        )

    # ======================
    # Browse all approved courses
    # ======================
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

        my_enrollments = {
            e.course_id: e
            for e in CourseEnrollment.query.filter_by(student_id=current_user.id).all()
        }

        return render_template(
            "student/browse_courses.html",
            available_courses=courses,
            enrollments=my_enrollments,
        )

    # ======================
    # Enroll / Drop
    # ======================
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
            db.session.add(CourseEnrollment(course_id=course_id, student_id=current_user.id))
            db.session.commit()
            flash(f'Successfully enrolled in "{course.title}"!', "success")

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

    # ======================
    # Course lessons (student view)
    # ======================
    @app.route("/student/courses/<int:course_id>/lessons")
    @login_required
    def view_course_lessons(course_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        # Must have classroom access to see lessons
        if not _is_student_in_classroom_for_course(course_id, current_user.id):
            flash("You do not have access to this course. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_id, student_id=current_user.id
        ).first()

        if enrollment and getattr(enrollment, "must_reenroll", False):
            flash("You must re-enroll in this course to continue after failing.", "danger")
            return redirect(url_for("student_my_courses"))

        course = (
            Course.query.filter(
                Course.id == course_id, Course.status.in_(["approved", "archived"])
            )
            .options(selectinload(Course.lessons))
            .first_or_404()
        )

        ordered_lessons = lessons_in_course(course_id)
        progress_pct = course_progress_percent(course_id=course_id, student_id=current_user.id)
        unlock_map = _build_unlock_map(course_id, current_user.id)

        return render_template(
            "student/student_course_lessons.html",
            course=course,
            lessons=ordered_lessons,
            enrollment=enrollment,
            progress_pct=progress_pct,
            unlock_map=unlock_map,
            now=datetime.now(),
        )

    # ======================
    # QUIZ (Manual Grading)
    # ======================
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
            course_with_lesson = None
        else:
            # Students must be approved & enrolled in a classroom for a course that contains this lesson
            if current_user.role != "student" or current_user.status != "approved":
                flash("Access denied. Approved students only.", "danger")
                return redirect(url_for("home"))

            course_with_lesson = _course_for_lesson(lesson_id)
            if not course_with_lesson:
                flash("This lesson is not part of any course.", "danger")
                return redirect(url_for("student_my_courses"))

            if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
                flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
                return redirect(url_for("student_my_courses"))

            enrollment = CourseEnrollment.query.filter_by(
                course_id=course_with_lesson.id,
                student_id=current_user.id
            ).first()

            if enrollment and getattr(enrollment, "must_reenroll", False):
                flash("You must re-enroll in this course to continue after failing.", "danger")
                return redirect(url_for("student_my_courses"))

            # Lock check
            if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
                flash("This quiz is locked. Complete the previous lesson to unlock.", "warning")
                return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

            existing_submission = QuizSubmission.query.filter_by(
                student_id=current_user.id,
                lesson_id=lesson_id,
                course_id=course_with_lesson.id,
            ).first()
            if existing_submission:
                flash("You have already submitted this quiz. Awaiting grading.", "info")
                return redirect(url_for("quiz_results", submission_id=existing_submission.id))

            is_preview = False

        if not lesson.quiz:
            flash("This lesson does not have a quiz.", "danger")
            return redirect(url_for("student_my_courses"))

        total_points = len(lesson.quiz.questions)

        # Only block students if their classroom is completed (avoid using undefined `enrollment`)
        if not is_preview and classroom_completed_for(current_user.id, lesson_id):
            flash("This classroom has ended. Submissions are closed.", "danger")
            if course_with_lesson:
                return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))
            return redirect(url_for("student_my_courses"))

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
        """
        Student submits quiz — answers stored; NO auto grading.
        Progress does NOT change here; only after manual grading (Grade record).
        """
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)
        course_with_lesson = _course_for_lesson(lesson_id)

        if not course_with_lesson:
            flash("This lesson is not part of any course.", "danger")
            return redirect(url_for("student_my_courses"))

        if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
            flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        # Lock + deadline + classroom-ended checks
        if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
            flash("This quiz is locked. Complete the previous lesson to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        if _deadline_passed(lesson.deadline):
            flash("Quiz submission is past the deadline.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        if classroom_completed_for(current_user.id, lesson_id):
            flash("This classroom has ended. Submissions are closed.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Prevent resubmission
        existing_submission = QuizSubmission.query.filter_by(
            student_id=current_user.id,
            lesson_id=lesson_id,
            course_id=course_with_lesson.id,
        ).first()
        if existing_submission:
            flash("You’ve already submitted this quiz. Awaiting manual grading.", "info")
            return redirect(url_for("quiz_results", submission_id=existing_submission.id))

        # Create submission record — no auto scoring
        submission = QuizSubmission(
            student_id=current_user.id,
            quiz_id=lesson.quiz.id,
            lesson_id=lesson_id,
            course_id=course_with_lesson.id,
            score=None,  # waiting for manual grading
            submitted_at=datetime.now(timezone.utc)  # Explicitly set submission time
        )
        db.session.add(submission)
        db.session.flush()

        # Store answers only (no correctness eval here)
        for question in lesson.quiz.questions:
            answer_key = f"question_{question.id}"
            answer_value = request.form.get(answer_key)  # raw submitted value
            option_text = ""
            answer_text = ""

            if question.question_type == "multiple_choice" and answer_value:
                try:
                    selected = QuizOption.query.get(int(answer_value))
                except (TypeError, ValueError):
                    selected = None
                if selected and selected.question_id == question.id:
                    option_text = selected.option_text
            elif question.question_type in ["short_answer", "free_text"]:
                answer_text = (answer_value or "").strip()
            else:
                option_text = (answer_value or "").strip()

            db.session.add(
                QuizAnswer(
                    submission_id=submission.id,
                    question_id=question.id,
                    answer_value=answer_value,
                    option_text=option_text,
                    answer_text=answer_text,
                    is_correct=None,  # manual grading flow
                )
            )

        db.session.commit()

        flash("Quiz submitted successfully! Awaiting instructor grading.", "success")
        return redirect(url_for("quiz_results", submission_id=submission.id))

    @app.route("/student/quiz/results/<int:submission_id>")
    @login_required
    def quiz_results(submission_id):
        """
        Show the student's quiz submission. If not graded, display 'Awaiting grading'.
        Students only - instructors should use the instructor grading route.
        """
        submission = QuizSubmission.query.get_or_404(submission_id)
        lesson = submission.lesson

        # Redirect instructors to their grading page
        if current_user.role == "instructor":
            if lesson.instructor_id == current_user.id:
                return redirect(url_for('instructor_view_quiz_submission', submission_id=submission_id))
            else:
                flash("Access denied.", "danger")
                return redirect(url_for("home"))

        # Students only from here
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        if submission.student_id != current_user.id:
            flash("Access denied.", "danger")
            return redirect(url_for("home"))

        # Graded iff a Grade exists (manual marking)
        grade = (
            db.session.query(Grade)
            .filter(Grade.quiz_submission_id == submission.id)
            .first()
        )
        graded = grade is not None
        score_percentage = grade.percent if graded else None

        user_answers = {str(a.question_id): a for a in submission.answers}

        return render_template(
            "student/quiz_result.html",
            lesson=lesson,
            course_id=submission.course_id,
            graded=graded,
            score_percentage=score_percentage,
            user_answers=user_answers,
            total_questions=len(lesson.quiz.questions) if lesson.quiz else 0,
            correct_answers=None,  # not applicable in manual grading unless you compute it
            submission=submission,
            grade=grade,
        )

    # ======================
    # ASSIGNMENT (Manual Grading)
    # ======================
    @app.route("/student/lessons/<int:lesson_id>/assignment")
    @login_required
    def view_assignment(lesson_id):
        """
        Show the assignment, its questions (if any), and the student's submission status.
        """
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)
        course_with_lesson = _course_for_lesson(lesson_id)

        if not course_with_lesson:
            flash("This lesson is not part of any course.", "danger")
            return redirect(url_for("student_my_courses"))

        if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
            flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        # Lock check
        if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
            flash("This assignment is locked. Complete the previous lesson to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # For multi-assignment support: load all assignments for this lesson
        assignments = (
            db.session.query(Assignment)
            .options(
                selectinload(Assignment.questions).selectinload(AssignmentQuestion.options),
                selectinload(Assignment.resources),
            )
            .filter(Assignment.lesson_id == lesson_id)
            .order_by(Assignment.created_at.asc())
            .all()
        )
        if not assignments:
            flash("This lesson does not have assignments.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Students must not see unpublished assignments (instructors can preview)
        # Filter out unpublished assignments for students
        if current_user.role == "student":
            assignments = [a for a in assignments if getattr(a, "is_published", False)]
            if not assignments:
                flash("No published assignments available for this lesson.", "warning")
                return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Build per-assignment status
        asg_data = []
        for asg in assignments:
            existing_submission = AssignmentSubmission.query.filter_by(
                assignment_id=asg.id,
                student_id=current_user.id,
                lesson_id=lesson_id,
                course_id=course_with_lesson.id,
            ).first()
            graded = False
            grade = None
            if existing_submission:
                grade = (
                    db.session.query(Grade)
                    .filter(Grade.assignment_submission_id == existing_submission.id)
                    .first()
                )
                graded = grade is not None
            # visible resources
            resources = []
            if hasattr(asg, 'resources') and asg.resources:
                resources = [r for r in asg.resources if getattr(r, 'is_visible', True)]
                resources.sort(key=lambda r: getattr(r, 'sort_order', 0))
            asg_data.append({
                'assignment': asg,
                'existing_submission': existing_submission,
                'graded': graded,
                'grade': grade,
                'resources': resources,
            })

        return render_template(
            "student/assignment_view.html",
            lesson=lesson,
            course=course_with_lesson,
            course_id=course_with_lesson.id,
            assignments=assignments,
            assignments_data=asg_data,
            deadline_passed=_deadline_passed(lesson.deadline),
            now=datetime.now(),
        )

    @app.route("/student/lessons/<int:lesson_id>/assignment/submit", methods=["POST"])
    @login_required
    def submit_assignment(lesson_id):
        """
        Submit an assignment consisting of:
          - Free-text answers for each AssignmentQuestion (form key: asg_q_<id>)
          - Optional uploaded file (if assignment.allow_file), input name: assignment_file
        One submission per student per assignment (no resubmits here).
        """
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)
        course_with_lesson = _course_for_lesson(lesson_id)

        if not course_with_lesson:
            flash("This lesson is not part of any course.", "danger")
            return redirect(url_for("student_my_courses"))

        if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
            flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        # Lock and deadline checks
        if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
            flash("This assignment is locked. Complete the previous lesson to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        if _deadline_passed(lesson.deadline):
            flash("Assignment submission is past the deadline.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        assignment = (
            db.session.query(Assignment)
            .options(selectinload(Assignment.questions).selectinload(AssignmentQuestion.options))
            .filter(Assignment.lesson_id == lesson_id)
            .first()
        )
        if not assignment:
            flash("This lesson does not have an assignment.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Prevent multiple submissions
        existing = AssignmentSubmission.query.filter_by(
            assignment_id=assignment.id,
            student_id=current_user.id,
            lesson_id=lesson_id,
            course_id=course_with_lesson.id,
        ).first()
        if existing:
            flash("You’ve already submitted this assignment. Awaiting manual grading.", "info")
            return redirect(url_for("view_assignment_submission", submission_id=existing.id))

        # Handle optional file
        file_path = None
        if assignment.allow_file and "assignment_file" in request.files:
            file = request.files["assignment_file"]
            if file and file.filename:
                saved = save_uploaded_file(file, subfolder="submissions")
                if not saved:
                    flash("Invalid file type. Allowed types: PDF, DOC, PPT, images/ZIP.", "danger")
                    return redirect(url_for("view_assignment", lesson_id=lesson_id))
                file_path = saved

        # Create submission
        sub = AssignmentSubmission(
            assignment_id=assignment.id,
            lesson_id=lesson.id,
            course_id=course_with_lesson.id,
            student_id=current_user.id,
            file_path=file_path,
        )
        db.session.add(sub)
        db.session.flush()  # get sub.id

        # Persist answers by type
        for q in (assignment.questions or []):
            form_key = f"asg_q_{q.id}"
            # For MCQ/TF we expect a radio with option id in the form value
            if q.question_type in ("multiple_choice", "true_false"):
                raw = request.form.get(form_key)  # option id string
                selected_option = None
                if raw:
                    try:
                        opt_id = int(raw)
                        selected_option = next((o for o in q.options if o.id == opt_id), None)
                    except (TypeError, ValueError):
                        selected_option = None
                db.session.add(AssignmentAnswer(
                    submission_id=sub.id,
                    question_id=q.id,
                    selected_option_id=selected_option.id if selected_option else None,
                    answer_text=None,
                    score=None,
                ))
            else:
                # free_text
                ans_text = (request.form.get(form_key) or "").strip()
                db.session.add(AssignmentAnswer(
                    submission_id=sub.id,
                    question_id=q.id,
                    answer_text=ans_text or None,
                    score=None,
                ))

        db.session.commit()

        flash("Assignment submitted successfully! Awaiting instructor grading.", "success")
        return redirect(url_for("view_assignment_submission", submission_id=sub.id))

    @app.route("/student/lessons/<int:lesson_id>/assignments/<int:assignment_id>/submit", methods=["POST"])
    @login_required
    def submit_assignment_multi(lesson_id, assignment_id):
        """
        Submit a specific assignment (multi-assignment support).
        """
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)
        course_with_lesson = _course_for_lesson(lesson_id)

        if not course_with_lesson:
            flash("This lesson is not part of any course.", "danger")
            return redirect(url_for("student_my_courses"))

        if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
            flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        # Lock and deadline checks
        if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
            flash("This assignment is locked. Complete the previous lesson to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        if _deadline_passed(lesson.deadline):
            flash("Assignment submission is past the deadline.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        assignment = (
            db.session.query(Assignment)
            .options(selectinload(Assignment.questions).selectinload(AssignmentQuestion.options))
            .filter(Assignment.id == assignment_id, Assignment.lesson_id == lesson_id)
            .first()
        )
        if not assignment:
            flash("Assignment not found.", "danger")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Prevent multiple submissions of this assignment
        existing = AssignmentSubmission.query.filter_by(
            assignment_id=assignment.id,
            student_id=current_user.id,
            lesson_id=lesson_id,
            course_id=course_with_lesson.id,
        ).first()
        if existing:
            flash("You’ve already submitted this assignment. Awaiting manual grading.", "info")
            return redirect(url_for("view_assignment_submission", submission_id=existing.id))

        # Optional file
        file_path = None
        if assignment.allow_file and "assignment_file" in request.files:
            file = request.files["assignment_file"]
            if file and file.filename:
                saved = save_uploaded_file(file, subfolder="submissions")
                if not saved:
                    flash("Invalid file type. Allowed types: PDF, DOC, PPT, images/ZIP.", "danger")
                    return redirect(url_for("view_assignment", lesson_id=lesson_id))
                file_path = saved

        # Create submission
        sub = AssignmentSubmission(
            assignment_id=assignment.id,
            lesson_id=lesson.id,
            course_id=course_with_lesson.id,
            student_id=current_user.id,
            file_path=file_path,
        )
        db.session.add(sub)
        db.session.flush()

        # Persist answers
        for q in (assignment.questions or []):
            form_key = f"asg_q_{q.id}"
            if q.question_type in ("multiple_choice", "true_false"):
                raw = request.form.get(form_key)
                selected_option = None
                if raw:
                    try:
                        opt_id = int(raw)
                        selected_option = next((o for o in q.options if o.id == opt_id), None)
                    except (TypeError, ValueError):
                        selected_option = None
                db.session.add(AssignmentAnswer(
                    submission_id=sub.id,
                    question_id=q.id,
                    selected_option_id=selected_option.id if selected_option else None,
                    answer_text=None,
                    score=None,
                ))
            else:
                ans_text = (request.form.get(form_key) or "").strip()
                db.session.add(AssignmentAnswer(
                    submission_id=sub.id,
                    question_id=q.id,
                    answer_text=ans_text or None,
                    score=None,
                ))

        db.session.commit()

        flash("Assignment submitted successfully! Awaiting instructor grading.", "success")
        return redirect(url_for("view_assignment_submission", submission_id=sub.id))
    
    @app.route("/student/assignments/submissions/<int:submission_id>")
    @login_required
    def view_assignment_submission(submission_id):
        """
        Show the student's assignment submission and its grade if present.
        """
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        sub = AssignmentSubmission.query.get_or_404(submission_id)

        if sub.student_id != current_user.id:
            flash("Access denied.", "danger")
            return redirect(url_for("home"))

        grade = (
            db.session.query(Grade)
            .filter(Grade.assignment_submission_id == sub.id)
            .first()
        )
        graded = grade is not None

        # Build answers map for easy rendering (load selected_option relationship)
        answers_map = {a.question_id: a for a in sub.answers}
        # Ensure selected_option relationship is loaded
        for answer in answers_map.values():
            if answer.selected_option_id:
                # Load the selected option
                answer.selected_option = AssignmentOption.query.get(answer.selected_option_id)
        questions = (
            AssignmentQuestion.query
            .options(selectinload(AssignmentQuestion.options))
            .filter_by(assignment_id=sub.assignment_id)
            .order_by(AssignmentQuestion.order.asc(), AssignmentQuestion.id.asc())
            .all()
        )
        
        # Create answers list with question objects for template
        answers = []
        for question in questions:
            answer = answers_map.get(question.id)
            if answer:
                answer.question = question  # Add question object to answer
                answers.append(answer)

        return render_template(
            "student/assignment_submission_view.html",
            submission=sub,
            lesson=sub.lesson,
            course=sub.course,
            assignment=sub.assignment,
            graded=graded,
            grade=grade,
            answers=answers,
            questions=questions,
        )

    @app.get("/student/resources/<int:resource_id>/download")
    @login_required
    def student_download_assignment_resource(resource_id):
        """Download assignment resource files"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))
            
        r = AssignmentResource.query.get_or_404(resource_id)
        a = r.assignment

        # must be visible and assignment published
        if not a.is_published or not r.is_visible:
            abort(403)

        # (Optional) ensure user is enrolled in a course containing this lesson
        # If you want stricter access, check CourseLesson -> CourseEnrollment here.

        if r.resource_type != "file" or not r.file_path:
            abort(404)

        p = Path(r.file_path).resolve()
        # Serve from its directory with the filename; protects against path tricks
        return send_from_directory(directory=str(p.parent), path=p.name, as_attachment=True)

    # ======================
    # View a single Lesson (locks enforced)
    # ======================
    @app.route("/student/lessons/<int:lesson_id>")
    @login_required
    def student_view_lesson(lesson_id):
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        lesson = Lesson.query.get_or_404(lesson_id)

        course_with_lesson = _course_for_lesson(lesson_id)
        if not course_with_lesson:
            flash("This lesson is not part of any course.", "danger")
            return redirect(url_for("student_my_courses"))

        if not _is_student_in_classroom_for_course(course_with_lesson.id, current_user.id):
            flash("You do not have access to this lesson. You must be enrolled in a classroom for this course.", "danger")
            return redirect(url_for("student_my_courses"))

        enrollment = CourseEnrollment.query.filter_by(
            course_id=course_with_lesson.id,
            student_id=current_user.id
        ).first()

        if enrollment and getattr(enrollment, "must_reenroll", False):
            flash("You must re-enroll in this course to continue after failing.", "danger")
            return redirect(url_for("student_my_courses"))

        # 🔒 Lock check
        if not is_lesson_unlocked(course_with_lesson.id, current_user.id, lesson):
            flash("This lesson is locked. Complete the previous lesson to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=course_with_lesson.id))

        # Load quiz submission with grade for current student
        quiz_submission = None
        if lesson.quiz:
            quiz_submission = (
                QuizSubmission.query
                .options(selectinload(QuizSubmission.grade))
                .filter_by(quiz_id=lesson.quiz.id, student_id=current_user.id)
                .first()
            )

        return render_template(
            "student/student_view_lesson.html",
            lesson=lesson,
            course_id=course_with_lesson.id,
            quiz_submission=quiz_submission,
            now=datetime.now(),
        )

    # ======================
    # My Classrooms (list & detail)
    # ======================
    @app.route("/student/classrooms")
    @login_required
    def student_my_classrooms():
        """View all classrooms the student is enrolled in"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollments = (
            db.session.query(ClassroomEnrollment, Classroom, Course, User)
            .join(Classroom, ClassroomEnrollment.classroom_id == Classroom.id)
            .join(Course, Classroom.course_id == Course.id)
            .join(User, Classroom.instructor_id == User.id)
            .filter(ClassroomEnrollment.student_id == current_user.id)
            .order_by(Classroom.start_date.desc())
            .all()
        )

        active_classrooms = []
        completed_classrooms = []

        for enrollment, classroom, course, instructor in enrollments:
            item = {
                "enrollment": enrollment,
                "classroom": classroom,
                "course": course,
                "instructor": instructor,
            }
            if classroom.status == "active":
                active_classrooms.append(item)
            elif classroom.status in ["completed", "archived"]:
                completed_classrooms.append(item)

        return render_template(
            "student/my_classrooms.html",
            active_classrooms=active_classrooms,
            completed_classrooms=completed_classrooms,
        )

    @app.route("/student/classrooms/<int:classroom_id>")
    @login_required
    def student_view_classroom(classroom_id):
        """View details of a specific classroom"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollment = ClassroomEnrollment.query.filter_by(
            classroom_id=classroom_id,
            student_id=current_user.id
        ).first()

        if not enrollment:
            flash("You are not enrolled in this classroom.", "danger")
            return redirect(url_for("student_my_classrooms"))

        classroom = Classroom.query.get_or_404(classroom_id)
        course = Course.query.get(classroom.course_id)
        instructor = User.query.get(classroom.instructor_id)

        classmates = (
            db.session.query(User)
            .join(ClassroomEnrollment, ClassroomEnrollment.student_id == User.id)
            .filter(ClassroomEnrollment.classroom_id == classroom_id)
            .order_by(User.first_name, User.last_name)
            .all()
        )

        classroom_lessons = (
            db.session.query(Lesson)
            .join(ClassroomLesson, ClassroomLesson.lesson_id == Lesson.id)
            .filter(
                ClassroomLesson.classroom_id == classroom_id,
                Lesson.status == "approved",
            )
            .order_by(ClassroomLesson.sort_order, Lesson.order, Lesson.id)
            .all()
        )

        return render_template(
            "student/view_classroom.html",
            classroom=classroom,
            course=course,
            instructor=instructor,
            classmates=classmates,
            enrollment=enrollment,
            classroom_lessons=classroom_lessons,
        )

    @app.route("/student/classrooms/<int:classroom_id>/lessons")
    @login_required
    def student_classroom_lessons(classroom_id):
        """View lessons in a specific classroom with progress tracking"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        enrollment = ClassroomEnrollment.query.filter_by(
            classroom_id=classroom_id,
            student_id=current_user.id
        ).first()

        if not enrollment:
            flash("You are not enrolled in this classroom.", "danger")
            return redirect(url_for("student_my_classrooms"))

        classroom = Classroom.query.get_or_404(classroom_id)
        course = Course.query.get(classroom.course_id)

        ordered_lessons = (
            db.session.query(Lesson)
            .join(ClassroomLesson, ClassroomLesson.lesson_id == Lesson.id)
            .filter(
                ClassroomLesson.classroom_id == classroom_id,
                Lesson.status == "approved",
            )
            .order_by(ClassroomLesson.sort_order, Lesson.order, Lesson.id)
            .all()
        )

        unlock_map: dict[int, bool] = {}
        for i, l in enumerate(ordered_lessons):
            unlock_map[l.id] = True if i == 0 else lesson_completed(course.id, current_user.id, ordered_lessons[i - 1])

        total = len(ordered_lessons)
        completed = sum(1 for l in ordered_lessons if lesson_completed(course.id, current_user.id, l))
        progress_pct = int(round((completed / total) * 100)) if total else 0

        return render_template(
            "student/classroom_lessons.html",
            classroom=classroom,
            course=course,
            lessons=ordered_lessons,
            unlock_map=unlock_map,
            progress_pct=progress_pct,
            now=datetime.now(),
        )

    # ======================
    # Progress API (client-side progress bar, dashboards, etc.)
    # ======================
    @app.get("/api/courses/<int:course_id>/progress")
    @login_required
    def api_course_progress(course_id):
        """
        JSON shape:
          {
            id, title, grade,
            lessons: [
              { id, title, has_quiz, has_assignment, completed }
            ]
          }
        NOTE: 'completed' for assessed lessons is based ONLY on a manual Grade (passed=True).
        """
        enrollment = (
            db.session.query(CourseEnrollment)
            .filter_by(course_id=course_id, student_id=current_user.id)
            .first()
        )
        if not enrollment:
            return jsonify({"error": "Not enrolled"}), 403

        lessons_json = []
        for lesson in lessons_in_course(course_id):
            completed = lesson_completed(course_id, current_user.id, lesson)
            lessons_json.append({
                "id": lesson.id,
                "title": lesson.title,
                "has_quiz": bool(lesson.quiz),
                "has_assignment": bool(getattr(lesson, "assignment", None)),
                "completed": bool(completed),
            })

        # Use enrollment.grade if you maintain it elsewhere; otherwise compute mean of graded percents
        grade_value = getattr(enrollment, "grade", None)
        if grade_value is None:
            grade_value = _compute_manual_avg_percent(course_id, current_user.id)

        course = Course.query.get(course_id)
        return jsonify({
            "id": course_id,
            "title": course.title if course else None,
            "grade": grade_value,
            "lessons": lessons_json,
        })
