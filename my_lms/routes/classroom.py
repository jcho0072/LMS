# routes/classroom.py
from datetime import date
from flask import render_template, redirect, url_for, flash, request, jsonify, abort
from flask_login import login_required, current_user
from models import db, User, Classroom, CourseLesson, Lesson, ClassroomLesson, ClassroomEnrollment
import secrets, string

ALPHABET = string.ascii_uppercase + string.digits
def new_code(n=8): return ''.join(secrets.choice(ALPHABET) for _ in range(n))

def parse_date(s):
    try: return date.fromisoformat(s)
    except Exception: abort(400, description="start_date must be YYYY-MM-DD")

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
            name = (request.form.get("name") or "").strip()
            start_date_str = request.form.get("start_date")
            duration_weeks = request.form.get("duration_weeks", type=int)
            if not name:
                flash("Name is required.", "danger"); return redirect(request.url)
            if not start_date_str:
                flash("Start date is required (YYYY-MM-DD).", "danger"); return redirect(request.url)
            if not duration_weeks or duration_weeks <= 0:
                flash("Duration (weeks) must be a positive integer.", "danger"); return redirect(request.url)

            c = Classroom(
                name=name,
                code=new_code(),
                start_date=parse_date(start_date_str),
                duration_weeks=duration_weeks,
                instructor_id=current_user.id,
            )
            db.session.add(c)
            db.session.commit()
            flash(f'Classroom "{c.name}" created. Code: {c.code}', "success")
            return redirect(url_for("instructor_list_classrooms"))

        return render_template("instructor/classroom_create.html")

    # -----------------------
    # Instructor: list my classrooms
    # -----------------------
    @app.route("/instructor/classrooms")
    @login_required
    def instructor_list_classrooms():
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        classes = Classroom.query.filter_by(instructor_id=current_user.id)\
                                 .order_by(Classroom.created_at.desc()).all()
        return render_template("instructor/classroom_list.html", classrooms=classes)

    # -----------------------
    # Instructor: view one classroom (with roster)
    # -----------------------
    @app.route("/instructor/classrooms/<string:code>")
    @login_required
    def instructor_view_classroom(code):
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        c = Classroom.query.filter_by(code=code, instructor_id=current_user.id).first_or_404()

        # updated with instructor
        instr = User.query.get(c.instructor_id)
        
        enrollments = ClassroomEnrollment.query.filter_by(classroom_id=c.id).all()

        allowed_lessons = (
                        db.session.query(Lesson)
                        .join(CourseLesson, CourseLesson.lesson_id == Lesson.id)
                        .filter(CourseLesson.course_id == c.course_id)
                        .order_by(Lesson.order, Lesson.title)
                        .all()
                            )

        return render_template(
                "instructor/classroom_detail.html",
                classroom=c,
                enrollments=enrollments,
                instructor=instr,
                allowed_lessons= allowed_lessons,
            )

    # -----------------------
    # Instructor: enroll students (bulk by user IDs)
    # -----------------------
    @app.route("/instructor/classrooms/<string:code>/enroll", methods=["GET", "POST"])
    @login_required
    def instructor_enroll_students(code):
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        c = Classroom.query.filter_by(code=code, instructor_id=current_user.id).first_or_404()

        if request.method == "POST":
            ids_raw = (request.form.get("student_ids") or "").strip()
            try:
                ids = [int(x) for x in ids_raw.split(",") if x.strip()]
            except ValueError:
                flash("student_ids must be comma-separated integers.", "danger")
                return redirect(url_for("instructor_enroll_students", code=code))

            # insert if not exists
            existing = {e.student_id for e in ClassroomEnrollment.query.filter(
                ClassroomEnrollment.classroom_id == c.id,
                ClassroomEnrollment.student_id.in_(ids)
            )}
            to_create = [sid for sid in ids if sid not in existing]
            for sid in to_create:
                db.session.add(ClassroomEnrollment(classroom_id=c.id, student_id=sid))
            db.session.commit()
            flash(f"Enrolled {len(to_create)} new students.", "success")
            return redirect(url_for("instructor_enroll_students", code=code))  # redirect to GET

        # GET request: fetch current enrollments
        enrollments = ClassroomEnrollment.query.filter_by(classroom_id=c.id).all()
        return render_template(
            "instructor/enroll_students.html",
            classroom=c,
            enrollments=enrollments
        )
    

    # inside register_routes(app)

    @app.route("/instructor/classrooms/<int:cid>/lessons/add", methods=["POST"])
    @login_required
    def instructor_add_classroom_lesson(cid):
        if current_user.role != "instructor":
            flash("Access denied. Instructors only.", "danger")
            return redirect(url_for("home"))

        classroom = Classroom.query.get_or_404(cid)
        if classroom.instructor_id != current_user.id:
            abort(403)

        lesson_id = request.form.get("lesson_id", type=int)
        if not lesson_id:
            flash("lesson_id is required.", "danger")
            return redirect(url_for("instructor_view_classroom", code=classroom.code))

        # ensure lesson belongs to the classroom's course
        allowed = {
            cl.lesson_id
            for cl in CourseLesson.query.filter_by(course_id=classroom.course_id)
        }
        if lesson_id not in allowed:
            flash("Lesson does not belong to the selected course.", "danger")
            return redirect(url_for("instructor_view_classroom", code=classroom.code))

        # idempotency, no duplicating the link
        exists = ClassroomLesson.query.filter_by(
            classroom_id=cid, lesson_id=lesson_id
        ).first()
        if exists:
            flash("Lesson is already in this classroom.", "info")
            return redirect(url_for("instructor_view_classroom", code=classroom.code))

        db.session.add(ClassroomLesson(classroom_id=cid, lesson_id=lesson_id))
        db.session.commit()
        flash("Lesson added to classroom.", "success")
        return redirect(url_for("instructor_view_classroom", code=classroom.code))
    
    

    # JSON API for Implement POST /classrooms/{id}/lessons API
    @app.route("/classrooms/<int:cid>/lessons", methods=["POST"])
    @login_required
    def set_classroom_lessons(cid):
        classroom = Classroom.query.get_or_404(cid)

        if current_user.role != "instructor" or classroom.instructor_id != current_user.id:
            abort(403)

        data = request.get_json(force=True) or {}
        lesson_ids = data.get("lesson_ids", [])
        if not isinstance(lesson_ids, list):
            return jsonify({"error": "lesson_ids must be a list"}), 400

        # Validate: all lessons belong to course
        allowed = {cl.lesson_id for cl in CourseLesson.query.filter_by(course_id=classroom.course_id)}
        for lid in lesson_ids:
            if lid not in allowed:
                return jsonify({"error": f"Lesson {lid} not in course"}), 400

        # Replace existing rows
        ClassroomLesson.query.filter_by(classroom_id=cid).delete()
        for order, lid in enumerate(lesson_ids):
            db.session.add(ClassroomLesson(classroom_id=cid, lesson_id=lid, sort_order=order))
        db.session.commit()

        return jsonify({"classroom_id": cid, "lesson_ids": lesson_ids}), 200



    # OPTIONAL JSON API versions , unlikely to be used for now 
    @app.route("/api/classrooms", methods=["POST"])
    @login_required
    def api_create_classroom():
        if current_user.role != "instructor":
            abort(403)
        data = request.get_json(force=True) or {}
        name = (data.get("name") or "").strip()
        start_date = data.get("start_date")
        duration_weeks = data.get("duration_weeks")
        if not name or not start_date or not isinstance(duration_weeks, int) or duration_weeks <= 0:
            return jsonify({"error": "name, start_date (YYYY-MM-DD), duration_weeks>0 required"}), 400
        c = Classroom(
            name=name,
            code=new_code(),
            start_date=parse_date(start_date),
            duration_weeks=duration_weeks,
            instructor_id=current_user.id,
        )
        db.session.add(c); db.session.commit()
        return jsonify({
            "id": c.id, "code": c.code, "name": c.name,
            "start_date": c.start_date.isoformat(),
            "duration_weeks": c.duration_weeks
        }), 201
