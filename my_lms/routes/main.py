# routes/main.py

from flask import (
    render_template,
    redirect,
    url_for,
    flash,
    request,
    send_from_directory,
    jsonify,
)
from flask_login import login_required, current_user
from sqlalchemy import func
import os

from models import (
    db,
    User,
    Course,
    Lesson,
    CourseEnrollment,
    CourseLesson,
    QuizSubmission,
)


def register_routes(app):
    """
    Register main (non-role-specific) routes and lightweight API endpoints.
    """

    # --------------------------
    # Internal helper
    # --------------------------
    def _json_course_progress(course_id: int):
        """Build JSON payload for front-end progress bar."""
        course = Course.query.filter_by(id=course_id).first_or_404()

        # Lessons for this course (approved only)
        lessons = (
            db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == course_id, Lesson.status == "approved")
            .order_by(Lesson.order, Lesson.id)
            .all()
        )

        payload = {
            "id": course.id,
            "title": course.title,
            "grade": None,
            "lessons": [{"id": l.id, "title": l.title, "completed": False} for l in lessons],
        }

        # If student, add their progress & grade
        if (
            current_user.is_authenticated
            and current_user.role == "student"
            and current_user.status == "approved"
        ):
            enrollment = CourseEnrollment.query.filter_by(
                course_id=course_id, student_id=current_user.id
            ).first()

            if enrollment:
                # Completed lessons: those with a submission
                completed_ids = {
                    s.lesson_id
                    for s in QuizSubmission.query.filter_by(
                        course_id=course_id, student_id=current_user.id
                    ).all()
                }
                for item in payload["lessons"]:
                    item["completed"] = item["id"] in completed_ids

                # Grade from enrollment or fallback to average quiz score
                payload["grade"] = enrollment.grade
                if payload["grade"] is None:
                    avg = (
                        db.session.query(func.avg(QuizSubmission.score))
                        .filter_by(course_id=course_id, student_id=current_user.id)
                        .scalar()
                    )
                    payload["grade"] = round(float(avg), 2) if avg is not None else None

        return payload

    # --------------------------
    # Landing & dashboards
    # --------------------------
    @app.route("/")
    def home():
        """Redirect to dashboards depending on role."""
        if current_user.is_authenticated:
            if current_user.role == "admin":
                return redirect(url_for("admin_dashboard"))
            if current_user.role == "instructor":
                return redirect(url_for("instructor_dashboard"))
            return redirect(url_for("student_dashboard"))
        return render_template("index.html")

    @app.route("/dashboard/student")
    @login_required
    def student_dashboard():
        if current_user.role != "student":
            flash("Access denied. Student area only.", "danger")
            return redirect(url_for("home"))
        return render_template("dashboard/student.html")

    @app.route("/dashboard/instructor")
    @login_required
    def instructor_dashboard():
        if current_user.role != "instructor":
            flash("Access denied. Instructor area only.", "danger")
            return redirect(url_for("home"))
        return render_template("dashboard/instructor.html")

    @app.route("/dashboard/admin")
    @login_required
    def admin_dashboard():
        if current_user.role != "admin":
            flash("Access denied. Admin area only.", "danger")
            return redirect(url_for("home"))

        stats = {
            "pending_count": User.query.filter_by(status="pending").count(),
            "pending_course_count": Course.query.filter_by(status="pending").count(),
            "total_users": User.query.filter_by(status="approved").count(),
            "student_count": User.query.filter_by(role="student", status="approved").count(),
            "instructor_count": User.query.filter_by(role="instructor", status="approved").count(),
            "approved_course_count": Course.query.filter_by(status="approved").count(),
            "rejected_course_count": Course.query.filter_by(status="rejected").count(),
            "total_course_count": Course.query.count(),
            "pending_lesson_count": Lesson.query.filter_by(status="pending").count(),
            "total_lesson_count": Lesson.query.count(),
        }

        return render_template("dashboard/admin.html", **stats)

    # --------------------------
    # File download
    # --------------------------
    @app.route("/download/<filename>")
    @login_required
    def download_file(filename):
        """Allow file download; students must be enrolled in a course containing the lesson."""
        try:
            upload_folder = app.config.get("UPLOAD_FOLDER", "uploads")
            directory = os.path.join(app.root_path, upload_folder)
            full_path = os.path.join(directory, filename)

            if not os.path.exists(full_path):
                flash("File not found.", "danger")
                return redirect(request.referrer or url_for("home"))

            if current_user.role == "student":
                lesson = Lesson.query.filter(Lesson.file_path.contains(filename)).first()
                if lesson:
                    course_ids = [
                        cid
                        for (cid,) in db.session.query(CourseLesson.course_id)
                        .filter(CourseLesson.lesson_id == lesson.id)
                        .all()
                    ]
                    enrolled = CourseEnrollment.query.filter(
                        CourseEnrollment.course_id.in_(course_ids),
                        CourseEnrollment.student_id == current_user.id,
                    ).first()
                    if not enrolled:
                        flash("You are not enrolled in any course that contains this lesson.", "danger")
                        return redirect(url_for("student_my_courses"))

            return send_from_directory(directory=directory, path=filename, as_attachment=True)

        except Exception as e:
            flash(f"Error downloading file: {str(e)}", "danger")
            return redirect(request.referrer or url_for("home"))

    # --------------------------
    # Progress APIs
    # --------------------------
    @app.route("/api/courses/<int:course_id>/progress")
    @login_required
    def api_course_progress(course_id: int):
        return jsonify(_json_course_progress(course_id))

    @app.route("/api/courses/<int:course_id>")
    @login_required
    def api_course_root(course_id: int):
        return jsonify(_json_course_progress(course_id))
