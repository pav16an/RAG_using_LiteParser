from __future__ import annotations

from fastapi import FastAPI, File, HTTPException, UploadFile

from app.config import load_env_file
from app.easyocr_utils import extract_image_ocr_results


load_env_file()

app = FastAPI(title="EasyOCR Server")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/ocr")
async def ocr(file: UploadFile = File(...), language: str = "en") -> dict[str, list[dict[str, object]]]:
    payload = await file.read()
    try:
        return {"results": extract_image_ocr_results(payload, language)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
