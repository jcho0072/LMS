import os
from datetime import timedelta

basedir = os.path.abspath(os.path.dirname(__file__))

class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")

    # Database (SQLite for local dev)
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join(basedir, "lms_database.sqlite")
    SQLALCHEMY_TRACK_MODIFICATIONS = False  # keep off for performance

    # Sessions
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # File uploads
    UPLOAD_URL = "/static/uploads/"
    UPLOAD_FOLDER = os.path.join(basedir, "static", "uploads")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB
    ALLOWED_EXTENSIONS = {"pdf", "doc", "docx", "ppt", "pptx", "txt", "jpg", "jpeg", "png", "gif"}
