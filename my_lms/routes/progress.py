from sqlalchemy import func
from models import db, CourseLesson, Lesson, QuizSubmission, CourseEnrollment, LessonCompletion

PASS_THRESHOLD = 50.0

def update_enrollment_status(course_id: int, student_id: int) -> None:
    """
    Computes a student's course status:
      - 'in_progress' until all quiz lessons are submitted
      - 'pass' if average score >= 50
      - 'fail' if average score < 50  (and sets must_reenroll=True)

    "Completed" means:
        - quiz lesson: at least one submission exists, and we'll use the BEST score for averaging
        - non-quiz lesson: a LessonCompletion record exists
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


def quiz_lessons_in_course(course_id: int):
    return (db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == course_id,
                    Lesson.status == 'approved',
                    Lesson.quiz.has())  # only lessons that have a quiz
            .order_by(Lesson.order, Lesson.id)
            .all())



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



def best_quiz_score(course_id: int, student_id: int, lesson_id: int):
    val = (db.session.query(func.max(QuizSubmission.score))
           .filter_by(course_id=course_id, student_id=student_id, lesson_id=lesson_id)
           .scalar())
    return float(val) if val is not None else None



def is_nonquiz_completed(course_id: int, student_id: int, lesson_id: int) -> bool:  # keep this method for lesson types that involve hurdle without any quizzes
    return LessonCompletion.query.filter_by(
        course_id=course_id, student_id=student_id, lesson_id=lesson_id
    ).first() is not None



def lesson_completed_with_hurdle(course_id: int, student_id: int, lesson: Lesson) -> bool:
    # assume caller passes only lessons with a quiz
    best = best_quiz_score(course_id, student_id, lesson.id)
    return best is not None and best >= PASS_THRESHOLD



def lessons_in_course(course_id: int):
    return (db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == course_id, Lesson.status == 'approved')
            .order_by(Lesson.order, Lesson.id)
            .all())
