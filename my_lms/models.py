from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import CheckConstraint
from datetime import datetime

db = SQLAlchemy()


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
    status = db.Column(db.String(20), default='draft')  # draft | pending | approved | rejected | archived
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    published_at = db.Column(db.DateTime)
    archived_at = db.Column(db.DateTime)

    instructor = db.relationship('User', backref=db.backref('courses_taught', lazy=True))
    students = db.relationship('User', secondary='course_enrollments', backref=db.backref('courses_enrolled', lazy=True))
    lessons = db.relationship('Lesson', secondary='course_lessons', backref=db.backref('courses', lazy=True))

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
    grade = db.Column(db.Integer, nullable = True)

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
    status = db.Column(db.String(20), default='pending')  # pending | approved | rejected
    original_version_id = db.Column(db.Integer, db.ForeignKey('lessons.id'))
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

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
    code = db.Column(db.String(16), unique=True, nullable=False)  # shareable unique identifier
    name = db.Column(db.String(120), nullable=False)
    start_date = db.Column(db.Date, nullable=False)
    duration_weeks = db.Column(db.Integer, nullable=False)
    instructor_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    status = db.Column(db.String(20), default="open", index=True)                    
    closed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    instructor = db.relationship("User", backref="classrooms")
    course = db.relationship("Course", backref="classrooms")

    __table_args__ = (
        CheckConstraint("duration_weeks > 0", name="ck_classrooms_duration_positive"),
    )


class ClassroomEnrollment(db.Model):
    __tablename__ = "classroom_enrollments"
    id = db.Column(db.Integer, primary_key=True)
    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = db.Column(db.Integer, nullable=False, index=True)  # mirror CourseEnrollment.student_id (points to users.id)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("classroom_id", "student_id", name="uq_classroom_student"),
    )
