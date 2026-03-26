"""
main.py — FastAPI app. Upload a document, get extracted text back.
No LLM. No chunking. Just LiteParse.
"""

import logging
from pathlib import Path

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse

from app.parser import extract_text

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="LiteParse Text Extractor")

DATA_DIR = Path("data")
DATA_DIR.mkdir(exist_ok=True)

# Store last extracted text in memory
_state: dict = {}


@app.get("/")
def root():
    return {"message": "LiteParse text extractor is running"}


@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    raw = await file.read()

    text = extract_text(raw, filename=file.filename)

    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail=f"No text could be extracted from '{file.filename}'."
        )

    dest = DATA_DIR / file.filename
    dest.write_bytes(raw)

    _state["filename"] = file.filename
    _state["text"] = text

    return JSONResponse({
        "message": "Text extracted successfully",
        "filename": file.filename,
        "chars": len(text),
        "text": text,
    })


@app.get("/text")
def get_text():
    if not _state:
        raise HTTPException(status_code=404, detail="No document uploaded yet.")
    return JSONResponse({
        "filename": _state["filename"],
        "chars": len(_state["text"]),
        "text": _state["text"],
    })


@app.get("/status")
def status():
    if not _state:
        return {"uploaded": False}
    return {
        "uploaded": True,
        "filename": _state["filename"],
        "chars": len(_state["text"]),
    }