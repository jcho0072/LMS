from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import CheckConstraint, UniqueConstraint
from datetime import datetime
import secrets, string  # <-- for classroom code generation

db = SQLAlchemy()

# ---- helpers ---------------------------------------------------------------

def _gen_classroom_code(n: int = 8) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(n))


# ---- core models -----------------------------------------------------------

class User(UserMixin, db.Model):
    """
    User model, storing all user information of the system (students, instructors, administrators)
    """
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(10))
    first_name = db.Column(db.String(64), nullable=False)
    last_name = db.Column(db.String(64), nullable=False)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(128))
    role = db.Column(db.String(20), default='student')  # student | instructor | admin
    status = db.Column(db.String(20))  # pending | approved | rejected

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.username} - {self.full_name}>"


class Course(db.Model):
    """
    Course model, storing basic course information
    """
    __tablename__ = 'courses'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    credits = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(db.DateTime, default=db.func.current_timestamp(),
                           onupdate=db.func.current_timestamp())  # <-- add this
    status = db.Column(db.String(20), default='draft')  # draft|pending|approved|rejected|archived
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    published_at = db.Column(db.DateTime)
    archived_at = db.Column(db.DateTime)

    instructor = db.relationship('User', backref=db.backref('courses_taught', lazy=True))
    students = db.relationship('User', secondary='course_enrollments',
                               backref=db.backref('courses_enrolled', lazy=True))
    lessons = db.relationship('Lesson', secondary='course_lessons',
                              backref=db.backref('courses', lazy=True))

    def __repr__(self):
        return f"<Course {self.title} ({self.credits} credits)>"


class CourseEnrollment(db.Model):
    """
    Course enrollment table (students enrolled in courses)
    """
    __tablename__ = 'course_enrollments'

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    enrolled_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    grade = db.Column(db.Integer, nullable=True)

    status = db.Column(db.String(20), nullable=False, default='in_progress')  # in_progress | pass | fail
    must_reenroll = db.Column(db.Boolean, nullable=False, default=False)

    __table_args__ = (db.UniqueConstraint('course_id', 'student_id', name='_course_student_uc'),)


class CourseLesson(db.Model):
    """
    Course-Lesson association (many-to-many)
    """
    __tablename__ = 'course_lessons'

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False)
    added_at = db.Column(db.DateTime, default=db.func.current_timestamp())

    __table_args__ = (db.UniqueConstraint('course_id', 'lesson_id', name='_course_lesson_uc'),)


class Lesson(db.Model):
    """
    Lesson model (individual learning unit)
    """
    __tablename__ = 'lessons'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    credits = db.Column(db.Integer, nullable=False, default=1)
    description = db.Column(db.Text, nullable=False)
    content = db.Column(db.Text)
    video_url = db.Column(db.String(500))
    file_path = db.Column(db.String(500))
    order = db.Column(db.Integer, default=0)
    deadline = db.Column(db.DateTime)  
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(db.DateTime, default=db.func.current_timestamp(),
                           onupdate=db.func.current_timestamp())  
    status = db.Column(db.String(20), default='pending')  
    published_at = db.Column(db.DateTime)   
    archived_at = db.Column(db.DateTime)    
    original_version_id = db.Column(db.Integer, db.ForeignKey('lessons.id'))
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    grading_policy = db.Column(
        db.Enum("auto_quiz","manual_rubric","mixed", name="lesson_grading_policy"),
        nullable=False, server_default="manual_rubric"
    )
    pass_percent = db.Column(db.Float, nullable=True)  # lesson-level hurdle threshold
    rubric = db.relationship('Rubric', back_populates='lesson', uselist=False)

    instructor = db.relationship('User', backref=db.backref('lessons_created', lazy=True))
    quiz = db.relationship('Quiz', backref='lesson', uselist=False, cascade='all, delete-orphan')

    __table_args__ = (
        CheckConstraint('credits BETWEEN 1 AND 6', name='ck_lesson_credits_range'),
    )

    def __repr__(self):
        return f"<Lesson {self.title}>"


class Quiz(db.Model):
    """
    Quiz model (one-to-one with Lesson)
    """
    __tablename__ = 'quizzes'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False)

    questions = db.relationship('QuizQuestion', backref='quiz', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f"<Quiz {self.title}>"


class QuizQuestion(db.Model):
    """
    Quiz question model
    """
    __tablename__ = 'quiz_questions'

    id = db.Column(db.Integer, primary_key=True)
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(db.String(20), default='multiple_choice')  # multiple_choice | true_false
    order = db.Column(db.Integer, default=0)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False)

    options = db.relationship('QuizOption', backref='question', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f"<QuizQuestion {self.question_text[:50]}...>"


class QuizOption(db.Model):
    """
    Quiz option model
    """
    __tablename__ = 'quiz_options'

    id = db.Column(db.Integer, primary_key=True)
    option_text = db.Column(db.String(500), nullable=False)
    is_correct = db.Column(db.Boolean, default=False)
    question_id = db.Column(db.Integer, db.ForeignKey('quiz_questions.id', ondelete='CASCADE'), nullable=False)

    def __repr__(self):
        return f"<QuizOption {self.option_text[:50]}...>"


class QuizSubmission(db.Model):
    """
    Quiz submission (student’s attempt)
    """
    __tablename__ = 'quiz_submissions'

    id = db.Column(db.Integer, primary_key=True)
    submitted_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    score = db.Column(db.Float)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)

    student = db.relationship('User', backref=db.backref('quiz_submissions', lazy=True))
    quiz = db.relationship('Quiz', backref=db.backref('submissions', lazy=True))
    lesson = db.relationship('Lesson', backref=db.backref('submissions', lazy=True))
    course = db.relationship('Course', backref=db.backref('quiz_submissions', lazy=True))

    answers = db.relationship('QuizAnswer', backref='submission', lazy=True, cascade='all, delete-orphan')

    def __repr__(self):
        return f"<QuizSubmission {self.score}% by {self.student.username}>"


class QuizAnswer(db.Model):
    """
    Quiz answer model (per question per submission)
    """
    __tablename__ = 'quiz_answers'

    id = db.Column(db.Integer, primary_key=True)
    answer_value = db.Column(db.String(500))
    option_text = db.Column(db.String(500))
    is_correct = db.Column(db.Boolean)
    submission_id = db.Column(db.Integer, db.ForeignKey('quiz_submissions.id', ondelete='CASCADE'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('quiz_questions.id', ondelete='CASCADE'), nullable=False)

    question = db.relationship('QuizQuestion', backref=db.backref('answers', lazy=True))

    def __repr__(self):
        return f"<QuizAnswer {self.answer_value} - {'Correct' if self.is_correct else 'Incorrect'}>"


class LessonCompletion(db.Model):  # keep for lessons that dont support quizzes for completion 
    __tablename__ = "lesson_completions"
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    course_id  = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False, index=True)
    lesson_id  = db.Column(db.Integer, db.ForeignKey('lessons.id'), nullable=False, index=True)
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)

    __table_args__ = (
        db.UniqueConstraint('student_id', 'course_id', 'lesson_id', name='uq_completion_triplet'),
    )


class Classroom(db.Model):
    __tablename__ = "classrooms"
    id = db.Column(db.Integer, primary_key=True)
        # NEW: human-friendly code for joining/URL
    code = db.Column(db.String(16), unique=True, index=True, nullable=False, default=_gen_classroom_code)

    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    instructor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(120))    

    start_date = db.Column(db.DateTime)
    end_date   = db.Column(db.DateTime)

    duration_weeks = db.Column(db.Integer, nullable=False)

    status = db.Column(db.Enum("draft","active","completed","archived", name="classroom_status"),
                       nullable=False, default="draft")
        
    created_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)
    updated_at = db.Column(db.DateTime, server_default=func.now(),
                            onupdate=func.now(), nullable=False)

    instructor = db.relationship("User", backref="classrooms")
    course = db.relationship("Course", backref="classrooms")
    instructor = db.relationship("User")
    lessons = db.relationship("ClassroomLesson", cascade="all, delete-orphan",
                              back_populates="classroom")
    enrollments = db.relationship("ClassroomEnrollment", cascade="all, delete-orphan",
                                  back_populates="classroom") 

    __table_args__ = (
        CheckConstraint("end_date > start_date", name="ck_classrooms_end_after_start"),
    )


class ClassroomLesson(db.Model):
    __tablename__ = "classroom_lessons"
    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id"), primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id"), primary_key=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)
    classroom = db.relationship("Classroom", back_populates="lessons")
    lesson = db.relationship("Lesson")


class ClassroomEnrollment(db.Model):
    __tablename__ = "classroom_enrollments"
    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id"), primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    role = db.Column(db.Enum("student","ta", name="classroom_role"), nullable=False,
                     server_default="student")
    status        = db.Column(db.String(20), nullable=False, server_default="active")   # active|failed|completed|dropped
    must_reenroll = db.Column(db.Boolean, nullable=False, server_default=db.text("FALSE"))
    enrolled_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)
    active = db.Column(db.Boolean, nullable=False, server_default=db.text("TRUE"))
    classroom = db.relationship("Classroom", back_populates="enrollments")
    student = db.relationship("User")


class Rubric(db.Model):
    __tablename__ = "rubrics"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id", ondelete="CASCADE"),
                          nullable=False, unique=True, index=True)
    lesson = db.relationship('Lesson', back_populates='rubric')
    title = db.Column(db.String(200), nullable=False, default="Default Rubric")
    pass_percent = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    updated_at = db.Column(db.DateTime, default=db.func.current_timestamp(),
                           onupdate=db.func.current_timestamp())
    # relationship
    criteria = db.relationship("RubricCriterion", backref="rubric",
                               cascade="all, delete-orphan", lazy=True, order_by="RubricCriterion.order")
    
    @property
    def total_max_points(self) -> int:
        return sum(c.max_points for c in self.criteria)
    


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

class Submission(db.Model):
    __tablename__ = "submissions"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey("lessons.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("submissions.id", ondelete="CASCADE"),
                              nullable=False, unique=True, index=True)
    submission = db.relationship("Submission", backref=db.backref("grade", uselist=False))
    content_url = db.Column(db.String(500))     # file upload
    content_text = db.Column(db.Text)           # text answer
    status = db.Column(db.String(20), nullable=False, default="submitted")  # submitted | graded
    submitted_at = db.Column(db.DateTime, default=db.func.current_timestamp(), nullable=False)
    __table_args__ = (
        UniqueConstraint("lesson_id", "student_id", name="uq_submission_lesson_student"),
    )


class Grade(db.Model):
    __tablename__ = "grades"
    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("submissions.id"), nullable=False, unique=True)
    total_points = db.Column(db.Integer, nullable=False, default=0)
    max_points = db.Column(db.Integer, nullable=False, default=0)
    percent = db.Column(db.Float, nullable=False, default=0.0)
    passed = db.Column(db.Boolean, nullable=False, default=False)
    feedback = db.Column(db.Text)
    graded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)  # instructor id
    graded_at = db.Column(db.DateTime, default=db.func.current_timestamp(), nullable=False)
    # relationship
    items = db.relationship("GradeItem", backref="grade", cascade="all, delete-orphan", lazy=True)

    def recalc(self):
        self.total_points = sum(it.points for it in self.items)
        r = self.submission.lesson.rubric if self.submission and self.submission.lesson else None
        rubric_max = (r.total_max_points if r else sum(getattr(it.criterion, "max_points", 0)
                                                       for it in self.items))
        self.max_points = rubric_max or 0
        self.percent = (self.total_points / self.max_points * 100.0) if self.max_points else 0.0
        
        threshold = (self.submission.lesson.pass_percent
                     or (r.pass_percent if r else None) or 50.0)
        self.passed = self.percent >= threshold

class GradeItem(db.Model):
    __tablename__ = "grade_items"
    id = db.Column(db.Integer, primary_key=True)
    grade_id = db.Column(db.Integer, db.ForeignKey("grades.id", ondelete="CASCADE"), nullable=False, index=True)
    criterion_id = db.Column(db.Integer, db.ForeignKey("rubric_criteria.id", ondelete="CASCADE"), nullable=False, index=True)
    points = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.String(500))
    criterion = db.relationship("RubricCriterion")
    __table_args__ = (
        CheckConstraint("points >= 0", name="ck_gradeitem_points_nonneg"),
        UniqueConstraint("grade_id","criterion_id", name="uq_gradeitem_grade_criterion"),
    )


class Notification(db.Model):
    """
    Notification model for sending messages to users
    """
    __tablename__ = 'notifications'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    notification_type = db.Column(db.String(50), default='info')  # info, classroom_enrollment, course_update, etc.
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, server_default=func.now(), nullable=False)
    
    # Optional: link to related entities
    related_classroom_id = db.Column(db.Integer, db.ForeignKey('classrooms.id'), nullable=True)
    related_course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=True)
    
    user = db.relationship('User', backref=db.backref('notifications', lazy=True))
    classroom = db.relationship('Classroom', backref=db.backref('notifications', lazy=True))
    course = db.relationship('Course', backref=db.backref('notifications', lazy=True))
    
    def __repr__(self):
        return f"<Notification {self.title} for User {self.user_id}>"
