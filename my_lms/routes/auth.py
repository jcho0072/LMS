from flask import render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, current_user, login_required
from models import User, db

def register_routes(app):
    """
    Register all auth-related routes: login, logout, register.
    """

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        """
        User log in
        """
        # If user is already authenticated, redirect to home
        if current_user.is_authenticated:
            flash('You are already logged in.', 'info')
            return redirect(url_for('home'))

        # Handle POST request
        if request.method == 'POST':
            # Get form data
            identifier = request.form.get('username')
            password = request.form.get('password')
            remember = True if request.form.get('remember') else False

            # Find the user
            user = User.query.filter((User.username == identifier) | (User.email == identifier)).first()

            # Validate user & password
            if not user or not user.check_password(password):
                flash('Invalid username/email or password.', 'danger')
                return render_template('login.html')

            # Check user account status
            if user.status != 'approved':
                if user.status == 'pending':
                    flash('Your account is pending approval. Please wait for administrator approval before logging in.', 'warning')
                elif user.status == 'rejected':
                    flash('Your account has been rejected. Please contact administrator.', 'danger')
                return render_template('login.html')

            # Login user
            login_user(user, remember=remember)
            flash(f'Welcome back, {user.username}!', 'success')
            return redirect(url_for('home'))

        # Display login page
        return render_template('login.html')

    @app.route('/logout')
    @login_required
    def logout():
        """
        User log out
        """
        logout_user()
        flash('You have been successfully logged out.', 'info')
        return redirect(url_for('home'))

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        """
        User register a new account
        """
        if current_user.is_authenticated:
            return redirect(url_for('home'))

        if request.method == 'POST':
            # Get form data
            title = request.form.get('title')
            first_name = request.form.get('first_name')
            last_name = request.form.get('last_name')
            username = request.form.get('username')
            email = request.form.get('email')
            password = request.form.get('password')
            confirm_password = request.form.get('confirm_password')
            role = request.form.get('role')

            errors = False

            if not first_name or not last_name:
                flash('First name and last name are required.', 'danger')
                errors = True

            # Username unique (except rejected)
            existing_user = User.query.filter(
                User.username == username,
                User.status != 'rejected'
            ).first()
            if existing_user:
                flash('Username already taken. Please choose a different one.', 'danger')
                errors = True

            # Email unique (except rejected)
            existing_email = User.query.filter(
                User.email == email,
                User.status != 'rejected'
            ).first()
            if existing_email:
                flash('Email address is already registered.', 'danger')
                errors = True

            # Password confirm
            if password != confirm_password:
                flash('Passwords do not match. Please try again.', 'danger')
                errors = True

            if errors:
                return render_template('register.html')

            # Resubmit a rejected account if same identifier
            rejected_user = User.query.filter(
                (User.username == username) | (User.email == email),
                User.status == 'rejected'
            ).first()

            if rejected_user:
                rejected_user.title = title
                rejected_user.first_name = first_name
                rejected_user.last_name = last_name
                rejected_user.role = role
                rejected_user.status = 'pending'
                rejected_user.set_password(password)
                db.session.commit()
                flash('Your account application has been resubmitted for approval!', 'info')
            else:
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
                flash('Your account has been created successfully! Please wait for administrator approval before logging in.', 'info')

            return redirect(url_for('login'))

        return render_template('register.html')
