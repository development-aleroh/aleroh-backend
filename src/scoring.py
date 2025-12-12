# src/scoring.py
import re
import html
from typing import Any, Dict, Optional, Set


# ---------- Experience filter (hard for user filters) ----------

def passes_experience_filter(
    resume_years: Optional[float],
    min_years: Optional[float],
    max_years: Optional[float],
) -> bool:
    """
    Hard filter:
      - if min_years is set: resume_years must be >= min_years
      - if max_years is set: resume_years must be <= max_years
    """
    if resume_years is None:
        resume_years = 0.0

    if min_years is not None and resume_years < min_years:
        return False

    if max_years is not None and resume_years > max_years:
        return False

    return True


# ---------- Experience scoring (soft) ----------

def experience_score(
    resume_years: Optional[float],
    min_years: Optional[float],
    max_years: Optional[float],
) -> float:
    """
    Returns 0–1 indicating how good the experience fit is.

    When filters are present, they are already enforced via passes_experience_filter;
    here we just give a small boost based on how nicely they fit.
    When no filters, more years helps but is capped.
    """
    if resume_years is None:
        resume_years = 0.0

    # Explicit filter case
    if min_years is not None or max_years is not None:
        if min_years is not None and max_years is not None:
            # Prefer in the middle of the band
            mid = (min_years + max_years) / 2.0
            diff = abs(resume_years - mid)
            base = 1.0 - diff / max(1.0, mid)
            return max(0.6, min(1.0, base))
        if min_years is not None:
            # More experience is fine, diminish after a few years
            base = resume_years / (min_years + 3.0)
            return max(0.6, min(1.0, base))
        if max_years is not None:
            # Closer to max is slightly better, but all <= max are ok
            ratio = resume_years / max_years if max_years > 0 else 0.0
            return max(0.6, min(1.0, ratio + 0.2))

    # No explicit filter – just general JD
    # Cap benefit around ~10 years
    return min(resume_years / 10.0, 1.0)


# ---------- Education scoring ----------

def education_score(degree_level: Optional[int]) -> float:
    """
    degree_level:
      0 = no degree
      1 = Associate
      2 = Bachelor
      3 = Master
      4 = PhD
    """
    if degree_level is None:
        return 0.0

    mapping = {
        0: 0.0,
        1: 0.2,
        2: 0.5,
        3: 0.7,
        4: 1.0,
    }
    return mapping.get(degree_level, 0.0)


# ---------- Skills ----------

def _normalize_token(token: str) -> str:
    return token.strip().lower()


def extract_skills_from_text(text: str) -> Set[str]:
    """
    Very simple skill extractor. You can swap this for your own if you
    already have something in parser.py or models.py.
    """
    tokens = re.findall(r"[A-Za-z0-9+#\.]+", text)
    skills = {_normalize_token(t) for t in tokens if len(t) >= 2}
    return skills


def compute_skill_overlap(jd_skills: Set[str], resume_skills: Set[str]) -> float:
    if not jd_skills:
        return 0.0
    matched = jd_skills & resume_skills
    return len(matched) / len(jd_skills)  # 0–1


# ---------- Snippet ----------

def make_snippet(text: str, max_chars: int = 260) -> str:
    """
    Clean up newlines and weird spacing so we don't get one word per line.
    Returns a short snippet suitable for display.
    """
    if not text:
        return ""

    # Collapse whitespace (newlines, tabs, multiple spaces) → single space
    clean = re.sub(r"\s+", " ", text).strip()

    snippet = clean[:max_chars]
    if len(clean) > max_chars:
        snippet += "..."

    # Escape HTML; frontend can display safely
    return html.escape(snippet)


# ---------- Main scoring ----------

def score_resume(
    jd_text: str,
    resume: Dict[str, Any],
    min_years: Optional[float],
    max_years: Optional[float],
) -> Dict[str, Any]:
    """
    Input resume dict is expected to have (we handle missing keys best effort):
      - id
      - name
      - text              (full resume text)
      - semantic_score    (0–1 float from embedding/BM25 hybrid)
      - skills            (List[str] or Set[str])
      - years_experience  (float)
      - degree_level      (int, 0–4)
    """

    # Semantic score (0–1)
    semantic = float(resume.get("semantic_score", 0.0))

    # Skills (resume side)
    resume_skills_raw = resume.get("skills") or []
    if isinstance(resume_skills_raw, str):
        # maybe comma-separated in DB
        resume_skills = {_normalize_token(s) for s in resume_skills_raw.split(",")}
    else:
        resume_skills = {_normalize_token(s) for s in resume_skills_raw}

    jd_skills = extract_skills_from_text(jd_text)
    skill_score = compute_skill_overlap(jd_skills, resume_skills)  # 0–1

    # Experience
    years = resume.get("years_experience")
    try:
        years_val = float(years) if years is not None else 0.0
    except (TypeError, ValueError):
        years_val = 0.0

    exp_score = experience_score(years_val, min_years, max_years)  # 0–1

    # Education
    degree_level = resume.get("degree_level")
    try:
        degree_level_int = int(degree_level) if degree_level is not None else None
    except (TypeError, ValueError):
        degree_level_int = None

    edu_score = education_score(degree_level_int)  # 0–1

    # Stack bonus: small bump if they have React + Node.js
    stack_score = 0.0
    lower_skills = resume_skills
    if "react" in lower_skills and ("node.js" in lower_skills or "node" in lower_skills):
        stack_score = 1.0
    elif "react" in lower_skills or "node.js" in lower_skills or "node" in lower_skills:
        stack_score = 0.5

    # Combine everything – adjust these weights if needed
    final_0_1 = (
        0.55 * semantic +
        0.20 * skill_score +
        0.15 * exp_score +
        0.07 * edu_score +
        0.03 * stack_score
    )

    if final_0_1 < 0.0:
        final_0_1 = 0.0
    if final_0_1 > 1.0:
        final_0_1 = 1.0

    final_percent = round(final_0_1 * 100.0, 1)

    text = resume.get("text") or resume.get("raw_text") or ""
    snippet = make_snippet(text)

    return {
        "id": resume.get("id"),
        "name": resume.get("name"),
        "score": final_percent,
        "semantic_score": round(semantic, 3),
        "skill_score": round(skill_score, 3),
        "experience_years": round(years_val, 1),
        "experience_score": round(exp_score, 3),
        "education_score": round(edu_score, 3),
        "stack_score": round(stack_score, 3),
        "snippet": snippet,
    }
