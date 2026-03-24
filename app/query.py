from __future__ import annotations

import difflib
import os
import re
from typing import Any

from openai import OpenAI

from app.config import load_env_file


load_env_file()

DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")


def _normalize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _score_chunk(chunk: dict[str, Any], question: str, question_terms: set[str]) -> float:
    chunk_terms = chunk["terms"]
    score = 0.0

    exact_matches = question_terms & chunk_terms
    score += float(len(exact_matches))

    chunk_term_list = list(chunk_terms)
    for term in question_terms - exact_matches:
        if len(term) < 4:
            continue

        close_matches = difflib.get_close_matches(term, chunk_term_list, n=1, cutoff=0.8)
        if close_matches:
            score += 0.75

    question_lower = question.lower()
    chunk_text_lower = chunk["text"].lower()
    if question_lower in chunk_text_lower:
        score += 3

    return score


def retrieve_chunks(index: dict[str, Any], question: str, top_k: int = 3) -> list[dict[str, Any]]:
    question = question.strip()
    if not question:
        return []

    question_terms = _normalize(question)
    scored_chunks: list[tuple[float, int, dict[str, Any]]] = []

    for chunk in index.get("chunks", []):
        score = _score_chunk(chunk, question, question_terms)

        if score > 0:
            scored_chunks.append((score, chunk["id"], chunk))

    if not scored_chunks:
        return index.get("chunks", [])[:top_k]

    scored_chunks.sort(key=lambda item: (-item[0], item[1]))
    return [chunk for _, _, chunk in scored_chunks[:top_k]]


def _format_context(chunks: list[dict[str, Any]]) -> str:
    sections = []
    for chunk in chunks:
        sections.append(f"Chunk {chunk['id']}:\n{chunk['text']}")
    return "\n\n".join(sections)


def _fallback_answer(chunks: list[dict[str, Any]], message: str | None = None) -> dict[str, Any]:
    context = "\n\n".join(chunk["text"] for chunk in chunks) if chunks else "No relevant content found."
    response = {
        "answer": context,
        "context": [chunk["text"] for chunk in chunks],
        "model": None,
        "used_llm": False,
    }
    if message:
        response["warning"] = message
    return response


def _generate_llm_answer(question: str, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return _fallback_answer(chunks, "OPENAI_API_KEY is not set, so returning retrieved context only.")

    client = OpenAI(api_key=api_key)
    context = _format_context(chunks)
    instructions = (
        "You are answering questions about an uploaded document. "
        "Use only the provided context. "
        "If the answer is not in the context, say that clearly. "
        "Keep the answer concise and factual."
    )
    user_input = f"Question: {question}\n\nContext:\n{context}"

    response = client.responses.create(
        model=DEFAULT_MODEL,
        instructions=instructions,
        input=user_input,
        temperature=0.2,
        max_output_tokens=400,
    )

    answer_text = getattr(response, "output_text", "").strip()
    if not answer_text:
        answer_text = "The model did not return any text."

    return {
        "answer": answer_text,
        "context": [chunk["text"] for chunk in chunks],
        "model": DEFAULT_MODEL,
        "used_llm": True,
    }


def ask_question(index: dict[str, Any], question: str, top_k: int = 3) -> dict[str, Any]:
    if not question.strip():
        return {
            "answer": "Please provide a non-empty query.",
            "context": [],
            "model": None,
            "used_llm": False,
        }

    chunks = retrieve_chunks(index, question, top_k=top_k)

    try:
        return _generate_llm_answer(question, chunks)
    except Exception as exc:
        return _fallback_answer(chunks, f"LLM request failed: {exc}")
