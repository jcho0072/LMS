from flask import Blueprint, render_template, redirect, url_for, request, flash, abort
from flask_login import login_required, current_user
from models import db, QuizSubmission, QuizAnswer, Lesson, CourseEnrollment, AssignmentSubmission, AssignmentAnswer, Grade
from routes.progress import update_enrollment_status, PASS_THRESHOLD
from sqlalchemy.orm import selectinload
from datetime import datetime, timezone
import pytz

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

    total_score = 0.0
    max_total_score = 0.0

    # Grade each answer individually
    for ans in sub.answers:
        score_key = f"score_{ans.id}"
        feedback_key = f"feedback_{ans.id}"
        
        try:
            score = float(request.form.get(score_key, 0))
            score = max(0.0, score)  # Ensure non-negative
        except (ValueError, TypeError):
            score = 0.0
            
        feedback = request.form.get(feedback_key, "").strip()
        
        ans.score = score
        ans.feedback = feedback if feedback else None
        
        # Get max points from question
        question = ans.question
        max_points = getattr(question, 'max_points', 5.0)
        
        total_score += score
        max_total_score += max_points

    # Calculate percentage score
    if max_total_score > 0:
        percentage_score = (total_score / max_total_score) * 100
    else:
        percentage_score = 0.0

    sub.score = percentage_score
    
    # Create or update Grade record for quiz
    grade = Grade.query.filter_by(quiz_submission_id=sub.id).first()
    if not grade:
        grade = Grade(
            quiz_submission_id=sub.id,
            graded_by=current_user.id,
            graded_at=datetime.now(timezone.utc)
        )
        db.session.add(grade)
    
    # Update grade totals
    grade.total_points = total_score
    grade.max_points = max_total_score
    grade.percent = percentage_score
    
    # Determine if passed (use lesson pass_percent or default 50%)
    pass_threshold = lesson.pass_percent or 50.0
    grade.passed = percentage_score >= pass_threshold
    
    db.session.commit()

    # Update course enrollment progress/status AFTER grading
    update_enrollment_status(course_id=sub.course_id, student_id=sub.student_id)

    flash("Quiz graded successfully!", "success")
    return redirect(url_for("grading.grade_submission", submission_id=sub.id))

# Assignment grading functions
@bp.get("/assignment/<int:submission_id>")
@login_required
def grade_assignment_submission(submission_id):
    """Grade an assignment submission"""
    sub = AssignmentSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)
    
    # Load answers with questions
    answers = (
        AssignmentAnswer.query
        .options(selectinload(AssignmentAnswer.question))
        .filter_by(submission_id=sub.id)
        .order_by(AssignmentAnswer.question_id)
        .all()
    )
    
    return render_template("instructor/grade_assignment_submission.html", 
                         submission=sub, lesson=lesson, answers=answers)

@bp.post("/assignment/<int:submission_id>")
@login_required
def save_assignment_grade(submission_id):
    """Save assignment grades and feedback"""
    sub = AssignmentSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)
    
    # Check if grades are already published
    if sub.grade and sub.grade.is_published:
        flash("Cannot modify grades that have been published. Once published, grades are permanent.", "danger")
        return redirect(url_for("grading.grade_assignment_submission", submission_id=sub.id))
    
    # Get all answers for this submission
    answers = AssignmentAnswer.query.filter_by(submission_id=sub.id).all()
    
    total_score = 0.0
    max_total_score = 0.0
    
    # Update each answer with score and feedback
    for answer in answers:
        score_key = f"score_{answer.id}"
        feedback_key = f"feedback_{answer.id}"
        
        try:
            score = float(request.form.get(score_key, 0))
            score = max(0.0, score)  # Ensure non-negative
        except (ValueError, TypeError):
            score = 0.0
            
        feedback = request.form.get(feedback_key, "").strip()
        
        answer.score = score
        answer.feedback = feedback if feedback else None
        
        total_score += score
        max_total_score += answer.question.max_points
    
    # Create or update Grade record
    grade = Grade.query.filter_by(assignment_submission_id=sub.id).first()
    if not grade:
        grade = Grade(
            assignment_submission_id=sub.id,
            graded_by=current_user.id,
            graded_at=datetime.now(timezone.utc)
        )
        db.session.add(grade)
    
    # Update grade totals
    grade.total_points = total_score
    grade.max_points = max_total_score
    grade.percent = (total_score / max_total_score * 100) if max_total_score > 0 else 0.0
    
    # Determine if passed (use lesson pass_percent or default 50%)
    pass_threshold = lesson.pass_percent or 50.0
    grade.passed = grade.percent >= pass_threshold
    
    db.session.commit()
    
    flash("Assignment graded successfully!", "success")
    return redirect(url_for("grading.grade_assignment_submission", submission_id=sub.id))

@bp.post("/assignment/<int:submission_id>/publish")
@login_required
def publish_assignment_grades(submission_id):
    """Publish assignment grades (make visible to students)"""
    sub = AssignmentSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)
    
    grade = Grade.query.filter_by(assignment_submission_id=sub.id).first()
    if not grade:
        flash("No grades found to publish.", "danger")
        return redirect(url_for("grading.grade_assignment_submission", submission_id=sub.id))
    
    grade.is_published = True
    grade.published_at = datetime.now(timezone.utc)
    db.session.commit()
    
    flash("Grades published successfully! Students can now see their grades.", "success")
    return redirect(url_for("grading.grade_assignment_submission", submission_id=sub.id))

@bp.post("/assignment/<int:submission_id>/unpublish")
@login_required
def unpublish_assignment_grades(submission_id):
    """Unpublish assignment grades (hide from students) - DISABLED"""
    sub = AssignmentSubmission.query.get_or_404(submission_id)
    lesson = _assert_instructor_of_lesson(sub.lesson_id)
    
    # Once published, grades cannot be unpublished
    flash("Grades cannot be unpublished once they have been published. This ensures grade integrity.", "danger")
    return redirect(url_for("grading.grade_assignment_submission", submission_id=sub.id))
