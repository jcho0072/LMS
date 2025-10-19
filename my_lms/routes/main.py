# routes/main.py
from flask import (
    render_template,
    redirect,
    url_for,
    flash,
    request,
    send_from_directory,
    jsonify,
    current_app,
)
from flask_login import login_required, current_user
from sqlalchemy import func
from werkzeug.utils import secure_filename
import os

from models import (
    db,
    User,
    Course,
    Lesson,
    CourseEnrollment,
    CourseLesson,
    QuizSubmission,
    Notification,
)

def register_routes(app):
    """
    Register main (non-role-specific) routes and lightweight API endpoints.
    """

    # --------------------------
    # Internal helpers
    # --------------------------
    def _approved_lessons_for_course(course_id: int):
        """Return approved lessons for a course, ordered deterministically."""
        return (
            db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == course_id, Lesson.status == "approved")
            .order_by(Lesson.order, Lesson.id)
            .all()
        )

    def _json_course_progress(course_id: int):
        """Build JSON payload for front-end progress/grade widgets."""
        course = Course.query.filter_by(id=course_id).first_or_404()
        lessons = _approved_lessons_for_course(course_id)

        payload = {
            "id": course.id,
            "title": course.title,
            "grade": None,
            "lessons": [{"id": l.id, "title": l.title, "completed": False} for l in lessons],
        }

        # Student-specific progress
        if (
            current_user.is_authenticated
            and current_user.role == "student"
            and current_user.status == "approved"
        ):
            enrollment = CourseEnrollment.query.filter_by(
                course_id=course_id, student_id=current_user.id
            ).first()

            if enrollment:
                completed_ids = {
                    s.lesson_id
                    for s in db.session.query(QuizSubmission.lesson_id)
                    .filter_by(course_id=course_id, student_id=current_user.id)
                    .all()
                }

                for item in payload["lessons"]:
                    item["completed"] = item["id"] in completed_ids

                all_done = all(item["completed"] for item in payload["lessons"]) if payload["lessons"] else False
                payload["completed"] = all_done

                # Prefer enrollment.grade; otherwise fallback to avg quiz score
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
        """Redirect to dashboards depending on role; otherwise show landing."""
        if current_user.is_authenticated:
            role = getattr(current_user, "role", None)
            if role == "admin":
                return redirect(url_for("admin_dashboard"))
            if role == "instructor":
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
    @app.route("/download/<path:filename>")
    @login_required
    def download_file(filename):
        """
        Allow file download.
        - Verifies file exists in UPLOAD_FOLDER.
        - If student, ensures they are enrolled in at least one course containing the lesson.
        """
        try:
            upload_folder = app.config.get("UPLOAD_FOLDER", "uploads")
            directory = os.path.join(app.root_path, upload_folder)

            safe_name = secure_filename(filename)
            full_path = os.path.join(directory, safe_name)

            if not os.path.isfile(full_path):
                flash("File not found.", "danger")
                return redirect(request.referrer or url_for("home"))

            if current_user.role == "student":
                lesson = (
                    Lesson.query.filter(Lesson.file_path.isnot(None))
                    .filter(Lesson.file_path.like(f"%/{safe_name}"))
                    .first()
                )
                if lesson:
                    course_ids = [
                        cid for (cid,) in db.session.query(CourseLesson.course_id)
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

            return send_from_directory(directory=directory, path=safe_name, as_attachment=True)

        except Exception as e:
            current_app.logger.exception("Download error")
            flash(f"Error downloading file: {str(e)}", "danger")
            return redirect(request.referrer or url_for("home"))
    
    # --------------------------
    # Notifications
    # --------------------------
    @app.route("/notifications")
    @login_required
    def view_notifications():
        """View all notifications for the current user"""
        notifications = (
            Notification.query
            .filter_by(user_id=current_user.id)
            .order_by(Notification.created_at.desc())
            .all()
        )
        
        # Count unread notifications
        unread_count = sum(1 for n in notifications if not n.is_read)
        
        return render_template(
            "notifications.html",
            notifications=notifications,
            unread_count=unread_count
        )
    
    @app.route("/notifications/<int:notification_id>/mark-read", methods=["POST"])
    @login_required
    def mark_notification_read(notification_id):
        """Mark a notification as read"""
        notification = Notification.query.get_or_404(notification_id)
        
        # Ensure the notification belongs to the current user
        if notification.user_id != current_user.id:
            flash("Access denied.", "danger")
            return redirect(url_for("view_notifications"))
        
        notification.is_read = True
        db.session.commit()
        
        flash("Notification marked as read.", "success")
        return redirect(url_for("view_notifications"))
    
    @app.route("/notifications/mark-all-read", methods=["POST"])
    @login_required
    def mark_all_notifications_read():
        """Mark all notifications as read for the current user"""
        Notification.query.filter_by(
            user_id=current_user.id,
            is_read=False
        ).update({"is_read": True})
        db.session.commit()
        
        flash("All notifications marked as read.", "success")
        return redirect(url_for("view_notifications"))
    
    @app.route("/api/notifications/unread-count")
    @login_required
    def get_unread_notification_count():
        """Get unread notification count (for AJAX)"""
        count = Notification.query.filter_by(
            user_id=current_user.id,
            is_read=False
        ).count()
        return jsonify({"count": count})
