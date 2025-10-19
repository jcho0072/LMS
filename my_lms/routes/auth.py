# routes/auth.py

from __future__ import annotations
from urllib.parse import urlparse

from flask import render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, current_user, login_required
from models import User, db


def register_routes(app):
    """
    Auth routes: login, logout, register.
    Policy:
      - ALL users (students/instructors/admins) must be 'approved' to log in.
      - New registrations are created as 'pending'.
    """

    # ---------- helpers ----------
    def _safe_next_url(next_value: str | None) -> str | None:
        """Allow only same-site relative paths to avoid open redirects."""
        if not next_value:
            return None
        try:
            ref = urlparse(next_value)
            # Only allow relative path (no scheme/netloc)
            if ref.scheme == "" and ref.netloc == "" and next_value.startswith("/"):
                return next_value
        except Exception:
            pass
        return None

    def _redirect_after_login(user: User):
        nxt = _safe_next_url(request.args.get("next"))
        if nxt:
            return redirect(nxt)
        # Land by role (adjust endpoints if yours differ)
        if user.role == "instructor":
            return redirect(url_for("instructor_dashboard") if "instructor_dashboard" in app.view_functions else url_for("home"))
        if user.role == "admin":
            return redirect(url_for("admin_dashboard") if "admin_dashboard" in app.view_functions else url_for("home"))
        # student (default)
        return redirect(url_for("student_my_courses") if "student_my_courses" in app.view_functions else url_for("home"))

    # ---------- login ----------
    @app.route("/login", methods=["GET", "POST"])
    def login():
        # If a logged-in user hits /login:
        if current_user.is_authenticated:
            if current_user.status != "approved":
                # Force logout if not approved yet
                logout_user()
                flash("Your account is not approved yet. Please wait for an administrator.", "warning")
                return redirect(url_for("login"))
            # Already logged in & approved -> send them on
            return _redirect_after_login(current_user)

        if request.method == "POST":
            identifier = (request.form.get("username") or "").strip()
            password   = request.form.get("password") or ""
            remember   = bool(request.form.get("remember"))

            # Normalize: emails are matched lowercased; usernames as-typed
            user = User.query.filter(
                (User.username == identifier) | (User.email == identifier.lower())
            ).first()

            if not user or not user.check_password(password):
                flash("Invalid username/email or password.", "danger")
                return redirect(url_for("login"))

            # Hard gate for ALL roles
            if user.status != "approved":
                if user.status == "pending":
                    flash("Your account is pending approval. Please wait for an administrator to approve it.", "warning")
                elif user.status == "rejected":
                    flash("Your account has been rejected. Please contact the administrator.", "danger")
                else:
                    flash("Your account is not approved yet.", "warning")
                return redirect(url_for("login"))

            login_user(user, remember=remember)
            flash(f"Welcome back, {user.username}!", "success")
            return _redirect_after_login(user)

        # GET
        return render_template("login.html")

    # ---------- logout ----------
    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been successfully logged out.", "info")
        return redirect(url_for("home"))

    # ---------- register ----------
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            # If user is logged in but not approved, log them out to avoid confusion
            if current_user.status != "approved":
                logout_user()
                flash("Please complete approval before accessing the site.", "warning")
                return redirect(url_for("login"))
            return redirect(url_for("home"))

        if request.method == "POST":
            title            = (request.form.get("title") or "").strip()
            first_name       = (request.form.get("first_name") or "").strip()
            last_name        = (request.form.get("last_name") or "").strip()
            username         = (request.form.get("username") or "").strip()
            email            = (request.form.get("email") or "").strip().lower()
            password         = request.form.get("password") or ""
            confirm_password = request.form.get("confirm_password") or ""
            role_raw         = (request.form.get("role") or "student").strip().lower()

            # Whitelist roles you support
            role = role_raw if role_raw in {"student", "instructor", "admin"} else "student"

            errors = False
            if not first_name or not last_name:
                flash("First name and last name are required.", "danger"); errors = True
            if not username:
                flash("Username is required.", "danger"); errors = True
            if not email:
                flash("Email is required.", "danger"); errors = True
            if password != confirm_password:
                flash("Passwords do not match.", "danger"); errors = True

            # Uniqueness (consider only non-rejected active records)
            if User.query.filter(User.username == username, User.status != "rejected").first():
                flash("Username already taken. Please choose a different one.", "danger"); errors = True
            if User.query.filter(User.email == email, User.status != "rejected").first():
                flash("Email address is already registered.", "danger"); errors = True

            if errors:
                return render_template("register.html")

            # If a previously rejected account re-applies, reset it to pending
            rejected_user = User.query.filter(
                ((User.username == username) | (User.email == email)) & (User.status == "rejected")
            ).first()

            if rejected_user:
                rejected_user.title      = title
                rejected_user.first_name = first_name
                rejected_user.last_name  = last_name
                rejected_user.role       = role
                rejected_user.status     = "pending"  # approval required for ALL roles
                rejected_user.set_password(password)
                db.session.commit()
                flash("Your account application has been resubmitted for approval.", "info")
                return redirect(url_for("login"))

            # Fresh account: ALWAYS pending
            new_user = User(
                title=title,
                first_name=first_name,
                last_name=last_name,
                username=username,
                email=email,
                role=role,
                status="pending",
            )
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash("Account created. An administrator must approve your account before you can log in.", "info")
            return redirect(url_for("login"))

        # GET
        return render_template("register.html")
