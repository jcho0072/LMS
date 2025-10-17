from flask import Blueprint, render_template, redirect, url_for, request, flash, abort
from flask_login import login_required, current_user
from models import db, QuizSubmission, QuizAnswer, Lesson, CourseEnrollment
from routes.progress import update_enrollment_status, PASS_THRESHOLD

bp = Blueprint("grading", __name__, url_prefix="/instructor/grading")

def _assert_instructor_of_lesson(lesson_id: int):
    lesson = Lesson.query.get_or_404(lesson_id)
    if current_user.role != "instructor" or lesson.instructor_id != current_user.id:
        abort(403)
    return lesson

@bp.get("/submission/<int:submission_id>")
@login_required
def grade_submission(submission_id):
    sub = QuizSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)
    return render_template("instructor/grade_quiz.html", submission=sub, lesson=lesson)

@bp.post("/submission/<int:submission_id>")
@login_required
def save_grade(submission_id):
    sub = QuizSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)

    # Optional per-answer correctness toggles from form: answer_<id>=on/off
    for ans in sub.answers:
        val = request.form.get(f"answer_{ans.id}")
        if val is not None:
            ans.is_correct = (val == "on")

    # Numeric score percent
    try:
        score = float(request.form.get("score_percent", "").strip())
        score = max(0.0, min(100.0, score))
    except Exception:
        flash("Invalid score.", "danger")
        return redirect(url_for("grading.grade_submission", submission_id=sub.id))

    sub.score = score
    db.session.commit()

    # Update course enrollment progress/status AFTER grading
    update_enrollment_status(course_id=sub.course_id, student_id=sub.student_id)

    flash("Submission graded and progress updated.", "success")
    return redirect(url_for("grading.grade_submission", submission_id=sub.id))
