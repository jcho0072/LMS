from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import CheckConstraint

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
    password_hash = db.Column(db.String(128)) # Password hash value
    role = db.Column(db.String(20), default='student') # Role：student, instructor, admin
    status = db.Column(db.String(20)) # Status: pending, approved, rejected

    @property
    def full_name(self):
        """
        Get full name of user
        """
        return f"{self.first_name} {self.last_name}"

    def set_password(self, password):
        """
        Store encrypted password
        """
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """
        Verify password
        """
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f'<User {self.username} - {self.full_name}>'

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
    status = db.Column(db.String(20), default='draft') # Status: draft, pending, approved, rejected, archived
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    published_at = db.Column(db.DateTime) # Time when course was published
    archived_at = db.Column(db.DateTime) # Time when course was archived
    
    # The one-to-many relationship from instructor to course
    instructor = db.relationship('User', backref=db.backref('courses_taught', lazy=True))
    # The many-to-many relationship from courses to students
    students = db.relationship('User', secondary='course_enrollments', backref=db.backref('courses_enrolled', lazy=True))
    # The many-to-many relationship from courses to lessons
    lessons = db.relationship('Lesson', secondary='course_lessons', backref=db.backref('courses', lazy=True))
    
    def __repr__(self):
        return f'<Course {self.title} ({self.credits} credits)>'

class CourseEnrollment(db.Model):
    """
    Course Enrollment, managing students' course enrollment
    """
    __tablename__ = 'course_enrollments'
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id'), nullable=False)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    enrolled_at = db.Column(db.DateTime, default=db.func.current_timestamp()) # Time of enrollment
    
    status = db.Column(db.String(20), nullable=False, default='in_progress')  # 'in_progress' | 'pass' | 'fail'
    must_reenroll = db.Column(db.Boolean, nullable=False, default=False)

    # Avoid repeated enrollment
    __table_args__ = (db.UniqueConstraint('course_id', 'student_id', name='_course_student_uc'),)

class CourseLesson(db.Model):
    """
    Course Lesson association table, managing many-to-many relationship between courses and lessons
    """
    __tablename__ = 'course_lessons'
    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False)
    added_at = db.Column(db.DateTime, default=db.func.current_timestamp()) # Time when lesson was added to course
    
    # Avoid repeated association
    __table_args__ = (db.UniqueConstraint('course_id', 'lesson_id', name='_course_lesson_uc'),)

class Lesson(db.Model):
    """
    Lesson model, store basic lesson infromation
    """
    __tablename__ = 'lessons'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    credits = db.Column(db.Integer, nullable=False, default=1) # Lesson Credits
    description = db.Column(db.Text, nullable=False) # Lesson description
    content = db.Column(db.Text) # Text content
    video_url = db.Column(db.String(500)) # Video link
    file_path = db.Column(db.String(500)) # File path
    order = db.Column(db.Integer, default=0)
    deadline = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())
    status = db.Column(db.String(20), default='pending') # Status: pending, approved, rejected
    original_version_id = db.Column(db.Integer, db.ForeignKey('lessons.id'), nullable=True)
    instructor_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False) # Instructor who created the lesson
    
    # The many-to-one relationship from lessons to instructor
    instructor = db.relationship('User', backref=db.backref('lessons_created', lazy=True))
    # The one-to-one relationship from quiz to lesson
    quiz = db.relationship('Quiz', backref='lesson', uselist=False, cascade='all, delete-orphan')
    
    # Enforcing 1-6 credits for lessons
    __table_args__ = (
        CheckConstraint('credits BETWEEN 1 AND 6', name='ck_lesson_credits_range'),
    )

    def __repr__(self):
        return f'<Lesson {self.title}>'

class Quiz(db.Model):
    """
    Quiz model, storing basic quzi information
    """
    __tablename__ = 'quizzes'
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp()) # Time when the quiz created
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False) # Lesson which the quiz belongs to
    
    # The many-to-one relationship from questions to quiz
    questions = db.relationship('QuizQuestion', backref='quiz', lazy=True, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<Quiz {self.title}>'

class QuizQuestion(db.Model):
    """
    Quiz question model, storing basic question information
    """
    __tablename__ = 'quiz_questions'
    id = db.Column(db.Integer, primary_key=True)
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(db.String(20), default='multiple_choice') # Type: multiple choice, true/false
    order = db.Column(db.Integer, default=0)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False)
    
    # The many-to-one relationship from options to question
    options = db.relationship('QuizOption', backref='question', lazy=True, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<QuizQuestion {self.question_text[:50]}...>'

class QuizOption(db.Model):
    """
    Quiz question options model, storing basic option infromation
    """
    __tablename__ = 'quiz_options'
    id = db.Column(db.Integer, primary_key=True)
    option_text = db.Column(db.String(500), nullable=False)
    is_correct = db.Column(db.Boolean, default=False)
    question_id = db.Column(db.Integer, db.ForeignKey('quiz_questions.id', ondelete='CASCADE'), nullable=False)
    
    def __repr__(self):
        return f'<QuizOption {self.option_text[:50]}...>'

class QuizSubmission(db.Model):
    """
    Quiz submission model, storing basic submission information
    """
    __tablename__ = 'quiz_submissions'
    id = db.Column(db.Integer, primary_key=True)
    submitted_at = db.Column(db.DateTime, default=db.func.current_timestamp()) # Time when submit
    score = db.Column(db.Float)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    quiz_id = db.Column(db.Integer, db.ForeignKey('quizzes.id', ondelete='CASCADE'), nullable=False)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lessons.id', ondelete='CASCADE'), nullable=False)
    course_id = db.Column(db.Integer, db.ForeignKey('courses.id', ondelete='CASCADE'), nullable=False) # Course context for the submission
    
    # The many-to-one relationship from submission to student, quiz, lesson, course
    student = db.relationship('User', backref=db.backref('quiz_submissions', lazy=True))
    quiz = db.relationship('Quiz', backref=db.backref('submissions', lazy=True))
    lesson = db.relationship('Lesson', backref=db.backref('submissions', lazy=True))
    course = db.relationship('Course', backref=db.backref('quiz_submissions', lazy=True))
    # The one-to-many relationship from submission to answers
    answers = db.relationship('QuizAnswer', backref='submission', lazy=True, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<QuizSubmission {self.score}% by {self.student.username}>'

class QuizAnswer(db.Model):
    """
    Quiz answer model, storing basic answer infromation
    """
    __tablename__ = 'quiz_answers'
    id = db.Column(db.Integer, primary_key=True)
    answer_value = db.Column(db.String(500))
    option_text = db.Column(db.String(500))
    is_correct = db.Column(db.Boolean)
    submission_id = db.Column(db.Integer, db.ForeignKey('quiz_submissions.id', ondelete='CASCADE'), nullable=False)
    question_id = db.Column(db.Integer, db.ForeignKey('quiz_questions.id', ondelete='CASCADE'), nullable=False)
    
    # The one-to-one relationship from answer to question
    question = db.relationship('QuizQuestion', backref=db.backref('answers', lazy=True))
    
    def __repr__(self):
        return f'<QuizAnswer {self.answer_value} - {"Correct" if self.is_correct else "Incorrect"}>'