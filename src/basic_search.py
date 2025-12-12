import os
import sqlite3
import re
from typing import List, Dict, Tuple

from database import DB_PATH


def _get_all_resumes_from_db() -> List[Tuple[int, str, str]]:
    """
    Load all resumes from the SQLite database.
    Returns list of (id, filename, text_content).
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id, filename, text_content FROM resumes")
    rows = cursor.fetchall()
    conn.close()
    return rows


def _tokenize(text: str) -> List[str]:
    """Lowercase and split into words."""
    return re.findall(r"\b\w+\b", text.lower())


def _compute_score(text: str, query_tokens: List[str]) -> int:
    """
    Very simple scoring:
    - Count how many times each query token appears in the text.
    """
    text_lower = text.lower()
    score = 0
    for token in query_tokens:
        # Count whole-word matches
        matches = re.findall(rf"\b{re.escape(token)}\b", text_lower)
        score += len(matches)
    return score


def _make_snippet(text: str, query_tokens: List[str], snippet_len: int = 200) -> str:
    """
    Build a short snippet around the first occurrence of any query token.
    """
    text_lower = text.lower()
    first_pos = -1

    for token in query_tokens:
        idx = text_lower.find(token.lower())
        if idx != -1 and (first_pos == -1 or idx < first_pos):
            first_pos = idx

    if first_pos == -1:
        # no token found, just return the beginning
        return text[:snippet_len] + ("..." if len(text) > snippet_len else "")

    start = max(0, first_pos - snippet_len // 2)
    end = min(len(text), start + snippet_len)
    snippet = text[start:end]

    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."

    return snippet


def search_resumes_basic(query: str, limit: int = 5) -> List[Dict]:
    """
    Basic keyword search over all resumes in the DB.
    Returns a list of dicts with: id, filename, score, snippet.
    """
    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    rows = _get_all_resumes_from_db()

    scored: List[Dict] = []
    for rid, filename, text_content in rows:
        if not text_content:
            continue

        score = _compute_score(text_content, query_tokens)
        if score <= 0:
            continue

        snippet = _make_snippet(text_content, query_tokens)
        scored.append(
            {
                "id": rid,
                "filename": filename,
                "score": score,
                "snippet": snippet,
            }
        )

    # sort by score descending
    scored.sort(key=lambda x: x["score"], reverse=True)

    return scored[:limit]
