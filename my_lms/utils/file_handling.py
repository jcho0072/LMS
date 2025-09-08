import os
from werkzeug.utils import secure_filename
from flask import current_app

def allowed_file(filename):
    """
    Check if the file extension is within the allowed range
    """
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in current_app.config['ALLOWED_EXTENSIONS']

def save_uploaded_file(file):
    """
    Save the uploaded files safely to the server
    """
    if file and allowed_file(file.filename):
        # Secure file names to prevent path traversal attacks
        filename = secure_filename(file.filename)
        # Get the complete path of the uploaded directory
        upload_dir = os.path.join(current_app.root_path, current_app.config['UPLOAD_FOLDER'])
        # Recursively create the upload directory
        os.makedirs(upload_dir, exist_ok=True)
        # Build a complete file path
        file_path = os.path.join(upload_dir, filename)
        file.save(file_path)
        return filename
    return None