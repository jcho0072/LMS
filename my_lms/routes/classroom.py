# routes/classroom.py
from datetime import date, time, timedelta, datetime, timezone
from flask import render_template, redirect, url_for, flash, request, jsonify, abort
import pytz
from flask_login import login_required, current_user
from models import (
    db, User, Classroom, Course, CourseLesson, Lesson,
    ClassroomLesson, ClassroomEnrollment, Notification, CourseEnrollment
)

KL = pytz.timezone("Asia/Kuala_Lumpur")

# -----------------------
# Helpers
# -----------------------
def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except Exception:
        abort(400, description="start_date must be YYYY-MM-DD")


def create_classroom_enrollment_notification(student_id: int, classroom: Classroom, course: Course):
    """Create a notification when a student is enrolled in a classroom"""
    notification = Notification(
        user_id=student_id,
        title="Enrolled in Classroom",
        message=f"You have been enrolled in the classroom '{classroom.name}' for the course '{course.title}'.",
        notification_type="classroom_enrollment",
        is_read=False,
        related_classroom_id=classroom.id,
        related_course_id=course.id
    )
    db.session.add(notification)
    return notification


def register_routes(app):
    # -----------------------
    # Instructor: create classroom
    # -----------------------
    @app.route("/instructor/classrooms/create", methods=["GET", "POST"], endpoint="classroom_create")
    @login_required
    def instructor_create_classroom():
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        if request.method == "POST":
            name            = (request.form.get("name") or "").strip()
            start_date_str  = request.form.get("start_date")
            duration_weeks  = request.form.get("duration_weeks", type=int)
            course_id       = request.form.get("course_id", type=int)

            if not name:
                flash("Name is required.", "danger"); return redirect(request.url)
            if not start_date_str:
                flash("Start date is required (YYYY-MM-DD).", "danger"); return redirect(request.url)
            if not duration_weeks or duration_weeks <= 0:
                flash("Duration (weeks) must be a positive integer.", "danger"); return redirect(request.url)
            if not course_id:
                flash("Course is required.", "danger"); return redirect(request.url)

            # validate course & ownership
            course = Course.query.get(course_id)
            if not course:
                flash("Selected course not found.", "danger"); return redirect(request.url)
            if course.instructor_id != current_user.id:
                abort(403)

            start_dt = parse_date(start_date_str) 
            end_dt   = start_dt + timedelta(weeks=duration_weeks)

            end_eod_kl  = KL.localize(datetime.combine(end_dt, time(23, 59, 59)))
            end_eod_utc = end_eod_kl.astimezone(timezone.utc)

            c = Classroom(
                name=name,
                start_date=start_dt,
                end_date=end_eod_utc,
                duration_weeks=duration_weeks,   # must exist in your model / DB
                instructor_id=current_user.id,
                course_id=course.id,
                status="active",
            )
            db.session.add(c)
            db.session.flush()  # get c.id

            # optional: enroll students (multi-select "student_ids")
            raw_ids = request.form.getlist("student_ids")  # e.g. ['3', '6', ...]
            selected_ids = []
            for x in raw_ids:
                try:
                    selected_ids.append(int(x))
                except Exception:
                    pass

            if selected_ids:
                # Only keep students who are approved, and already enrolled in this course
                rows = (
                    db.session.query(User.id)
                    .join(CourseEnrollment, CourseEnrollment.student_id == User.id)
                    .filter(
                        User.id.in_(selected_ids),
                        User.role == "student",
                        User.status == "approved",
                        CourseEnrollment.course_id == course.id,
                    )
                    .all()
                )
                valid_ids = {rid for (rid,) in rows}
                existing = {
                    e.student_id
                    for e in ClassroomEnrollment.query.filter(
                        ClassroomEnrollment.classroom_id == c.id,
                        ClassroomEnrollment.student_id.in_(list(valid_ids))
                    )
                }
                for sid in valid_ids - existing:
                    db.session.add(ClassroomEnrollment(classroom_id=c.id, student_id=sid))
                    # Create notification for enrolled student
                    create_classroom_enrollment_notification(sid, c, course)

            db.session.commit()
            flash(f'Classroom "{c.name}" created.', "success")
            return redirect(url_for("instructor_list_classrooms"))

        # GET: provide courses & approved students
        courses = (
            Course.query
            .filter_by(instructor_id=current_user.id)
            .order_by(Course.title.asc())
            .all()
        )
        
        # Note: In the form, students will be filtered by selected course via JavaScript
        # or we can show all approved students here and filter on selection
        students = (
            User.query
            .filter(User.role == "student", User.status == "approved")
            .order_by(User.first_name.asc(), User.last_name.asc())
            .with_entities(User.id, User.first_name, User.last_name, User.email)
            .all()
        )
        return render_template("instructor/classroom_create.html",
                               courses=courses, students=students)

    # -----------------------
    # API: Get students enrolled in a specific course
    # -----------------------
    @app.route("/api/courses/<int:course_id>/enrolled-students", methods=["GET"])
    @login_required
    def get_enrolled_students(course_id):
        """Get list of students who have enrolled in a specific course"""
        if current_user.role != "instructor":
            return jsonify({"error": "Access denied"}), 403
        
        # Verify the course belongs to the instructor
        course = Course.query.filter_by(id=course_id, instructor_id=current_user.id).first()
        if not course:
            return jsonify({"error": "Course not found"}), 404
        
        # Get all students enrolled in this course
        from models import CourseEnrollment
        enrolled_students = (
            db.session.query(User)
            .join(CourseEnrollment, CourseEnrollment.student_id == User.id)
            .filter(
                CourseEnrollment.course_id == course_id,
                User.role == "student",
                User.status == "approved"
            )
            .order_by(User.first_name.asc(), User.last_name.asc())
            .all()
        )
        
        students_data = [
            {
                "id": s.id,
                "first_name": s.first_name,
                "last_name": s.last_name,
                "email": s.email,
                "full_name": f"{s.first_name} {s.last_name}"
            }
            for s in enrolled_students
        ]
        
        return jsonify({"students": students_data})

    # -----------------------
    # Instructor: list my classrooms
    # -----------------------
    @app.route("/instructor/classrooms", methods=["GET"], endpoint="instructor_list_classrooms")
    @login_required
    def instructor_list_classrooms():
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        classes = (
            Classroom.query
            .filter_by(instructor_id=current_user.id)
            .order_by(Classroom.created_at.desc())
            .all()
        )
        return render_template("instructor/classroom_list.html", classrooms=classes)

    # -----------------------
    # Instructor: view one classroom (by ID)
    # -----------------------
    @app.route("/instructor/classrooms/<int:classroom_id>", methods=["GET"], endpoint="instructor_view_classroom")
    @login_required
    def instructor_view_classroom(classroom_id: int):
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        c = Classroom.query.get_or_404(classroom_id)
        if c.instructor_id != current_user.id:
            abort(403)

        instr        = User.query.get(c.instructor_id)
        enrollments  = ClassroomEnrollment.query.filter_by(classroom_id=c.id).all()

        # Lessons allowed by course (for picker)
        allowed_lessons = (
            db.session.query(Lesson)
            .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
            .filter(CourseLesson.course_id == c.course_id)
            .order_by(Lesson.order, Lesson.title)
            .all()
        )

        # current selection: ordered
        selected_lessons = (
            db.session.query(Lesson)
            .join(ClassroomLesson, ClassroomLesson.lesson_id == Lesson.id)
            .filter(ClassroomLesson.classroom_id == c.id)
            .order_by(ClassroomLesson.sort_order.asc(), Lesson.title.asc())
            .all()
        )
        selected_ids = {l.id for l in selected_lessons}

        # courses owned by this instructor (for "change course")
        my_courses = (
            Course.query
            .filter_by(instructor_id=current_user.id)
            .order_by(Course.title.asc())
            .all()
        )

        # show/hide delete button without using current_app inside Jinja
        show_delete_button = ('instructor_delete_classroom' in app.view_functions)

        return render_template(
            "instructor/classroom_detail.html",
            classroom=c,
            enrollments=enrollments,
            instructor=instr,
            allowed_lessons=allowed_lessons,
            selected_lessons=selected_lessons,
            selected_ids=selected_ids,
            all_courses=my_courses,
            show_delete_button=show_delete_button,  # <-- Option A flag
        )

    # -----------------------
    # POST: change a classroom's course
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/set-course",
        methods=["POST"],
        endpoint="instructor_set_classroom_course"
    )
    @login_required
    def instructor_set_classroom_course(classroom_id: int):
        c = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or c.instructor_id != current_user.id:
            abort(403)

        new_course_id = request.form.get("course_id", type=int)
        if not new_course_id:
            flash("Course is required.", "danger")
            return redirect(url_for("instructor_view_classroom", classroom_id=c.id))

        course = Course.query.get(new_course_id)
        if not course:
            flash("Selected course not found.", "danger")
            return redirect(url_for("instructor_view_classroom", classroom_id=c.id))
        if course.instructor_id != current_user.id:
            abort(403)

        # update classroom course
        c.course_id = course.id

        # purge classroom lessons not in the new course
        allowed = {cl.lesson_id for cl in CourseLesson.query.filter_by(course_id=course.id)}
        ClassroomLesson.query.filter(
            ClassroomLesson.classroom_id == c.id,
            ~ClassroomLesson.lesson_id.in_(allowed)
        ).delete(synchronize_session=False)

        db.session.commit()
        flash("Classroom course updated.", "success")
        return redirect(url_for("instructor_view_classroom", classroom_id=c.id))

    # -----------------------
    # Add a single lesson to classroom
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/lessons/add",
        methods=["POST"],
        endpoint="instructor_add_classroom_lesson"
    )
    @login_required
    def instructor_add_classroom_lesson(classroom_id: int):
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        classroom = Classroom.query.get_or_404(classroom_id)
        if classroom.instructor_id != current_user.id:
            abort(403)

        lesson_id = request.form.get("lesson_id", type=int)
        if not lesson_id:
            flash("lesson_id is required.", "danger")
            return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

        allowed = {cl.lesson_id for cl in CourseLesson.query.filter_by(course_id=classroom.course_id)}
        if lesson_id not in allowed:
            flash("Lesson does not belong to the selected course.", "danger")
            return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

        exists = ClassroomLesson.query.filter_by(classroom_id=classroom_id, lesson_id=lesson_id).first()
        if exists:
            flash("Lesson is already in this classroom.", "info")
            return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

        db.session.add(ClassroomLesson(classroom_id=classroom_id, lesson_id=lesson_id))
        db.session.commit()
        flash("Lesson added to classroom.", "success")
        return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

    # -----------------------
    # Remove a single lesson from classroom
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/lessons/<int:lesson_id>/remove",
        methods=["POST"],
        endpoint="instructor_remove_classroom_lesson"
    )
    @login_required
    def instructor_remove_classroom_lesson(classroom_id: int, lesson_id: int):
        classroom = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        ClassroomLesson.query.filter_by(classroom_id=classroom_id, lesson_id=lesson_id).delete()
        db.session.commit()
        flash("Lesson removed from classroom.", "success")
        return redirect(url_for("instructor_view_classroom", classroom_id=classroom_id))

    # -----------------------
    # Save classroom lessons (FORM POST from the picker)
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/lessons/save",
        methods=["POST"],
        endpoint="save_classroom_lessons"
    )
    @login_required
    def save_classroom_lessons(classroom_id: int):
        classroom = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        raw_ids = request.form.getlist("lesson_ids")  # e.g. ['3','7','9']
        try:
            selected_ids = [int(x) for x in raw_ids if str(x).strip()]
        except ValueError:
            selected_ids = []

        # Validate: each lesson must belong to the classroom's course
        allowed = {cl.lesson_id for cl in CourseLesson.query.filter_by(course_id=classroom.course_id)}
        for lid in selected_ids:
            if lid not in allowed:
                flash(f"Lesson {lid} does not belong to the selected course.", "danger")
                return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

        # Replace links with submitted selection, preserve submitted order
        ClassroomLesson.query.filter_by(classroom_id=classroom_id).delete()
        for sort_order, lid in enumerate(selected_ids):
            db.session.add(ClassroomLesson(classroom_id=classroom_id, lesson_id=lid, sort_order=sort_order))
        db.session.commit()

        flash("Lessons selection saved.", "success")
        return redirect(url_for("instructor_view_classroom", classroom_id=classroom.id))

    # -----------------------
    # JSON API: replace classroom lessons in bulk
    # -----------------------
    @app.route("/classrooms/<int:classroom_id>/lessons", methods=["POST"], endpoint="set_classroom_lessons")
    @login_required
    def set_classroom_lessons(classroom_id: int):
        classroom = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        data = request.get_json(force=True) or {}
        lesson_ids = data.get("lesson_ids", [])
        if not isinstance(lesson_ids, list):
            return jsonify({"error": "lesson_ids must be a list"}), 400

        allowed = {cl.lesson_id for cl in CourseLesson.query.filter_by(course_id=classroom.course_id)}
        for lid in lesson_ids:
            if lid not in allowed:
                return jsonify({"error": f"Lesson {lid} not in course"}), 400

        ClassroomLesson.query.filter_by(classroom_id=classroom_id).delete()
        for order, lid in enumerate(lesson_ids):
            db.session.add(ClassroomLesson(classroom_id=classroom_id, lesson_id=lid, sort_order=order))
        db.session.commit()

        return jsonify({"classroom_id": classroom_id, "lesson_ids": lesson_ids}), 200

    # -----------------------
    # Enroll students by classroom ID (CSV or multi-select)
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/enroll",
        methods=["GET", "POST"],
        endpoint="instructor_enroll_students"
    )
    @login_required
    def instructor_enroll_students(classroom_id: int):
        classroom = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        if request.method == "POST":
            # Accept either CSV text field or multi-select named 'student_ids'
            ids_field = (request.form.get("student_ids") or "").strip()
            ids_list = request.form.getlist("student_ids")  # for multi-select
            raw_ids = ids_list or [x.strip() for x in ids_field.split(",") if x.strip()]

            try:
                selected_ids = [int(x) for x in raw_ids]
            except ValueError:
                flash("student_ids must be integers.", "danger")
                return redirect(url_for("instructor_enroll_students", classroom_id=classroom.id))

            # Only approved students
            valid_ids = {
                r.id for r in
                User.query.filter(
                    User.id.in_(selected_ids),
                    User.role == "student",
                    User.status == "approved"
                ).with_entities(User.id).all()
            }

            # Avoid duplicates
            existing = {
                e.student_id for e in ClassroomEnrollment.query.filter(
                    ClassroomEnrollment.classroom_id == classroom.id,
                    ClassroomEnrollment.student_id.in_(list(valid_ids))
                )
            }
            to_create = list(valid_ids - existing)
            course = Course.query.get(classroom.course_id)
            for sid in to_create:
                db.session.add(ClassroomEnrollment(classroom_id=classroom.id, student_id=sid))
                # Create notification for enrolled student
                create_classroom_enrollment_notification(sid, classroom, course)
            db.session.commit()

            flash(f"Enrolled {len(to_create)} new student(s).", "success")
            return redirect(url_for("instructor_enroll_students", classroom_id=classroom.id))

        # GET: roster + selectable approved students
        enrollments = ClassroomEnrollment.query.filter_by(classroom_id=classroom.id).all()
        students = (
            User.query.filter(User.role == "student", User.status == "approved")
            .order_by(User.id.asc())
            .with_entities(User.id, User.first_name, User.last_name, User.email)
            .all()
        )
        return render_template(
            "instructor/enroll_students.html",
            classroom=classroom,
            enrollments=enrollments,
            students=students,
        )

    # -----------------------
    # Remove student from classroom
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/remove-student/<int:student_id>",
        methods=["POST"],
        endpoint="instructor_remove_student_from_classroom"
    )
    @login_required
    def instructor_remove_student_from_classroom(classroom_id: int, student_id: int):
        """Remove a student from a classroom"""
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))
        
        classroom = Classroom.query.get_or_404(classroom_id)
        if classroom.instructor_id != current_user.id:
            abort(403)
        
        # Find the enrollment
        enrollment = ClassroomEnrollment.query.filter_by(
            classroom_id=classroom_id,
            student_id=student_id
        ).first()
        
        if enrollment:
            student = User.query.get(student_id)
            student_name = f"{student.first_name} {student.last_name}" if student else f"Student #{student_id}"
            
            # Remove the enrollment
            db.session.delete(enrollment)
            db.session.commit()
            
            flash(f"{student_name} has been removed from the classroom.", "success")
        else:
            flash("Student is not enrolled in this classroom.", "warning")
        
        return redirect(url_for("instructor_view_classroom", classroom_id=classroom_id))

    # -----------------------
    # Delete classroom (button uses this; guarded by ownership)
    # -----------------------
    @app.route(
        "/instructor/classrooms/<int:classroom_id>/delete",
        methods=["POST"],
        endpoint="instructor_delete_classroom"
    )
    @login_required
    def instructor_delete_classroom(classroom_id: int):
        classroom = Classroom.query.get_or_404(classroom_id)
        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        db.session.delete(classroom)
        db.session.commit()
        flash("Classroom deleted.", "success")
        return redirect(url_for("instructor_list_classrooms"))
