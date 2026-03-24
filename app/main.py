from __future__ import annotations

from pathlib import Path
import shutil

from fastapi import FastAPI, File, HTTPException, UploadFile

from app.embed import create_index
from app.query import ask_question

app = FastAPI()
DATA_DIR = Path("data")
index = None


@app.get("/")
def home():
    return {"message": "RAG API is running"}


@app.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    global index

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    file_path = DATA_DIR / file.filename

    with file_path.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        index = create_index(str(file_path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {"message": "File processed successfully", "source": str(file_path)}


@app.get("/query")
def query(q: str):
    if index is None:
        raise HTTPException(status_code=400, detail="Upload a file first.")

    return ask_question(index, q)
