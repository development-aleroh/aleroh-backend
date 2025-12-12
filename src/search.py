from typing import List, Dict
import re
from collections import Counter


def normalize_text(text: str) -> List[str]:
    """
    Lowercase a string and return a list of word tokens.
    """
    words = re.findall(r"\b\w+\b", text.lower())
    return words


def score_resume(resume_text: str, query: str) -> int:
    """
    Very simple keyword scoring:
    - Count how many times the query keywords appear in the resume.
    """
    resume_words = normalize_text(resume_text)
    query_words = normalize_text(query)

    resume_counts = Counter(resume_words)
    score = 0
    for q in query_words:
        score += resume_counts.get(q, 0)

    return score


def rank_resumes(resumes: List[Dict], query: str) -> List[Dict]:
    """
    Adds a 'score' field to each resume dict based on keyword frequency
    and returns them sorted by score (descending).
    Expects each resume dict to have a 'content' field with full text.
    """
    ranked = []
    for r in resumes:
        s = score_resume(r["content"], query)
        ranked.append({**r, "score": s})

    ranked.sort(key=lambda x: x["score"], reverse=True)
    return ranked
