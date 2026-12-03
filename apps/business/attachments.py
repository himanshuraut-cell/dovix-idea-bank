"""Files attached to tasks and financial records.

Files are stored outside MEDIA_ROOT, so the only way to reach one is the owner-checked download view.
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage

ALLOWED_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg", ".csv", ".xlsx", ".docx", ".txt")
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES_PER_RECORD = 10
# Leading bytes that a real file of each type starts with. Text formats (CSV, TXT) have no signature.
SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".xlsx": (b"PK\x03\x04",),
    ".docx": (b"PK\x03\x04",),
}


class AttachmentError(Exception):
    pass


def get_private_storage():
    return FileSystemStorage(location=settings.BASE_DIR / "private_uploads")


def upload_path(instance, filename):
    # The stored name is random, so the user's file name never becomes a path on disk.
    ext = os.path.splitext(filename)[1].lower()
    return f"attachments/{uuid.uuid4().hex}{ext}"


def clean_name(filename):
    return os.path.basename(filename or "").strip()[:200] or "file"


def validate_attachment(upload, existing_count):
    """Return the safe display name, or raise AttachmentError with a message for the user."""
    name = clean_name(upload.name)
    ext = os.path.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise AttachmentError("That file type is not allowed. Use PDF, PNG, JPG, CSV, XLSX, DOCX or TXT.")
    if upload.size == 0:
        raise AttachmentError("That file is empty.")
    if upload.size > MAX_FILE_BYTES:
        raise AttachmentError("Files must be 5 MB or smaller.")
    if existing_count >= MAX_FILES_PER_RECORD:
        raise AttachmentError(f"This record already has {MAX_FILES_PER_RECORD} files. Remove one before adding another.")
    signatures = SIGNATURES.get(ext)
    if signatures:
        head = upload.read(8)
        upload.seek(0)
        if not any(head.startswith(signature) for signature in signatures):
            raise AttachmentError("The file contents do not match its extension.")
    return name
