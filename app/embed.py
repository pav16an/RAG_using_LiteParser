from __future__ import annotations

import re
from pathlib import Path

from app.parser import extract_text_from_file


def _normalize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _chunk_text(text: str, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    if not text:
        return []

    blocks = [block.strip() for block in re.split(r"\n{2,}", text) if block.strip()]
    if not blocks:
        return []

    chunks: list[str] = []
    current_parts: list[str] = []
    current_length = 0

    for block in blocks:
        block_length = len(block)

        if block_length > chunk_size:
            if current_parts:
                chunks.append("\n\n".join(current_parts).strip())
                current_parts = []
                current_length = 0

            start = 0
            step = max(chunk_size - overlap, 1)
            while start < block_length:
                piece = block[start : start + chunk_size].strip()
                if piece:
                    chunks.append(piece)
                start += step
            continue

        projected_length = current_length + block_length + (2 if current_parts else 0)
        if current_parts and projected_length > chunk_size:
            chunks.append("\n\n".join(current_parts).strip())
            current_parts = [block]
            current_length = block_length
            continue

        current_parts.append(block)
        current_length = projected_length

    if current_parts:
        chunks.append("\n\n".join(current_parts).strip())

    return chunks


def create_index(file_path: str) -> dict:
    source_path = Path(file_path)
    text = extract_text_from_file(source_path)
    chunks = _chunk_text(text)
    if not chunks:
        raise ValueError("No text chunks were created from the uploaded file.")

    indexed_chunks = [
        {
            "id": idx,
            "text": chunk,
            "terms": set(_normalize(chunk)),
        }
        for idx, chunk in enumerate(chunks)
    ]

    return {
        "source": str(source_path),
        "text": text,
        "chunks": indexed_chunks,
    }
