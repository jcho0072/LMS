# models.py
from __future__ import annotations

from datetime import datetime
import secrets
import string

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint, UniqueConstraint, func, text
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def _gen_classroom_code(n: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))


# -----------------------------------------------------------------------------
# Core models
# -----------------------------------------------------------------------------
class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(10))
    first_name = db.Column(db.String(64), nullable=False)
    last_name = db.Column(db.String(64), nullable=False)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128))
    role = db.Column(db.String(20), default="student")  # student | instructor | admin
    status = db.Column(db.String(20))  # pending | approved | rejected

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    def __repr__(self) -> str:
        return f"<User {self.username} - {self.full_name}>"


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    credits = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(
        db.DateTime,
        default=db.func.current_timestamp(),
        onupdate=db.func.current_timestamp(),
    )
    status = db.Column(
        db.String(20), default="draft"
    )  # draft|pending|approved|rejected|archived
    instructor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    published_at = db.Column(db.DateTime)
    archived_at = db.Column(db.DateTime)

    instructor = db.relationship("User", backref=db.backref("courses_taught", lazy=True))
    students = db.relationship(
        "User",
        secondary="course_enrollments",
        backref=db.backref("courses_enrolled", lazy=True),
    )
    lessons = db.relationship(
        "Lesson",
        secondary="course_lessons",
        backref=db.backref("courses", lazy=True),
    )

    def __repr__(self) -> str:
        return f"<Course {self.title} ({self.credits} credits)>"


class CourseEnrollment(db.Model):
    __tablename__ = "course_enrollments"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    enrolled_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    grade = db.Column(db.Integer, nullable=True)

    status = db.Column(
        db.String(20), nullable=False, default="in_progress"
    )  # in_progress | pass | fail
    must_reenroll = db.Column(db.Boolean, nullable=False, default=False)

    __table_args__ = (
        db.UniqueConstraint("course_id", "student_id", name="_course_student_uc"),
    )


class CourseLesson(db.Model):
    __tablename__ = "course_lessons"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(
        db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    lesson_id = db.Column(
        db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False
    )
    added_at = db.Column(db.DateTime, default=db.func.current_timestamp())

    __table_args__ = (
        db.UniqueConstraint("course_id", "lesson_id", name="_course_lesson_uc"),
    )


class Lesson(db.Model):
    __tablename__ = "lessons"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    credits = db.Column(db.Integer, nullable=False, default=1)
    description = db.Column(db.Text, nullable=False)
    content = db.Column(db.Text)
    video_url = db.Column(db.String(500))
    file_path = db.Column(db.String(500))
    order = db.Column(db.Integer, default=0)
    deadline = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    status = db.Column(db.String(20), default="pending")  # pending|approved|rejected
    published_at = db.Column(db.DateTime(timezone=True))
    archived_at = db.Column(db.DateTime(timezone=True))
    original_version_id = db.Column(db.Integer, db.ForeignKey("lessons.id"))
    instructor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    grading_policy = db.Column(
        db.Enum("auto_quiz", "manual_rubric", "mixed", name="lesson_grading_policy"),
        nullable=False,
        server_default="manual_rubric",
    )
    pass_percent = db.Column(db.Float, nullable=True)
    
    # Read-only mode
    is_readonly = db.Column(db.Boolean, nullable=False, server_default=text("FALSE"))

    instructor = db.relationship("User", backref=db.backref("lessons_created", lazy=True))

    # One-to-one convenience relationships (quiz, rubric)
    quiz = db.relationship("Quiz", backref="lesson", uselist=False, cascade="all, delete-orphan")
    rubric = db.relationship("Rubric", back_populates="lesson", uselist=False)

    # One-to-many: a lesson can have zero or more assignments
    assignments = db.relationship(
        "Assignment",
        back_populates="lesson",
        cascade="all, delete-orphan",
        lazy=True,
        order_by="Assignment.created_at.asc()",
    )

    @property
    def assignment(self):
        """Backward-compat: return the first assignment if present (else None)."""
        return self.assignments[0] if getattr(self, "assignments", None) else None

    __table_args__ = (
        CheckConstraint("credits BETWEEN 1 AND 6", name="ck_lesson_credits_range"),
    )

    def __repr__(self) -> str:
        return f"<Lesson {self.title}>"


# -----------------------------------------------------------------------------
# Quiz
# -----------------------------------------------------------------------------
class Quiz(db.Model):
    __tablename__ = "quizzes"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    lesson_id = db.Column(
        db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False
    )
    max_attempts = db.Column(db.Integer) # this should be 1, student can only reattempt in another classroom 

    questions = db.relationship(
        "QuizQuestion", backref="quiz", lazy=True, cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Quiz {self.title}>"


class QuizQuestion(db.Model):
    __tablename__ = "quiz_questions"

    id = db.Column(db.Integer, primary_key=True)
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(
        db.Enum(
            "short_answer",
            "free_text",
            "multiple_choice",
            "true_false",
            name="quiz_question_type",
        ),
        nullable=False,
        server_default="short_answer",
    )
    max_points = db.Column(db.Float, nullable=False, default=5.0)
    word_limit = db.Column(db.Integer)  # For short_answer questions
    order = db.Column(db.Integer, nullable=False, default=0)
    quiz_id = db.Column(
        db.Integer, db.ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False
    )

    options = db.relationship(
        "QuizOption", backref="question", lazy=True, cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("max_points >= 0", name="ck_quiz_q_points_nonneg"),
        CheckConstraint("word_limit IS NULL OR word_limit > 0", name="ck_quiz_q_word_limit_positive"),
    )

    def __repr__(self) -> str:
        return f"<QuizQuestion {self.question_text[:50]}...>"


class QuizOption(db.Model):
    __tablename__ = "quiz_options"

    id = db.Column(db.Integer, primary_key=True)
    option_text = db.Column(db.String(500), nullable=False)
    is_correct = db.Column(db.Boolean, default=False)
    question_id = db.Column(
        db.Integer, db.ForeignKey("quiz_questions.id", ondelete="CASCADE"), nullable=False
    )

    def __repr__(self) -> str:
        return f"<QuizOption {self.option_text[:50]}...>"


class QuizSubmission(db.Model):
    """
    Student attempt for a quiz. Completion is decided by manual Grade.
    """
    __tablename__ = "quiz_submissions"

    id = db.Column(db.Integer, primary_key=True)
    score = db.Column(db.Float)  # legacy/preview; not used for completion

    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False)

    status = db.Column(
        db.Enum("draft", "submitted", "graded", name="quiz_submission_status"),
        nullable=False,
        server_default="draft",
    )
    attempt_no = db.Column(db.Integer, nullable=False, server_default="1")
    submitted_at = db.Column(db.DateTime(timezone=True), default=db.func.current_timestamp())
    graded_at = db.Column(db.DateTime(timezone=True))
    graded_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    total_score = db.Column(db.Float, nullable=False, server_default="0")

    student = db.relationship(
        "User",
        foreign_keys=[student_id],
        backref=db.backref("quiz_submissions", lazy=True),
    )
    grader = db.relationship("User", foreign_keys=[graded_by])
    quiz = db.relationship("Quiz", backref=db.backref("submissions", lazy=True))
    lesson = db.relationship("Lesson", backref=db.backref("quiz_submissions", lazy=True))
    course = db.relationship("Course", backref=db.backref("quiz_submissions", lazy=True))

    answers = db.relationship("QuizAnswer", backref="submission", lazy=True, cascade="all, delete-orphan")

    # one-to-one Grade
    grade = db.relationship(
        "Grade",
        back_populates="quiz_submission",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("quiz_id", "student_id", "attempt_no", name="uq_quiz_submission_attempt"),
        CheckConstraint("attempt_no >= 1", name="ck_quiz_attempt_no"),
    )

    def __repr__(self) -> str:
        return f"<QuizSubmission id={self.id} student={self.student_id} lesson={self.lesson_id}>"


class QuizAnswer(db.Model):
    __tablename__ = "quiz_answers"

    id = db.Column(db.Integer, primary_key=True)
    answer_value = db.Column(db.String(500))
    option_text = db.Column(db.String(500))
    is_correct = db.Column(db.Boolean)
    score = db.Column(db.Float)
    feedback = db.Column(db.Text)

    submission_id = db.Column(
        db.Integer,
        db.ForeignKey("quiz_submissions.id", ondelete="CASCADE"),
        nullable=False,
    )
    question_id = db.Column(
        db.Integer, db.ForeignKey("quiz_questions.id", ondelete="CASCADE"), nullable=False
    )

    answer_text = db.Column(db.Text)      # no word limit
    score = db.Column(db.Float)           # nullable until graded
    feedback = db.Column(db.Text)

    question = db.relationship("QuizQuestion", backref=db.backref("answers", lazy=True))

    __table_args__ = (
        CheckConstraint("score IS NULL OR score >= 0", name="ck_quiz_answer_score_nonneg"),
    )

    def __repr__(self) -> str:
        return f"<QuizAnswer {self.answer_value} - {'Correct' if self.is_correct else 'Incorrect'}>"


class LessonCompletion(db.Model):
    """
    For non-assessed lessons that can be completed by a simple action.
    """
    __tablename__ = "lesson_completions"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)

    __table_args__ = (
        db.UniqueConstraint("student_id", "course_id", "lesson_id", name="uq_completion_triplet"),
    )


# -----------------------------------------------------------------------------
# Assignment
# -----------------------------------------------------------------------------
class Assignment(db.Model):
    __tablename__ = "assignments"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(
        db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lesson = db.relationship("Lesson", back_populates="assignments")

    description = db.Column(db.Text)                # instructions for students
    instructional_notes = db.Column(db.Text)       # instructor notes (not visible to students)
    allow_file = db.Column(db.Boolean, default=True)
    grading_mode = db.Column(db.String(20), default="manual")  # 'manual' enforced
    instructional_notes = db.Column(db.Text)          # used by routes

    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(
        db.DateTime,
        default=db.func.current_timestamp(),
        onupdate=db.func.current_timestamp(),
    )

    is_published = db.Column(db.Boolean, nullable=False, server_default=text("FALSE"))
    
    # Marker rubric (file upload)
    marker_rubric_path = db.Column(db.String(500))  # Path to uploaded marker rubric file

    questions = db.relationship(
        "AssignmentQuestion",
        backref="assignment",
        cascade="all, delete-orphan",
        lazy=True,
        order_by="AssignmentQuestion.order",
    )

    def __repr__(self) -> str:
        return f"<Assignment lesson_id={self.lesson_id}>"
    

class AssignmentResource(db.Model):
    __tablename__ = "assignment_resources"

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(
        db.Integer, db.ForeignKey("assignments.id", ondelete="CASCADE"),
        nullable=False, index=True
    )

    # 'link' -> use url, 'file' -> use file_path, 'note' -> use body
    resource_type = db.Column(
        db.Enum("link", "file", "note", name="assignment_resource_type"),
        nullable=False, server_default="note"
    )

    title = db.Column(db.String(200), nullable=True)
    body = db.Column(db.Text)            # rich/long instructional notes (optional)
    url = db.Column(db.String(1000))     # for reading list links
    file_path = db.Column(db.String(500))# for uploaded files
    sort_order = db.Column(db.Integer, nullable=False, server_default="0")

    is_visible = db.Column(db.Boolean, nullable=False, server_default=text("TRUE"))

    assignment = db.relationship("Assignment", backref=db.backref(
        "resources", cascade="all, delete-orphan", order_by="AssignmentResource.sort_order", lazy=True
    ))



class AssignmentQuestion(db.Model):
    __tablename__ = "assignment_questions"

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(
        db.Integer, db.ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prompt = db.Column(db.Text, nullable=False)
    max_points = db.Column(db.Float, nullable=False, default=5.0)
    model_answer = db.Column(db.Text)
    order = db.Column(db.Integer, nullable=False, default=0)

    question_type = db.Column(
        db.Enum("free_text", "multiple_choice", "true_false", name="assignment_question_type"),
        nullable=False, server_default="free_text"
    )

    __table_args__ = (
        CheckConstraint("max_points >= 0", name="ck_assignment_q_points_nonneg"),
    )

class AssignmentOption(db.Model):
    __tablename__ = "assignment_options"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(
        db.Integer, db.ForeignKey("assignment_questions.id", ondelete="CASCADE"),
        nullable=False, index=True
    )
    option_text = db.Column(db.String(500), nullable=False)
    is_correct = db.Column(db.Boolean, nullable=False, server_default=text("FALSE"))
    sort_order = db.Column(db.Integer, nullable=False, server_default="0")

    question = db.relationship("AssignmentQuestion", backref=db.backref(
        "options", cascade="all, delete-orphan", order_by="AssignmentOption.sort_order", lazy=True
    ))


class AssignmentSubmission(db.Model):
    __tablename__ = "assignment_submissions"

    id = db.Column(db.Integer, primary_key=True)
    submitted_at = db.Column(db.DateTime, default=db.func.current_timestamp())

    assignment_id = db.Column(
        db.Integer, db.ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    lesson_id = db.Column(
        db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id = db.Column(
        db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    file_path = db.Column(db.String(500))  # optional uploaded file path

    assignment = db.relationship("Assignment", backref=db.backref("submissions", lazy=True))
    lesson = db.relationship("Lesson", backref=db.backref("assignment_submissions", lazy=True))
    course = db.relationship("Course", backref=db.backref("assignment_submissions", lazy=True))
    student = db.relationship("User", backref=db.backref("assignment_submissions", lazy=True))

    answers = db.relationship(
        "AssignmentAnswer", backref="submission", cascade="all, delete-orphan", lazy=True
    )

    # one-to-one Grade
    grade = db.relationship(
        "Grade",
        back_populates="assignment_submission",
        uselist=False,
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    def __repr__(self) -> str:
        return f"<AssignmentSubmission id={self.id} student={self.student_id} lesson={self.lesson_id}>"


class AssignmentAnswer(db.Model):
    __tablename__ = "assignment_answers"

    id = db.Column(db.Integer, primary_key=True)

    submission_id = db.Column(
        db.Integer, db.ForeignKey("assignment_submissions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id = db.Column(
        db.Integer, db.ForeignKey("assignment_questions.id", ondelete="CASCADE"), nullable=False, index=True
    )


    selected_option_id = db.Column(
        db.Integer, db.ForeignKey("assignment_options.id", ondelete="SET NULL"),
        nullable=True, index=True
    )

    selected_option = db.relationship("AssignmentOption")

    answer_text = db.Column(db.Text)  # student response (short/long text)
    score = db.Column(db.Float)       # manual score per question
    feedback = db.Column(db.Text)     # instructor feedback for this answer

    question = db.relationship("AssignmentQuestion", backref=db.backref("answers", lazy=True))

    def __repr__(self) -> str:
        return f"<AssignmentAnswer q={self.question_id} sub={self.submission_id}>"


# -----------------------------------------------------------------------------
# Classroom
# -----------------------------------------------------------------------------
class Classroom(db.Model):
    __tablename__ = "classrooms"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(16), unique=True, index=True, nullable=False, default=_gen_classroom_code)

    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    instructor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(120))

    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.DateTime(timezone=True), nullable=False)
    duration_weeks = db.Column(db.Integer, nullable=False)

    status = db.Column(
        db.Enum("draft", "active", "completed", "archived", name="classroom_status"),
        nullable=False,
        default="draft",
    )

    created_at = db.Column(db.DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    course = db.relationship("Course", backref="classrooms")
    lessons = db.relationship("ClassroomLesson", cascade="all, delete-orphan", back_populates="classroom")
    enrollments = db.relationship("ClassroomEnrollment", cascade="all, delete-orphan", back_populates="classroom")

    __table_args__ = (
        CheckConstraint("end_date > start_date", name="ck_classrooms_end_after_start"),
    )


class ClassroomLesson(db.Model):
    __tablename__ = "classroom_lessons"

    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id", ondelete="CASCADE"), primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), primary_key=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    classroom = db.relationship("Classroom", back_populates="lessons")
    lesson = db.relationship("Lesson")


class ClassroomEnrollment(db.Model):
    __tablename__ = "classroom_enrollments"

    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id", ondelete="CASCADE"), primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)

    role = db.Column(db.Enum("student", "ta", name="classroom_role"), nullable=False, server_default="student")
    status = db.Column(db.String(20), nullable=False, server_default="active")  # active|failed|completed|dropped
    must_reenroll = db.Column(db.Boolean, nullable=False, server_default=text("FALSE"))
    enrolled_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)
    active = db.Column(db.Boolean, nullable=False, server_default=text("TRUE"))

    classroom = db.relationship("Classroom", back_populates="enrollments")
    student = db.relationship("User")


# -----------------------------------------------------------------------------
# Rubric & Manual grading (shared)
# -----------------------------------------------------------------------------
class Rubric(db.Model):
    __tablename__ = "rubrics"

    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(
        db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    lesson = db.relationship("Lesson", back_populates="rubric")

    title = db.Column(db.String(200), nullable=False, default="Default Rubric")
    pass_percent = db.Column(db.Float, nullable=True)

    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(
        db.DateTime,
        default=db.func.current_timestamp(),
        onupdate=db.func.current_timestamp(),
    )

    criteria = db.relationship(
        "RubricCriterion",
        backref="rubric",
        cascade="all, delete-orphan",
        lazy=True,
        order_by="RubricCriterion.order",
    )

    @property
    def total_max_points(self) -> float:
        return float(sum(c.max_points for c in self.criteria))


class RubricCriterion(db.Model):
    __tablename__ = "rubric_criteria"

    id = db.Column(db.Integer, primary_key=True)
    rubric_id = db.Column(db.Integer, db.ForeignKey("rubrics.id", ondelete="CASCADE"), nullable=False, index=True)
    description = db.Column(db.String(500), nullable=False)
    max_points = db.Column(db.Integer, nullable=False)
    order = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint("max_points >= 0", name="ck_criterion_max_points_nonneg"),
    )


class Grade(db.Model):
    """
    Manual evaluation for EITHER a QuizSubmission OR an AssignmentSubmission (one-to-one).
    Exactly one of (quiz_submission_id, assignment_submission_id) must be non-null.
    Use Grade.items for rubric scoring and call recalc() after edits.
    """
    __tablename__ = "grades"

    id = db.Column(db.Integer, primary_key=True)

    quiz_submission_id = db.Column(
        db.Integer,
        db.ForeignKey("quiz_submissions.id", ondelete="CASCADE"),
        unique=True,
        nullable=True,
    )
    assignment_submission_id = db.Column(
        db.Integer,
        db.ForeignKey("assignment_submissions.id", ondelete="CASCADE"),
        unique=True,
        nullable=True,
    )

    total_points = db.Column(db.Float, nullable=False, default=0.0)
    max_points = db.Column(db.Float, nullable=False, default=0.0)
    percent = db.Column(db.Float, nullable=False, default=0.0)
    passed = db.Column(db.Boolean, nullable=False, default=False)
    feedback = db.Column(db.Text)
    graded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    graded_at = db.Column(db.DateTime, default=db.func.current_timestamp(), nullable=False)
    
    # Grades visibility control
    is_published = db.Column(db.Boolean, nullable=False, server_default=text("FALSE"))
    published_at = db.Column(db.DateTime(timezone=True))

    items = db.relationship("GradeItem", backref="grade", cascade="all, delete-orphan", lazy=True)

    quiz_submission = db.relationship("QuizSubmission", back_populates="grade")
    assignment_submission = db.relationship("AssignmentSubmission", back_populates="grade")

    __table_args__ = (
        CheckConstraint(
            "(quiz_submission_id IS NOT NULL AND assignment_submission_id IS NULL) "
            "OR (quiz_submission_id IS NULL AND assignment_submission_id IS NOT NULL)",
            name="ck_grade_exactly_one_submission",
        ),
    )

    @property
    def submission(self):
        return self.quiz_submission or self.assignment_submission

    @property
    def lesson(self):
        sub = self.submission
        return sub.lesson if sub else None

    def recalc(self) -> None:
        self.total_points = float(sum(it.points for it in self.items))
        r = self.lesson.rubric if self.lesson else None
        rubric_max = r.total_max_points if r else sum(getattr(it.criterion, "max_points", 0) for it in self.items)
        self.max_points = float(rubric_max or 0.0)
        self.percent = (self.total_points / self.max_points * 100.0) if self.max_points else 0.0
        threshold = (
            (self.lesson.pass_percent if self.lesson else None)
            or (r.pass_percent if r else None)
            or 50.0
        )
        self.passed = self.percent >= float(threshold)


class GradeItem(db.Model):
    __tablename__ = "grade_items"

    id = db.Column(db.Integer, primary_key=True)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.id", ondelete="CASCADE"), nullable=False, index=True)
    criterion_id = db.Column(
        db.Integer,
        db.ForeignKey("rubric_criteria.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    points = db.Column(db.Float, nullable=False)
    comment = db.Column(db.String(500))

    criterion = db.relationship("RubricCriterion")

    __table_args__ = (
        CheckConstraint("points >= 0", name="ck_gradeitem_points_nonneg"),
        UniqueConstraint("grade_id", "criterion_id", name="uq_gradeitem_grade_criterion"),
    )


# -----------------------------------------------------------------------------
# Notifications
# -----------------------------------------------------------------------------
class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(50), default="info")
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)

    related_classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id", ondelete="SET NULL"), nullable=True)
    related_course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="SET NULL"), nullable=True)

    user = db.relationship("User", backref=db.backref("notifications", lazy=True))
    classroom = db.relationship("Classroom", backref=db.backref("notifications", lazy=True))
    course = db.relationship("Course", backref=db.backref("notifications", lazy=True))

    def __repr__(self) -> str:
        return f"<Notification {self.title} for User {self.user_id}>"
