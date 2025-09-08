from flask import render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, current_user, login_required
from models import User, db

def register_routes(app):
    """
    Register all related routes, i.e. login, logout, refister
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
            
            # Find out the user
            user = User.query.filter((User.username == identifier) | (User.email == identifier)).first()
            
            # Check if user exists
            if not user:
                flash('Invalid username/email or password.', 'danger')
                return render_template('login.html')
            
            # Verify password
            if not user.check_password(password):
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
            # Redirect to home after successful login
            return redirect(url_for('home'))
        
        # Display login page
        return render_template('login.html')

    @app.route('/logout')
    @login_required
    def logout():
        """
        User log out
        """
        # Logout current user
        logout_user()
        flash('You have been successfully logged out.', 'info')
        # Redirct to home page
        return redirect(url_for('home'))

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        """
        User register a new account
        """
        # If user is already authenticated, redirect to home
        if current_user.is_authenticated:
            return redirect(url_for('home'))
        
        # Handle POST request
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

            # Validate required fields
            if not first_name or not last_name:
                flash('First name and last name are required.', 'danger')
                errors = True

            # Check if username is already taken
            existing_user = User.query.filter(
                User.username == username,
                User.status != 'rejected'
            ).first()
            
            if existing_user:
                flash('Username already taken. Please choose a different one.', 'danger')
                errors = True

            # Check if email is already registered
            existing_email = User.query.filter(
                User.email == email,
                User.status != 'rejected'
            ).first()
            
            if existing_email:
                flash('Email address is already registered.', 'danger')
                errors = True

            # Verify password confirmation
            if password != confirm_password:
                flash('Passwords do not match. Please try again.', 'danger')
                errors = True

            # If there are errors, re-render the registration form
            if errors:
                return render_template('register.html')

            # Check if there's a rejected user with same username or email
            rejected_user = User.query.filter(
                (User.username == username) | (User.email == email),
                User.status == 'rejected'
            ).first()
            
            if rejected_user:
                # Update rejected user information and resubmit
                rejected_user.title = title
                rejected_user.first_name = first_name
                rejected_user.last_name = last_name
                rejected_user.role = role
                rejected_user.status = 'pending'
                rejected_user.set_password(password)
                
                db.session.commit()
                flash('Your account application has been resubmitted for approval!', 'info')
            else:
                # Create new user account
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

            # Redirect to login page after successful registration
            return redirect(url_for('login'))

        # Display registration page
        return render_template('register.html')