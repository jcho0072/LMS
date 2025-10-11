from __future__ import annotations
from sqlalchemy import func, distinct
from models import (
    db,
    Course,
    CourseEnrollment,
    Lesson,
    CourseLesson,
    QuizSubmission,
    LessonCompletion,
    Submission, 
    Grade, 
)

PASS_THRESHOLD = 50.0  # hurdle

# -------------------------
# Lesson sets / ordering
# -------------------------
def lessons_in_course(course_id: int) -> list[Lesson]:
    """Approved lessons in deterministic course order."""
    return (
        db.session.query(Lesson)
        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
        .filter(CourseLesson.course_id == course_id, Lesson.status == "approved")
        .order_by(Lesson.order, Lesson.id)
        .all()
    )

def quiz_lessons_in_course(course_id: int) -> list[Lesson]:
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

# -------------------------
# Completion primitives
# -------------------------
def best_quiz_score(course_id: int, student_id: int, lesson_id: int) -> float | None:
    """Best submission score (%) for a given quiz lesson."""
    val = (
        db.session.query(func.max(QuizSubmission.score))
        .filter_by(course_id=course_id, student_id=student_id, lesson_id=lesson_id)
        .scalar()
    )
    return float(val) if val is not None else None

def is_nonquiz_completed(course_id: int, student_id: int, lesson_id: int) -> bool:
    """Non-quiz lesson: completed when a LessonCompletion row exists."""
    return (
        LessonCompletion.query.filter_by(
            course_id=course_id, student_id=student_id, lesson_id=lesson_id
        ).first()
        is not None
    )

def lesson_completed(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Unified completion check per lesson:
      - quiz: best score >= PASS_THRESHOLD
      - non-quiz: LessonCompletion exists
    """
    if lesson.quiz:
        best = best_quiz_score(course_id, student_id, lesson.id)
        return (best is not None) and (best >= PASS_THRESHOLD)
    return is_nonquiz_completed(course_id, student_id, lesson.id)

def is_lesson_unlocked(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Lesson #1 is unlocked.
    Lesson N>1 unlocks only if lesson N-1 is completed (≥50 for quiz; completion row for non-quiz).
    """
    ordered = lessons_in_course(course_id)
    try:
        idx = next(i for i, l in enumerate(ordered) if l.id == lesson.id)
    except StopIteration:
        return False  # lesson not in course
    if idx == 0:
        return True
    prev_lesson = ordered[idx - 1]
    return lesson_completed(course_id, student_id, prev_lesson)

# -------------------------
# Course progress / status
# -------------------------
def course_completed(course_id: int, student_id: int) -> bool:
    """Course complete when ALL approved lessons are completed."""
    ordered = lessons_in_course(course_id)
    if not ordered:
        return False
    return all(lesson_completed(course_id, student_id, l) for l in ordered)

def progress_for_course(student_id: int, course_id: int) -> dict:
    lesson_ids = [lid for (lid,) in db.session.query(CourseLesson.lesson_id)
                  .filter(CourseLesson.course_id == course_id).all()]
    if not lesson_ids:
        return {"completed": 0, "total": 0, "percent": 0.0}

    graded_passed = (
        db.session.query(Submission.id)
        .join(Grade, Grade.submission_id == Submission.id)
        .filter(
            Submission.student_id == student_id,
            Submission.lesson_id.in_(lesson_ids),
            Grade.passed.is_(True),
        )
        .count()
    )

    total = len(lesson_ids)
    pct = (graded_passed / total) * 100 if total else 0.0
    return {"completed": graded_passed, "total": total, "percent": pct}


def course_progress_percent(course_id: int, student_id: int) -> int:
    """% completed = (# completed lessons / total lessons) * 100."""
    ordered = lessons_in_course(course_id)
    total = len(ordered)
    if total == 0:
        return 0
    completed = sum(1 for l in ordered if lesson_completed(course_id, student_id, l))
    return int(round((completed / total) * 100))

def update_enrollment_status(course_id: int, student_id: int) -> None:
    """
    Status:
      - 'pass'        when all lessons are completed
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
