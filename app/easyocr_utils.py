from __future__ import annotations

import io
import os
from functools import lru_cache
from pathlib import Path
from typing import Iterable


LANGUAGE_ALIASES = {
    "eng": "en",
}
DEFAULT_EASYOCR_HOME = Path(__file__).resolve().parent.parent / ".cache" / "easyocr"


def normalize_languages(language: str) -> list[str]:
    raw_languages = [part.strip().lower() for part in language.split(",") if part.strip()]
    if not raw_languages:
        return ["en"]

    return [LANGUAGE_ALIASES.get(lang, lang) for lang in raw_languages]


def get_easyocr_module_path() -> Path:
    configured = os.getenv("EASYOCR_MODULE_PATH") or os.getenv("MODULE_PATH")
    if configured:
        return Path(configured).expanduser()

    return DEFAULT_EASYOCR_HOME


@lru_cache(maxsize=8)
def get_easyocr_reader(language_key: str):
    try:
        import easyocr
    except ImportError as exc:
        raise RuntimeError(
            "EasyOCR is not installed in the active venv. Install it with 'pip install easyocr'."
        ) from exc

    languages = normalize_languages(language_key)
    gpu_enabled = os.getenv("EASYOCR_GPU", "false").strip().lower() in {"1", "true", "yes"}
    module_path = get_easyocr_module_path()
    model_storage_directory = module_path / "model"
    user_network_directory = module_path / "user_network"
    model_storage_directory.mkdir(parents=True, exist_ok=True)
    user_network_directory.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("EASYOCR_MODULE_PATH", str(module_path))

    return easyocr.Reader(
        languages,
        gpu=gpu_enabled,
        model_storage_directory=str(model_storage_directory),
        user_network_directory=str(user_network_directory),
        verbose=False,
    )


def to_bbox(points: Iterable[Iterable[float]]) -> list[float]:
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def extract_image_ocr_results(payload: bytes, language: str = "en") -> list[dict[str, object]]:
    if not payload:
        raise ValueError("Uploaded file is empty.")

    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "OCR image dependencies are missing in the active venv. Install 'pillow' and 'numpy'."
        ) from exc

    try:
        image = Image.open(io.BytesIO(payload)).convert("RGB")
    except Exception as exc:
        raise ValueError("Uploaded file is not a readable image.") from exc

    try:
        reader = get_easyocr_reader(language)
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"EasyOCR initialization failed: {exc}") from exc

    try:
        results = reader.readtext(np.array(image), detail=1, paragraph=False)
    except Exception as exc:
        raise RuntimeError(f"EasyOCR failed: {exc}") from exc

    normalized_results: list[dict[str, object]] = []
    for item in results:
        if len(item) < 3:
            continue

        points, text, confidence = item[0], item[1], item[2]
        normalized_results.append(
            {
                "text": str(text).strip(),
                "bbox": to_bbox(points),
                "confidence": float(confidence),
            }
        )

    return normalized_results
