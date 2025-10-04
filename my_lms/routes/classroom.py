# routes/classroom.py
from datetime import date
from flask import render_template, redirect, url_for, flash, request, jsonify, abort
from flask_login import login_required, current_user
from models import User, Course, db, User, Classroom, ClassroomEnrollment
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
            course_id = request.form.get("course_id", type=int)

            if not name:
                flash("Name is required.", "danger"); return redirect(request.url)
            if not start_date_str:
                flash("Start date is required (YYYY-MM-DD).", "danger"); return redirect(request.url)
            if not duration_weeks or duration_weeks <= 0:
                flash("Duration (weeks) must be a positive integer.", "danger"); return redirect(request.url)
            if not course_id or not Course.query.filter_by(id=course_id, instructor_id=current_user.id).first():
                flash("Please choose a valid course.", "danger"); return redirect(request.url)
    
            c = Classroom(
                name=name,
                code=new_code(),
                start_date=parse_date(start_date_str),
                duration_weeks=duration_weeks,
                instructor_id=current_user.id,
                course_id=course_id,
            )
            db.session.add(c)
            db.session.commit()
            flash(f'Classroom "{c.name}" created. Code: {c.code}', "success")
            return redirect(url_for("instructor_list_classrooms"))
        
        # GET request:
        courses = Course.query.filter_by(instructor_id=current_user.id).order_by(Course.title).all()
        return render_template("instructor/classroom_create.html", courses=courses)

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
        return render_template("instructor/classroom_detail.html", classroom=c, enrollments=enrollments, instructor=instr)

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
