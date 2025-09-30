from flask import render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, current_user, login_required
from models import User, db

def register_routes(app):
    """
    Auth routes: login, logout, register.
    Policy:
      - ALL users (students/instructors/admins) require admin approval before they can log in.
    """

    # ---------- helpers ----------
    def _redirect_after_login(user: User):
        target = request.args.get("next")
        if target:
            return redirect(target)
        # Land by role (adjust endpoints if yours differ)
        if user.role == "instructor":
            return redirect(url_for("instructor_dashboard") if "instructor_dashboard" in app.view_functions else url_for("home"))
        if user.role == "admin":
            return redirect(url_for("admin_dashboard") if "admin_dashboard" in app.view_functions else url_for("home"))
        return redirect(url_for("student_my_courses") if "student_my_courses" in app.view_functions else url_for("home"))

    # ---------- login ----------
    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if current_user.is_authenticated:
            flash('You are already logged in.', 'info')
            return redirect(url_for('home'))

        if request.method == 'POST':
            identifier = (request.form.get('username') or '').strip()
            password   = request.form.get('password') or ''
            remember   = bool(request.form.get('remember'))

            user = User.query.filter((User.username == identifier) | (User.email == identifier)).first()

            if not user or not user.check_password(password):
                flash('Invalid username/email or password.', 'danger')
                # PRG pattern to avoid resubmission and keep flashes clean
                return redirect(url_for('login'))

            # Gate for ALL roles: must be approved
            if user.status != 'approved':
                if user.status == 'pending':
                    flash('Your account is pending approval. Please wait for an administrator to approve it.', 'warning')
                elif user.status == 'rejected':
                    flash('Your account has been rejected. Please contact the administrator.', 'danger')
                else:
                    flash('Your account is not approved yet.', 'warning')
                return redirect(url_for('login'))

            login_user(user, remember=remember)
            flash(f'Welcome back, {user.username}!', 'success')
            return _redirect_after_login(user)

        return render_template('login.html')

    # ---------- logout ----------
    @app.route('/logout')
    @login_required
    def logout():
        logout_user()
        flash('You have been successfully logged out.', 'info')
        return redirect(url_for('home'))

    # ---------- register ----------
    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for('home'))

        if request.method == 'POST':
            title            = (request.form.get('title') or '').strip()
            first_name       = (request.form.get('first_name') or '').strip()
            last_name        = (request.form.get('last_name') or '').strip()
            username         = (request.form.get('username') or '').strip()
            email            = (request.form.get('email') or '').strip()
            password         = request.form.get('password') or ''
            confirm_password = request.form.get('confirm_password') or ''
            role             = (request.form.get('role') or 'student').strip().lower()

            errors = False
            if not first_name or not last_name:
                flash('First name and last name are required.', 'danger'); errors = True
            if not username:
                flash('Username is required.', 'danger'); errors = True
            if not email:
                flash('Email is required.', 'danger'); errors = True
            if password != confirm_password:
                flash('Passwords do not match.', 'danger'); errors = True

            # Uniqueness (ignore previously rejected only if you allow resubmission)
            if User.query.filter(User.username == username, User.status != 'rejected').first():
                flash('Username already taken. Please choose a different one.', 'danger'); errors = True
            if User.query.filter(User.email == email, User.status != 'rejected').first():
                flash('Email address is already registered.', 'danger'); errors = True

            if errors:
                return render_template('register.html')

            # Allow resubmission for previously rejected accounts: set back to pending
            rejected_user = User.query.filter(
                ((User.username == username) | (User.email == email)) & (User.status == 'rejected')
            ).first()

            if rejected_user:
                rejected_user.title      = title
                rejected_user.first_name = first_name
                rejected_user.last_name  = last_name
                rejected_user.role       = role
                rejected_user.status     = 'pending'      # approval required for ALL roles
                rejected_user.set_password(password)
                db.session.commit()
                flash('Your account application has been resubmitted for approval.', 'info')
                return redirect(url_for('login'))

            # Fresh account: ALWAYS pending (instructor/student/admin)
            new_user = User(
                title=title,
                first_name=first_name,
                last_name=last_name,
                username=username,
                email=email,
                role=role,
                status='pending'
            )
            new_user.set_password(password)
            db.session.add(new_user)
            db.session.commit()

            flash('Account created. An administrator must approve your account before you can log in.', 'info')
            return redirect(url_for('login'))

        return render_template('register.html')
