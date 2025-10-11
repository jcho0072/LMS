from __future__ import annotations
from sqlalchemy import func, distinct
from sqlalchemy.orm import aliased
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

def _passed_manually(student_id: int, lesson_id: int) -> bool:
    """True iff there exists a manual Grade for this student's Submission on the lesson and it has passed=True."""
    Sub = aliased(Submission)
    Gr  = aliased(Grade)
    passed = (
        db.session.query(Gr.passed)
        .join(Sub, Gr.submission_id == Sub.id)
        .filter(Sub.student_id == student_id, Sub.lesson_id == lesson_id)
        .scalar()
    )
    return bool(passed)


def lesson_completed(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Completion is defined by MANUAL grading only.
    A lesson is completed iff there is a Grade and Grade.passed == True.
    """
    # lesson_id is enough; course_id not strictly needed but kept for signature compatibility
    return _passed_manually(student_id, lesson.id)

def is_lesson_unlocked(course_id: int, student_id: int, lesson: Lesson) -> bool:
    """
    Lesson #1 is unlocked.
    Lesson N>1 unlocks only if lesson N-1 is completed (i.e., passed via manual grade).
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

# -------------------------
# Course progress / status
# -------------------------
def course_completed(course_id: int, student_id: int) -> bool:
    """Course complete when ALL approved lessons are completed."""
    ordered = lessons_in_course(course_id)
    if not ordered:
        return False
    return all(lesson_completed(course_id, student_id, l) for l in ordered)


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
