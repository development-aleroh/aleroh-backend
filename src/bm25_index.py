import os
import sqlite3
import pickle
from typing import List, Tuple

from rank_bm25 import BM25Okapi
import re

# -------- PATHS (match app.py) --------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "resumes.db")
BM25_PATH = os.path.join(BASE_DIR, "data", "bm25_index.pkl")


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _tokenize_for_bm25(text: str) -> List[str]:
    """
    Simple tokenizer for BM25.
    We keep it independent from app.py to avoid circular imports.
    """
    tokens = re.findall(r"[a-zA-Z0-9+]+", (text or "").lower())
    return [t for t in tokens if len(t) > 2]


def build_bm25_index():
    """
    Build BM25 index over all resumes in the DB and save to disk.
    """
    os.makedirs(os.path.dirname(BM25_PATH), exist_ok=True)

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, text_content FROM resumes")
        rows = cur.fetchall()
    finally:
        conn.close()

    corpus_tokens: List[List[str]] = []
    resume_ids: List[int] = []

    for row in rows:
        rid = row["id"]
        text = row["text_content"] or ""
        toks = _tokenize_for_bm25(text)
        if not toks:
            continue
        resume_ids.append(rid)
        corpus_tokens.append(toks)

    if not corpus_tokens:
        # Nothing to index
        with open(BM25_PATH, "wb") as f:
            pickle.dump({"bm25": None, "resume_ids": []}, f)
        return

    bm25 = BM25Okapi(corpus_tokens)

    with open(BM25_PATH, "wb") as f:
        pickle.dump({"bm25": bm25, "resume_ids": resume_ids}, f)

    print(f"BM25 index built for {len(resume_ids)} resumes.")


def _load_bm25_index():
    if not os.path.exists(BM25_PATH):
        return None, []
    with open(BM25_PATH, "rb") as f:
        data = pickle.load(f)
    return data.get("bm25"), data.get("resume_ids", [])


def bm25_search(query: str, top_k: int = 30) -> List[Tuple[int, float]]:
    """
    Run BM25 over the resumes.
    Returns list of (resume_id, score) sorted by score desc.
    """
    bm25, resume_ids = _load_bm25_index()
    if bm25 is None or not resume_ids:
        return []

    q_tokens = _tokenize_for_bm25(query)
    if not q_tokens:
        return []

    scores = bm25.get_scores(q_tokens)  # aligned with resume_ids
    scored = list(zip(resume_ids, scores))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]
