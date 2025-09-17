from sqlalchemy import func
from models import db, CourseLesson, Lesson, QuizSubmission, CourseEnrollment

PASS_THRESHOLD = 50.0

def update_enrollment_status(course_id: int, student_id: int) -> None:
    """
    Computes a student's course status:
      - 'in_progress' until all quiz lessons are submitted
      - 'pass' if average score >= 50
      - 'fail' if average score < 50  (and sets must_reenroll=True)
    """
    # Check which approved lessons are in this course
    lesson_ids = [
        lid for (lid,) in db.session.query(CourseLesson.lesson_id)
        .join(Lesson, Lesson.id == CourseLesson.lesson_id)
        .filter(CourseLesson.course_id == course_id, Lesson.status == 'approved')
        .all()
    ]
    if not lesson_ids:
        _set_status(course_id, student_id, 'in_progress', must_reenroll=False)
        return

    # Only lessons that actually have a quiz require submission
    quiz_lesson_ids = [
        lid for (lid,) in db.session.query(Lesson.id)
        .filter(Lesson.id.in_(lesson_ids), Lesson.quiz.has())  # ✅ FIXED
        .all()
    ]

    # If there are no quiz lessons, treat as in progress
    if not quiz_lesson_ids:
        _set_status(course_id, student_id, 'in_progress', must_reenroll=False)
        return

    # Submissions made by this student for this course on the required lessons
    subs_q = (db.session.query(QuizSubmission.score)
              .filter(QuizSubmission.course_id == course_id,
                      QuizSubmission.student_id == student_id,
                      QuizSubmission.lesson_id.in_(quiz_lesson_ids)))

    submitted_count = subs_q.count()

    # Still in progress if not all quiz lessons are submitted
    if submitted_count < len(quiz_lesson_ids):
        _set_status(course_id, student_id, 'in_progress', must_reenroll=False)
        return

    # All submitted: compute average score
    avg_score = db.session.query(func.avg(QuizSubmission.score)) \
        .filter(QuizSubmission.course_id == course_id,
                QuizSubmission.student_id == student_id,
                QuizSubmission.lesson_id.in_(quiz_lesson_ids)) \
        .scalar() or 0.0

    if avg_score >= PASS_THRESHOLD:
        _set_status(course_id, student_id, 'pass', must_reenroll=False)
    else:
        _set_status(course_id, student_id, 'fail', must_reenroll=True)


def _set_status(course_id: int, student_id: int, status: str, must_reenroll: bool) -> None:
    enrollment = (db.session.query(CourseEnrollment)
                  .filter_by(course_id=course_id, student_id=student_id)
                  .with_for_update().first())
    if not enrollment:
        return
    changed = (enrollment.status != status) or (enrollment.must_reenroll != must_reenroll)
    if changed:
        enrollment.status = status
        enrollment.must_reenroll = must_reenroll
        db.session.commit()
