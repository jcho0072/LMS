import os
import uuid
from werkzeug.utils import secure_filename
from flask import current_app

def allowed_file(filename):
    """
    Check if the file extension is within the allowed range
    """
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in current_app.config["ALLOWED_EXTENSIONS"]
    )


def save_uploaded_file(file, subfolder: str = "") -> str | None:
    """
    Save the uploaded file safely to the server.
    Returns the relative path (to UPLOAD_FOLDER) if successful, else None.

    subfolder can be 'assignments', 'resources', or 'submissions', whatever name is relevant if a certain section needs assignments.
    """
    if not file or not file.filename:
        return None

    if not allowed_file(file.filename):
        return None

    # Make a unique filename: original base + uuid + extension
    original = secure_filename(file.filename)
    name, ext = os.path.splitext(original)
    unique_name = f"{name}_{uuid.uuid4().hex[:8]}{ext}"

    # Build full upload path
    upload_root = os.path.join(current_app.root_path, current_app.config["UPLOAD_FOLDER"])
    upload_dir = os.path.join(upload_root, subfolder) if subfolder else upload_root
    os.makedirs(upload_dir, exist_ok=True)

    full_path = os.path.join(upload_dir, unique_name)
    file.save(full_path)

    # Return relative path for DB storage
    rel_path = os.path.join(subfolder, unique_name) if subfolder else unique_name
    return rel_path

def file_url(filename: str) -> str:
    """
    Build a URL for serving uploaded files via Flask's static or dedicated route.
    """
    if not filename:
        return "#"
    base = current_app.config.get("UPLOAD_URL", "/uploads/")
    return os.path.join(base, filename)