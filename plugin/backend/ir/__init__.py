import io
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from .infer import read_statblock

router = APIRouter(prefix="/statblock", tags=["statblock"])
MAX_BYTES = 10 * 1024 * 1024

@router.post("/read")
def read_image(file: UploadFile = File(...), min_h: int | None = Form(None), name: str | None = Form(None)):
    #plain def runs in a worker thread, so the server is not blocked
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "image too large (max 10 MB)")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HTTPException(400, "not a valid image")
    try:
        return read_statblock(img, min_h, file.filename or "image.png", name)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except FileNotFoundError:
        raise HTTPException(503, "model files crnn.pt and chars.json not found")