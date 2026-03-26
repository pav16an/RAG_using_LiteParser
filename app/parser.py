import os
import logging
from liteparse import LiteParse

logger = logging.getLogger(__name__)
_parser = LiteParse()

def extract_text(file_bytes: bytes, filename: str) -> str:
    try:
        result = _parser.parse(
            file_bytes,
            ocr_enabled=True,
            ocr_language=os.getenv("LITEPARSE_OCR_LANGUAGE", "en"),
        )
        text = result.text or ""
        logger.info("Parsed '%s' → %d chars", filename, len(text))
        return text
    except Exception as exc:
        logger.error("LiteParse failed for '%s': %s", filename, exc)
        return ""