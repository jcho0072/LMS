# progress.py
from __future__ import annotations

from typing import List, Optional
from sqlalchemy import func

from models import (
    db,
    Lesson,
    CourseLesson,
    CourseEnrollment,
    LessonCompletion,
    QuizSubmission,
    AssignmentSubmission,
    Grade,
)

# ---------------------------------------------------------------------------
# Constants (kept for compatibility with existing imports/templates)
# ---------------------------------------------------------------------------
# NOTE: Not used to decide completion anymore; completion relies on manual Grade.
PASS_THRESHOLD = 50.0


# ---------------------------------------------------------------------------
# Lesson sets / ordering
# ---------------------------------------------------------------------------
def lessons_in_course(course_id: int) -> List[Lesson]:
    """Return approved lessons for a course in deterministic order."""
    return (
        db.session.query(Lesson)
        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
        .filter(CourseLesson.course_id == course_id, Lesson.status == "approved")
        .order_by(Lesson.order, Lesson.id)
        .all()
    )


def quiz_lessons_in_course(course_id: int) -> List[Lesson]:
    """Return approved *quiz* lessons for a course in deterministic order."""
    return (
        db.session.query(Lesson)
        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
        .filter(
            CourseLesson.course_id == course_id,
            Lesson.status == "approved",
            Lesson.quiz.has(),
        )
        .order_by(Lesson.order, Lesson.id)
        .all()
    )


# ---------------------------------------------------------------------------
# Legacy analytics (NOT used for completion)
# ---------------------------------------------------------------------------
def best_quiz_score(course_id: int, student_id: int, lesson_id: int) -> Optional[float]:
    """
    Legacy helper for dashboards: highest auto-calculated score on QuizSubmission.
    NOT used for completion in manual-grading mode.
    """
    val = (
        db.session.query(func.max(QuizSubmission.score))
        .filter_by(course_id=course_id, student_id=student_id, lesson_id=lesson_id)
        .scalar()
    )
    return float(val) if val is not None else None


# ---------------------------------------------------------------------------
# Completion primitives (strictly manual-grade based for assessed lessons)
# ---------------------------------------------------------------------------
def has_passing_quiz_grade(course_id: int, student_id: int, lesson_id: int) -> bool:
    """
    True iff there exists a QuizSubmission for (student, lesson, course)
    with an associated Grade where passed=True.
    """
    q = (
        db.session.query(Grade.id)
        .join(QuizSubmission, Grade.quiz_submission_id == QuizSubmission.id)
        .filter(
            QuizSubmission.course_id == course_id,
            QuizSubmission.student_id == student_id,
            QuizSubmission.lesson_id == lesson_id,
            Grade.passed.is_(True),
        )
        .limit(1)
    )
    return db.session.query(q.exists()).scalar()


def has_passing_assignment_grade(course_id: int, student_id: int, lesson_id: int) -> bool:
    """
    True iff there exists an AssignmentSubmission for (student, lesson, course)
    with an associated Grade where passed=True.
    """
    q = (
        db.session.query(Grade.id)
        .join(AssignmentSubmission, Grade.assignment_submission_id == AssignmentSubmission.id)
        .filter(
            AssignmentSubmission.course_id == course_id,
            AssignmentSubmission.student_id == student_id,
            AssignmentSubmission.lesson_id == lesson_id,
            Grade.passed.is_(True),
        )
        .limit(1)
    )
    return db.session.query(q.exists()).scalar()


def is_nonassessed_completed(course_id: int, student_id: int, lesson_id: int) -> bool:
    """
    Non-assessed lessons (no quiz, no assignment) are completed when a LessonCompletion row exists.
    """
    return (
        LessonCompletion.query.filter_by(
            course_id=course_id, student_id=student_id, lesson_id=lesson_id
        ).first()
        is not None
    )


def lesson_completed(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Unified completion check per lesson:
      - If lesson has quiz only     -> require passing manual Grade on a QuizSubmission.
      - If lesson has assignment only -> require passing manual Grade on an AssignmentSubmission.
      - If lesson has BOTH          -> require passing grades on BOTH paths.
      - If neither (pure content)   -> require LessonCompletion row.
    """
    has_quiz = bool(lesson.quiz)
    # Using relationship added in your updated models.py
    has_assignment = bool(getattr(lesson, "assignment", None))

    if has_quiz and not has_assignment:
        return has_passing_quiz_grade(course_id, student_id, lesson.id)

    if has_assignment and not has_quiz:
        return has_passing_assignment_grade(course_id, student_id, lesson.id)

    if has_quiz and has_assignment:
        # Stricter interpretation: both assessed components must be passed.
        # If you prefer "either one suffices", change `and` to `or`.
        return (
            has_passing_quiz_grade(course_id, student_id, lesson.id)
            and has_passing_assignment_grade(course_id, student_id, lesson.id)
        )

    # Pure content lesson
    return is_nonassessed_completed(course_id, student_id, lesson.id)


def is_lesson_unlocked(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Unlocking rule:
      - First lesson is always unlocked.
      - Lesson N>1 unlocks only if lesson N-1 is completed (using the rules above).
    """
    ordered = lessons_in_course(course_id)
    try:
        idx = next(i for i, l in enumerate(ordered) if l.id == lesson.id)
    except StopIteration:
        return False  # lesson not in this course

    if idx == 0:
        return True

    prev_lesson = ordered[idx - 1]
    return lesson_completed(course_id, student_id, prev_lesson)


# ---------------------------------------------------------------------------
# Course progress / status
# ---------------------------------------------------------------------------
def course_completed(course_id: int, student_id: int) -> bool:
    """
    A course is completed when *all* approved lessons are completed.
    (For assessed lessons, completion depends on manual grades.)
    """
    ordered = lessons_in_course(course_id)
    if not ordered:
        return False
    return all(lesson_completed(course_id, student_id, l) for l in ordered)


def course_progress_percent(course_id: int, student_id: int) -> int:
    """
    Percentage of lessons completed, rounded to an integer.
    """
    ordered = lessons_in_course(course_id)
    total = len(ordered)
    if total == 0:
        return 0
    completed = sum(1 for l in ordered if lesson_completed(course_id, student_id, l))
    return int(round((completed / total) * 100))


def update_enrollment_status(course_id: int, student_id: int) -> None:
    """
    Enrollment status:
      - 'pass'        when all lessons are completed (based on manual grades and/or content completion)
      - 'in_progress' otherwise
    """
    enrollment = (
        db.session.query(CourseEnrollment)
        .filter_by(course_id=course_id, student_id=student_id)
        .with_for_update()
        .first()
    )
    if not enrollment:
        return

    new_status = "pass" if course_completed(course_id, student_id) else "in_progress"
    if enrollment.status != new_status:
        enrollment.status = new_status
        db.session.commit()
