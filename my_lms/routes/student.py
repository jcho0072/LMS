from flask import render_template, redirect, url_for, flash, request, jsonify, abort
from flask_login import login_required, current_user
from datetime import datetime
from sqlalchemy.orm import selectinload, aliased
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
    Classroom,
    ClassroomEnrollment,
    User,
    Rubric, 
    RubricCriterion, 
    Submission, 
    Grade, 
    GradeItem
)

from .progress import (
    update_enrollment_status,
    course_progress_percent,
    lessons_in_course,
    best_quiz_score,
    is_nonquiz_completed,
    is_lesson_unlocked,
    lesson_completed,
    PASS_THRESHOLD,
)



# -----------------------
# Helpers
# -----------------------
def _compute_grade_avg_of_best(course_id: int, student_id: int) -> float | None:
    """
    Average of BEST score per quiz lesson for this student in this course.
    None if no quiz submissions at all.
    """
    best_per_lesson = (
        db.session.query(
            QuizSubmission.lesson_id,
            func.max(QuizSubmission.score).label("best"),
        )
        .join(Lesson, Lesson.id == QuizSubmission.lesson_id)
        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
        .filter(
            QuizSubmission.course_id == course_id,
            QuizSubmission.student_id == student_id,
            CourseLesson.course_id == course_id,
            Lesson.status == "approved",
            Lesson.quiz.has(),
        )
        .group_by(QuizSubmission.lesson_id)
        .subquery()
    )
    avg_best = db.session.query(func.avg(best_per_lesson.c.best)).scalar()
    return float(round(avg_best, 2)) if avg_best is not None else None


def _build_unlock_map(course_id: int, student_id: int) -> dict[int, bool]:
    """
    For the ordered lessons in this course:
      - lesson[0]: unlocked
      - lesson[i>0]: unlocked iff lesson[i-1] is completed
    """
    ordered = lessons_in_course(course_id)
    unlock = {}
    for i, l in enumerate(ordered):
        if i == 0:
            unlock[l.id] = True
        else:
            unlock[l.id] = lesson_completed(course_id, student_id, ordered[i - 1])
    return unlock


def register_routes(app):
    """
    Student-facing routes: my courses, browse, enroll/drop, lessons, quizzes, progress API.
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

        enrollments = (
            db.session.query(CourseEnrollment, Course)
            .join(Course, CourseEnrollment.course_id == Course.id)
            .filter(CourseEnrollment.student_id == current_user.id)
            .all()
        )

        courses_with_approved_lessons = []
        for enrollment, course in enrollments:
            approved_lessons_count = (
                db.session.query(Lesson)
                .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
                .filter(CourseLesson.course_id == course.id, Lesson.status == "approved")
                .count()
            )
            courses_with_approved_lessons.append((enrollment, course, approved_lessons_count))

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

        my_enrollments = {
            e.course_id: e
            for e in CourseEnrollment.query.filter_by(student_id=current_user.id).all()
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

        if getattr(enrollment, "must_reenroll", False):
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
            "student/course_lessons.html",
            course=course,
            lessons=ordered_lessons,
            enrollment=enrollment,
            progress_pct=progress_pct,   # for the progress bar
            unlock_map=unlock_map,       # to disable buttons in template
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
                flash("You are not enrolled in any course that contains this lesson.", "danger")
                return redirect(url_for("student_my_courses"))

            if getattr(enrollment, "must_reenroll", False):
                flash("You must re-enroll in this course to continue after failing.", "danger")
                return redirect(url_for("student_my_courses"))

            # 🔒 Lock check
            if not is_lesson_unlocked(enrollment.course_id, current_user.id, lesson):
                flash("This quiz is locked. Complete the previous lesson with at least 50% to unlock.", "warning")
                return redirect(url_for("view_course_lessons", course_id=enrollment.course_id))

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
            flash("You are not enrolled in any course that contains this lesson.", "danger")
            return redirect(url_for("student_my_courses"))

        # 🔒 Optional: block submissions on locked lessons too
        if not is_lesson_unlocked(enrollment.course_id, current_user.id, lesson):
            flash("This quiz is locked. Complete the previous lesson with at least 50% to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=enrollment.course_id))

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
                        opt.is_correct and opt.option_text.lower() == answer_value.lower()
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
        score_percentage = round((correct_answers / total_questions) * 100, 2) if total_questions else 0.0

        submission.score = score_percentage
        db.session.commit()

        # Recompute status (course becomes 'pass' only when ALL lessons completed)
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
            flash("You are not enrolled in any course that contains this lesson.", "danger")
            return redirect(url_for("student_my_courses"))

        if getattr(enrollment, "must_reenroll", False):
            flash("You must re-enroll in this course to continue after failing.", "danger")
            return redirect(url_for("student_my_courses"))

        if not is_lesson_unlocked(enrollment.course_id, current_user.id, lesson):
            flash("This lesson is locked. Complete the previous lesson with at least 50% to unlock.", "warning")
            return redirect(url_for("view_course_lessons", course_id=enrollment.course_id))

        return render_template(
            "student/view_lesson.html",
            lesson=lesson,
            course_id=enrollment.course_id,
            now=datetime.now(),
        )

    # -----------------------
    # My Classrooms
    # -----------------------
    @app.route("/student/classrooms")
    @login_required
    def student_my_classrooms():
        """View all classrooms the student is enrolled in"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        # Get all classroom enrollments for this student
        enrollments = (
            db.session.query(ClassroomEnrollment, Classroom, Course, User)
            .join(Classroom, ClassroomEnrollment.classroom_id == Classroom.id)
            .join(Course, Classroom.course_id == Course.id)
            .join(User, Classroom.instructor_id == User.id)
            .filter(ClassroomEnrollment.student_id == current_user.id)
            .order_by(Classroom.start_date.desc())
            .all()
        )

        # Organize classrooms by status
        active_classrooms = []
        completed_classrooms = []
        
        for enrollment, classroom, course, instructor in enrollments:
            item = {
                'enrollment': enrollment,
                'classroom': classroom,
                'course': course,
                'instructor': instructor
            }
            if classroom.status == 'active':
                active_classrooms.append(item)
            elif classroom.status in ['completed', 'archived']:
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

        # Check if student is enrolled in this classroom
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

        # Get all students in this classroom
        classmates = (
            db.session.query(User)
            .join(ClassroomEnrollment, ClassroomEnrollment.student_id == User.id)
            .filter(ClassroomEnrollment.classroom_id == classroom_id)
            .order_by(User.first_name, User.last_name)
            .all()
        )

        # Get lessons included in this classroom (ordered)
        from models import ClassroomLesson
        classroom_lessons = (
            db.session.query(Lesson)
            .join(ClassroomLesson, ClassroomLesson.lesson_id == Lesson.id)
            .filter(
                ClassroomLesson.classroom_id == classroom_id,
                Lesson.status == "approved"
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
            classroom_lessons=classroom_lessons
        )

    @app.route("/student/classrooms/<int:classroom_id>/lessons")
    @login_required
    def student_classroom_lessons(classroom_id):
        """View lessons in a specific classroom with progress tracking"""
        if current_user.role != "student" or current_user.status != "approved":
            flash("Access denied. Approved students only.", "danger")
            return redirect(url_for("home"))

        # Check if student is enrolled in this classroom
        enrollment = ClassroomEnrollment.query.filter_by(
            classroom_id=classroom_id,
            student_id=current_user.id
        ).first()

        if not enrollment:
            flash("You are not enrolled in this classroom.", "danger")
            return redirect(url_for("student_my_classrooms"))

        classroom = Classroom.query.get_or_404(classroom_id)
        course = Course.query.get(classroom.course_id)

        # Get ONLY lessons included in this classroom (ordered)
        from models import ClassroomLesson
        ordered_lessons = (
            db.session.query(Lesson)
            .join(ClassroomLesson, ClassroomLesson.lesson_id == Lesson.id)
            .filter(
                ClassroomLesson.classroom_id == classroom_id,
                Lesson.status == "approved"
            )
            .order_by(ClassroomLesson.sort_order, Lesson.order, Lesson.id)
            .all()
        )

        # Build unlock map based on classroom lessons only
        unlock_map = {}
        for i, lesson in enumerate(ordered_lessons):
            if i == 0:
                unlock_map[lesson.id] = True
            else:
                prev_lesson = ordered_lessons[i - 1]
                unlock_map[lesson.id] = lesson_completed(course.id, current_user.id, prev_lesson)

        # Calculate progress for classroom lessons only
        total = len(ordered_lessons)
        if total == 0:
            progress_pct = 0
        else:
            completed = sum(1 for l in ordered_lessons if lesson_completed(course.id, current_user.id, l))
            progress_pct = int(round((completed / total) * 100))

        return render_template(
            "student/classroom_lessons.html",
            classroom=classroom,
            course=course,
            lessons=ordered_lessons,
            unlock_map=unlock_map,
            progress_pct=progress_pct,
            now=datetime.now(),
        )

    # -----------------------
    # Progress API (for client-side progress bar)
    # -----------------------
    @app.get("/api/courses/<int:course_id>/progress")
    @login_required
    def api_course_progress(course_id):
        """
        Returns JSON:
          { id, title, grade, lessons: [{id,title,has_quiz,completed}] }
        """
        enrollment = (
            db.session.query(CourseEnrollment)
            .filter_by(course_id=course_id, student_id=current_user.id)
            .first()
        )
        if not enrollment:
            return jsonify({"error": "Not enrolled"}), 403
        
        Sub = aliased(Submission)
        Gr  = aliased(Grade)

        lessons_json = []
        for lesson in lessons_in_course(course_id):
            # Completed iff there is a manual grade and it is marked as passed.
            graded = (
                db.session.query(Gr.id)
                .join(Sub, Gr.submission_id == Sub.id)
                .filter(
                    Sub.lesson_id == lesson.id,
                    Sub.student_id == current_user.id,
                )
                .first()
            )
            # You can choose either “graded exists” OR “graded and passed”.
            # AC says progress is determined by manual grading; most teams use pass/fail:
            passed = (
                db.session.query(Gr.passed)
                .join(Sub, Gr.submission_id == Sub.id)
                .filter(Sub.lesson_id == lesson.id, Sub.student_id == current_user.id)
                .scalar()
            )
            completed = bool(passed)  # treat only “passed=True” as completed

            lessons_json.append({
                "id": lesson.id,
                "title": lesson.title,
                "has_quiz": bool(lesson.quiz),
                "completed": completed,
            })


        grade = getattr(enrollment, "grade", None)
        if grade is None:
            # Average percent across all manual grades for lessons in this course
            lesson_ids = [lid for (lid,) in db.session.query(CourseLesson.lesson_id)
                        .filter(CourseLesson.course_id == course_id).all()]
            if lesson_ids:
                avg_percent = (
                    db.session.query(func.avg(Grade.percent))
                    .join(Submission, Grade.submission_id == Submission.id)
                    .filter(
                        Submission.student_id == current_user.id,
                        Submission.lesson_id.in_(lesson_ids)
            )
            .scalar()
        )
        grade = float(round(avg_percent, 2)) if avg_percent is not None else None

        course = Course.query.get(course_id)
        return jsonify({
            "id": course_id,
            "title": course.title if course else None,
            "grade": grade,            # number or null
            "lessons": lessons_json,   # [{id,title,has_quiz,completed}]
        })
    
    @app.route("/student/api/lessons/<int:lesson_id>/my-grade", methods=["GET"])
    @login_required
    def student_my_grade(lesson_id):
        if current_user.role != "student" or current_user.status != "approved":
            abort(403)

        sub = Submission.query.filter_by(lesson_id=lesson_id, student_id=current_user.id).first()
        if not sub:
            return jsonify({"status": "no_submission"}), 200

        grade = Grade.query.filter_by(submission_id=sub.id).first()
        if not grade:
            return jsonify({"status": "not_graded"}), 200

        rows = (db.session.query(GradeItem, RubricCriterion)
                .join(RubricCriterion, RubricCriterion.id == GradeItem.criterion_id)
                .filter(GradeItem.grade_id == grade.id).all())

        return jsonify({
            "status": "graded",
            "total_points": grade.total_points,
            "max_points": grade.max_points,
            "percent": round(grade.percent, 2),
            "passed": grade.passed,
            "feedback": grade.feedback,
            "items": [{
                "criterion_id": rc.id,
                "description": rc.description,
                "max_points": rc.max_points,
                "points": gi.points,
                "comment": gi.comment,
            } for gi, rc in rows]
        }), 200
    
    def progress_for_course(student_id, course_id):
        lesson_ids = [lid for (lid,) in db.session.query(CourseLesson.lesson_id)
                    .filter(CourseLesson.course_id == course_id).all()]
        if not lesson_ids:
            return {"completed": 0, "total": 0, "percent": 0.0}

        graded_count = (db.session.query(Submission.id)
                        .join(Grade, Grade.submission_id == Submission.id)
                        .filter(Submission.student_id == student_id,
                                Submission.lesson_id.in_(lesson_ids))
                        .count())

        total = len(lesson_ids)
        pct = (graded_count / total) * 100 if total else 0.0
        return {"completed": graded_count, "total": total, "percent": pct}


