import os
import re
import uuid
from pathlib import Path
from fastapi import HTTPException, UploadFile, status
from backend.config import settings

ALLOWED_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "text/plain",
}


def sanitize_filename(name: str) -> str:
    base = os.path.basename(name or "file")
    base = re.sub(r"[^\w.\- ]+", "_", base)
    return base[:180] or "evidence_file"


async def save_evidence_file(upload: UploadFile) -> dict:
    original = sanitize_filename(upload.filename or "evidence")
    ext = Path(original).suffix.lower()
    if ext not in settings.ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(settings.ALLOWED_UPLOAD_EXTENSIONS))}.",
        )

    if upload.content_type and upload.content_type.lower() not in ALLOWED_CONTENT_TYPES:
        # Allow octet-stream only if extension matched strictly
        if upload.content_type.lower() != "application/octet-stream":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file content type '{upload.content_type}'.",
            )

    content = await upload.read()
    size = len(content)
    if size == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if size > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    stored_name = f"{uuid.uuid4().hex}{ext}"
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = settings.UPLOAD_DIR / stored_name
    target.write_bytes(content)

    return {
        "original_filename": original,
        "stored_filename": stored_name,
        "content_type": upload.content_type or "application/octet-stream",
        "file_size_bytes": size,
    }
