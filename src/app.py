import os
import re
import math
import sqlite3
from typing import List, Optional, Dict, Tuple

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

import chromadb

from io import BytesIO
try:
    from pypdf import PdfReader
except ImportError:
    try:
        from PyPDF2 import PdfReader  # fallback
    except ImportError:
        PdfReader = None

try:
    import docx2txt
except ImportError:
    docx2txt = None

# Import index builder and query embedding helper
from embedding_index import build_index, get_query_embedding
from bm25_index import build_bm25_index, bm25_search

# -------- PATHS --------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DB_PATH = os.path.join(BASE_DIR, "data", "resumes.db")
RESUMES_DIR = os.path.join(BASE_DIR, "data", "resumes")
CHROMA_PATH = os.path.join(BASE_DIR, "chroma")
COLLECTION_NAME = "resumes"

# -------- MATCHING CONSTANTS --------
# Minimum final match score (0–100) required for a resume to be returned.
MIN_FINAL_SCORE = 25

app = FastAPI(title="Aleroh Resume Matcher API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Models ----------

class SearchResult(BaseModel):
    id: Optional[int]
    filename: str
    snippet: str
    match_score: int  # percentage 0–100

    # Extra fields for future explanations
    matched_keywords: List[str] = []
    jd_years: Optional[int] = None
    resume_years: Optional[int] = None
    semantic_score: Optional[int] = None
    lexical_score: Optional[int] = None
    skill_score: Optional[int] = None
    experience_score: Optional[int] = None
    education_score: Optional[int] = None
    degree_level: Optional[int] = None
    score_explanation: Optional[str] = None


# ---------- DB helpers ----------

def get_db_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db_schema():
    """
    resumes:
      id INTEGER PRIMARY KEY AUTOINCREMENT
      filename TEXT UNIQUE
      text_content TEXT
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor()

        cur.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='resumes';
        """)
        row = cur.fetchone()

        if row:
            cur.execute("PRAGMA table_info(resumes);")
            cols = [c[1] for c in cur.fetchall()]
            required = {"id", "filename", "text_content"}
            if not required.issubset(set(cols)):
                cur.execute("DROP TABLE IF EXISTS resumes;")
                conn.commit()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS resumes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT UNIQUE,
                text_content TEXT
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def get_chroma_collection():
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_or_create_collection(name=COLLECTION_NAME)
    return collection


def distance_to_score(distance: float) -> int:
    """
    Convert Chroma cosine distance to a 0–100 similarity score.
    distance ~ 0  -> sim ~ 1.0 -> 100
    distance ~ 1  -> sim ~ 0.0 -> 0
    """
    if distance is None:
        return 0

    # Chroma cosine distance is typically (1 - cosine_similarity) in [0, 2]
    sim = 1.0 - distance
    sim = max(0.0, min(sim, 1.0))
    return int(round(sim * 100))


def _looks_like_binary_text(text: str) -> bool:
    """
    Detect if decoded text is actually binary (e.g., ZIP content: 'PK...').
    """
    if not text:
        return False

    if text.startswith("PK\u0003\u0004") or text.startswith("PK"):
        return True

    weird = sum(1 for ch in text if ord(ch) < 32 and ch not in "\n\r\t")
    return weird > len(text) * 0.05


def extract_text_from_file(path: str) -> str:
    """Extract plain text from a resume file (pdf/docx/txt)."""
    name = os.path.basename(path).lower()
    _, ext = os.path.splitext(name)

    try:
        data = open(path, "rb").read()
    except Exception:
        return ""

    # PDF
    if ext == ".pdf" and PdfReader is not None:
        try:
            reader = PdfReader(BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(pages)
            if _looks_like_binary_text(text):
                return ""
            return text
        except Exception:
            return ""

    # DOCX
    if ext == ".docx":
        if docx2txt is not None:
            try:
                text = docx2txt.process(path)
                if text and not _looks_like_binary_text(text):
                    return text
            except Exception:
                pass

        try:
            decoded = data.decode("utf-8", errors="ignore")
            if _looks_like_binary_text(decoded):
                return ""
            return decoded
        except Exception:
            return ""

    # TXT or unknown
    try:
        decoded = data.decode("utf-8", errors="ignore")
        if _looks_like_binary_text(decoded):
            return ""
        return decoded
    except Exception:
        return ""


def ingest_resumes_from_folder() -> int:
    """
    Read all files from data/resumes and store/update them in SQLite.
    """
    ensure_db_schema()
    os.makedirs(RESUMES_DIR, exist_ok=True)

    conn = get_db_connection()
    cur = conn.cursor()

    files = [
        f for f in os.listdir(RESUMES_DIR)
        if f.lower().endswith((".pdf", ".docx", ".txt"))
    ]

    count = 0
    for fname in files:
        path = os.path.join(RESUMES_DIR, fname)
        text_content = extract_text_from_file(path).strip()
        if not text_content:
            continue

        cur.execute(
            """
            INSERT INTO resumes (filename, text_content)
            VALUES (?, ?)
            ON CONFLICT(filename) DO UPDATE SET text_content = excluded.text_content
            """,
            (fname, text_content),
        )
        count += 1

    conn.commit()
    conn.close()
    return count


def get_all_resumes_text() -> Dict[int, str]:
    """
    Load all resumes (id -> text_content) from the DB.
    Used to compute document frequency for tokens.
    """
    if not os.path.exists(DB_PATH):
        return {}

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, text_content FROM resumes")
        rows = cur.fetchall()
        return {
            row["id"]: (row["text_content"] or "")
            for row in rows
        }
    finally:
        conn.close()


# ---------- JD / ATS-style helpers ----------

STOPWORDS = {
    "the", "and", "or", "of", "in", "on", "with", "for", "to", "a", "an",
    "is", "are", "as", "at", "by", "be", "this", "that", "from", "will",
    "you", "we", "our", "their", "your", "it", "its"
}

GENERIC_JOB_WORDS = {
    "consultant", "developer", "engineer", "architect", "lead", "senior",
    "junior", "manager", "specialist", "expert", "analyst", "associate",
    "professional", "technician"
}

GENERIC_TECH_WORDS = {
    "cloud", "oracle", "azure", "aws", "gcp", "sql", "java", "python",
    "backend", "frontend", "fullstack", "data", "analytics", "etl",
    "database", "integration", "system", "systems", "application", "applications",
    "enterprise", "experience", "years"
}

# Terms we consider "generic / non-stack" for JD gating.
NON_STACK_GENERIC_TERMS = (
    STOPWORDS
    | GENERIC_JOB_WORDS
    | {
        "experience", "experiences", "years", "year", "yrs",
        "master", "masters", "bachelor", "bachelors",
        "degree", "degrees", "education", "background",
        "team", "teams", "good", "excellent", "strong",
        "knowledge", "understanding", "less", "more",
        "within", "across", "skills", "skill",
        "role", "position", "responsibilities",
        "developer", "engineer", "consultant", "analyst",
        "architect", "manager", "specialist", "professional"
    }
)

# Curated technology / stack terms used for hard stack gating
TECH_STACK_TERMS = {
    # Languages
    "java", "javascript", "typescript", "python", "ruby", "php", "go", "golang",
    "kotlin", "swift", "scala", "csharp", "c#", "dotnet", ".net",

    # Frontend
    "react", "angular", "vue", "svelte", "nextjs", "next", "nuxt",

    # Backend / frameworks
    "spring", "springboot", "spring-boot", "django", "flask", "express", "node", "nodejs",
    "laravel", "rails", "fastapi", "nestjs",

    # Cloud / infra / devops
    "aws", "azure", "gcp", "kubernetes", "k8s", "docker", "terraform", "ansible", "jenkins",
    "ci", "cd", "cicd",

    # Data / big data
    "hadoop", "spark", "kafka", "airflow", "snowflake", "redshift", "bigquery",

    # Databases
    "postgres", "postgresql", "mysql", "mariadb", "oracle", "sqlserver", "mongodb", "redis",
    "elasticsearch", "elastic", "dynamodb",

    # Enterprise / apps
    "sap", "abap", "salesforce", "servicenow", "workday", "oracle-ebs", "ebs", "fusion", "hcm",

    # Web / misc
    "rest", "graphql", "grpc", "microservices",
}


def tokenize(text: str) -> List[str]:
    tokens = re.findall(r"[a-zA-Z0-9+]+", text.lower())
    return [t for t in tokens if t not in STOPWORDS and len(t) > 2]


def build_doc_freq(all_resumes: Dict[int, str]) -> Dict[str, int]:
    """
    Compute document frequency: how many resumes contain each token.
    """
    df: Dict[str, int] = {}
    for text in all_resumes.values():
        tokens = set(tokenize(text))
        for t in tokens:
            df[t] = df.get(t, 0) + 1
    return df


def extract_jd_keywords_and_core(
    jd_text: str,
    df: Dict[str, int],
    num_docs: int,
    top_n_keywords: int = 15,
    max_core_tokens: int = 6,
) -> Tuple[List[str], List[str]]:
    """
    Returns:
      - keywords: top tokens used for general skill coverage
      - core_tokens: JD-specific tokens that are rare across resumes and define the domain/module.
    """
    tokens = tokenize(jd_text)
    if not tokens:
        return [], []

    # JD frequency for keyword coverage
    freq: Dict[str, int] = {}
    for t in tokens:
        freq[t] = freq.get(t, 0) + 1

    sorted_tokens = sorted(freq.items(), key=lambda x: (-x[1], x[0]))
    keywords = [t for t, _ in sorted_tokens[:top_n_keywords]]

    if num_docs <= 0:
        return keywords, []

    # IDF-based core tokens: rare across resumes but present in JD
    unique_jd_tokens = set(tokens)
    scored_core: List[Tuple[str, float]] = []

    for t in unique_jd_tokens:
        if (
            t in STOPWORDS
            or t in GENERIC_JOB_WORDS
            or t in GENERIC_TECH_WORDS
        ):
            continue

        df_t = df.get(t, 0)
        idf = math.log(1.0 + num_docs / (1.0 + df_t))  # high if df_t is small
        scored_core.append((t, idf))

    scored_core.sort(key=lambda x: -x[1])
    core_tokens = [t for t, _ in scored_core[:max_core_tokens]]

    return keywords, core_tokens


def compute_skill_coverage(doc: str, jd_keywords: List[str]) -> Tuple[int, List[str]]:
    """
    Compute JD keyword coverage.
    Returns (skill_score_0_100, matched_keywords).
    """
    if not jd_keywords:
        return 100, []

    doc_tokens = set(tokenize(doc))
    matched = [kw for kw in jd_keywords if kw in doc_tokens]

    coverage = len(matched) / len(jd_keywords)
    score = int(round(coverage * 100))
    return score, matched


def extract_max_years(text: str) -> int:
    """
    Extract the maximum numeric value used before 'year(s)/yrs' in the text.
    Supports integers and decimals like '1.5 years', '2+ years'.
    Returns an integer approximation (ceil) of the max.
    """
    pattern = re.compile(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:year|years|yr|yrs)", re.IGNORECASE)
    vals = []
    for m in pattern.finditer(text):
        try:
            vals.append(float(m.group(1)))
        except ValueError:
            continue
    if not vals:
        return 0
    max_val = max(vals)
    return int(math.ceil(max_val))


# --------- EDUCATION EXTRACT + SCORE ---------

def extract_degree_level(text: str) -> int:
    """
    Heuristic to detect highest degree level in resume text.

    0 = no clear degree
    1 = Associate / Diploma
    2 = Bachelor
    3 = Master / MBA
    4 = PhD / Doctorate

    Supports patterns like:
      - BS / B.S / BSc / B.Sc / Bachelor of ...
      - MS / M.S / MSc / Master of ...
      - PhD / Ph.D / Doctor of Philosophy
      - Associate degree / A.A.S / diploma ...
    """
    t = text.lower()

    # --- PhD / Doctorate (highest) ---
    phd_patterns = [
        r"\bph\.?\s*d\b",
        r"\bphd\b",
        r"\bph\.?d\b",
        r"\bphd in\b",
        r"\bdoctor of philosophy\b",
        r"\bdoctoral\b",
        r"\bdoctorate\b",
    ]
    if any(re.search(p, t) for p in phd_patterns):
        return 4

    # --- Master / MSc / M.Tech / MBA ---
    masters_patterns = [
        r"\bmaster'?s?\s+degree\b",
        r"\bmaster'?s?\s+in\b",
        r"\bmaster of\b",
        r"\bmasters in\b",
        r"\bmsc\b",
        r"\bm\.sc\b",
        r"\bms\b",
        r"\bm\.s\b",
        r"\bmtech\b",
        r"\bm\.tech\b",
        r"\bmba\b",
        r"\bm\.ba\b",
    ]
    if any(re.search(p, t) for p in masters_patterns):
        return 3

    # --- Bachelor / BSc / B.Tech / B.E / BS / B.S ---
    bachelor_patterns = [
        r"\bbachelor'?s?\s+degree\b",
        r"\bbachelor'?s?\s+in\b",
        r"\bbachelor of\b",
        r"\bbachelor’s degree\b",
        r"\bbachelor’s in\b",
        r"\bbachelor of science\b",
        r"\bbachelor of engineering\b",
        r"\bbsc\b",
        r"\bb\.sc\b",
        r"\bb\.s\b",
        r"\bb\.s\.\b",
        r"\bb\.s\.\s*(in\b|,)",
        r"\bbs\b",
        r"\bbs in\b",
        r"\bbs,",
        r"\bbs\.?",
        r"\bbtech\b",
        r"\bb\.tech\b",
        r"\bb\.e\b",
        r"\bbe\b",
        r"\bbeng\b",
        r"\bb\.eng\b",
        r"\bbca\b",
    ]
    if any(re.search(p, t) for p in bachelor_patterns):
        return 2

    # --- Associate / Diploma ---
    associate_patterns = [
        r"\bassociate'?s?\s+degree\b",
        r"\bassociate degree in\b",
        r"\bassociate in\b",
        r"\bassociate of\b",
        r"\bassociate of science\b",
        r"\bassociate of applied science\b",
        r"\bassociate of arts\b",
        r"\baas\b",
        r"\ba\.a\.s\b",
        r"\bdiploma in\b",
        r"\badvanced diploma\b",
    ]
    if any(re.search(p, t) for p in associate_patterns):
        return 1

    return 0


def compute_education_score(degree_level: int) -> int:
    """
    Map degree level to a 0–100 education score.
    """
    mapping = {
        0: 0,    # none / unknown
        1: 40,   # associate
        2: 65,   # bachelor
        3: 85,   # master / MBA
        4: 100,  # PhD
    }
    return mapping.get(degree_level, 0)


# --------- EXPERIENCE CONSTRAINT PARSING (HARD FILTER) ---------

def parse_experience_constraint(jd_text: str) -> Dict[str, Optional[object]]:
    """
    Parse the JD text and return an experience constraint dict:

    {
      "mode": "range" | "min" | "max" | "none",
      "min": int or None,
      "max": int or None,
      "inclusive_min": bool,
      "inclusive_max": bool,
    }
    """
    t = jd_text.lower()

    # 1) Range patterns: "6-7 years", "3 – 5 yrs"
    m = re.search(
        r"(\d+)\s*[-–]\s*(\d+)\s*(?:\+?\s*(?:year|years|yr|yrs))",
        t,
    )
    if m:
        a = int(m.group(1))
        b = int(m.group(2))
        lo, hi = (a, b) if a <= b else (b, a)
        return {
            "mode": "range",
            "min": lo,
            "max": hi,
            "inclusive_min": True,
            "inclusive_max": True,
        }

    # 2) Range "X to Y years"
    m = re.search(
        r"(\d+)\s*(?:to)\s*(\d+)\s*(?:\+?\s*(?:year|years|yr|yrs))",
        t,
    )
    if m:
        a = int(m.group(1))
        b = int(m.group(2))
        lo, hi = (a, b) if a <= b else (b, a)
        return {
            "mode": "range",
            "min": lo,
            "max": hi,
            "inclusive_min": True,
            "inclusive_max": True,
        }

    # 3) "less than N years"
    m = re.search(
        r"less\s+than\s+(\d+)\s*(?:year|years|yr|yrs)",
        t,
    )
    if m:
        n = int(m.group(1))
        return {
            "mode": "max",
            "min": None,
            "max": n,
            "inclusive_min": False,
            "inclusive_max": False,  # strictly < n
        }

    # 4) "up to N years"
    m = re.search(
        r"up\s+to\s+(\d+)\s*(?:year|years|yr|yrs)",
        t,
    )
    if m:
        n = int(m.group(1))
        return {
            "mode": "max",
            "min": None,
            "max": n,
            "inclusive_min": False,
            "inclusive_max": True,  # <= n
        }

    # 5) "more than N years"
    m = re.search(
        r"more\s+than\s+(\d+)\s*(?:year|years|yr|yrs)",
        t,
    )
    if m:
        n = int(m.group(1))
        return {
            "mode": "min",
            "min": n,
            "max": None,
            "inclusive_min": False,  # > n
            "inclusive_max": False,
        }

    # 6) "at least N years", "minimum N years", "min N years"
    m = re.search(
        r"(?:at\s+least|minimum|min)\s+(\d+)\s*(?:year|years|yr|yrs)",
        t,
    )
    if m:
        n = int(m.group(1))
        return {
            "mode": "min",
            "min": n,
            "max": None,
            "inclusive_min": True,  # >= n
            "inclusive_max": False,
        }

    # 7) "N+ years"
    m = re.search(
        r"(\d+)\s*\+\s*(?:year|years|yr|yrs)",
        t,
    )
    if m:
        n = int(m.group(1))
        return {
            "mode": "min",
            "min": n,
            "max": None,
            "inclusive_min": True,  # >= n
            "inclusive_max": False,
        }

    # 8) Single number: "4 years experience" (exact)
    singles = re.findall(
        r"(\d+)\s*(?:year|years|yr|yrs)",
        t,
    )
    if len(singles) == 1:
        n = int(singles[0])
        return {
            "mode": "range",
            "min": n,
            "max": n,
            "inclusive_min": True,
            "inclusive_max": True,
        }

    # No explicit constraint
    return {
        "mode": "none",
        "min": None,
        "max": None,
        "inclusive_min": True,
        "inclusive_max": True,
    }


def experience_satisfies_constraint(
    resume_years: int,
    constraint: Dict[str, Optional[object]],
) -> bool:
    """
    Return True if resume_years satisfies the JD constraint.
    If constraint['mode'] == 'none', always True.
    If resume_years == 0 (not found), treat as False when a constraint exists.
    """
    mode = constraint["mode"]
    if mode == "none":
        return True

    if not resume_years or resume_years <= 0:
        return False

    min_y = constraint["min"]
    max_y = constraint["max"]
    inc_min = bool(constraint["inclusive_min"])
    inc_max = bool(constraint["inclusive_max"])

    if mode == "range":
        # [min, max] with inclusivity
        if min_y is not None:
            if inc_min:
                if resume_years < min_y:
                    return False
            else:
                if resume_years <= min_y:
                    return False
        if max_y is not None:
            if inc_max:
                if resume_years > max_y:
                    return False
            else:
                if resume_years >= max_y:
                    return False
        return True

    if mode == "min" and min_y is not None:
        if inc_min:
            return resume_years >= min_y
        else:
            return resume_years > min_y

    if mode == "max" and max_y is not None:
        if inc_max:
            return resume_years <= max_y
        else:
            return resume_years < max_y

    # Fallback: no proper info -> don't filter
    return True


def compute_experience_score(jd_text: str, resume_text: str) -> Tuple[int, int, int]:
    """
    Compute an experience score 0–100 based on years in JD vs resume.
    This is a soft score used for ranking/tie-breaking.
    HARD filtering is done separately by experience_satisfies_constraint.
    Returns (score, jd_years, resume_years).
    """
    jd_years = extract_max_years(jd_text)
    resume_years = extract_max_years(resume_text)

    if jd_years == 0:
        return 100, jd_years, resume_years

    if resume_years == 0:
        # Unknown experience; treat as neutral-ish
        return 50, jd_years, resume_years

    ratio = resume_years / jd_years
    ratio = max(0.0, min(ratio, 1.5))
    score = int(round(min(ratio, 1.0) * 100))
    return score, jd_years, resume_years


def compute_title_boost(resume_text: str, core_tokens: List[str]) -> int:
    """
    Look at the beginning of resume for role-related words + any core JD token.
    """
    head = resume_text[:400].lower()
    role_words = ["developer", "engineer", "consultant", "analyst", "architect", "lead", "manager"]
    if any(rw in head for rw in role_words) and any(kw in head for kw in core_tokens):
        return 5
    return 0


def combine_scores(
    semantic_score: int,
    lexical_score: int,
    skill_score: int,
    exp_score: int,
    edu_score: int,
    title_boost: int,
) -> int:
    """
    Combine semantic, lexical (BM25), skill, experience, education and title boost.
    Tuned so embeddings + BM25 are both important, with experience and education
    acting as tie-breakers.
    """
    base = (
        0.38 * semantic_score +   # dense / semantic
        0.25 * lexical_score +    # BM25
        0.18 * skill_score +      # JD keyword coverage
        0.12 * exp_score +        # years of experience (soft)
        0.07 * edu_score +        # education level
        title_boost
    )
    final_score = int(round(max(0.0, min(base, 100.0))))
    return final_score


def build_score_explanation(
    semantic_score: int,
    lexical_score: int,
    skill_score: int,
    exp_score: int,
    edu_score: int,
    jd_years: Optional[int],
    resume_years: Optional[int],
    matched_keywords: List[str],
    total_jd_keywords: int,
) -> str:
    """
    Build a human-readable explanation string for why a resume got this match_score.
    This is meant to be shown in a tooltip in the UI.
    """
    parts: List[str] = []

    # Skills
    if total_jd_keywords > 0:
        parts.append(
            f"Skills: matched {len(matched_keywords)}/{total_jd_keywords} JD keywords"
        )
        if matched_keywords:
            top_skills = ", ".join(matched_keywords[:5])
            parts[-1] += f" ({top_skills})"
    else:
        parts.append("Skills: JD has no specific keywords, treated as generic")

    # Experience
    if jd_years and jd_years > 0:
        if resume_years and resume_years > 0:
            parts.append(
                f"Experience: JD ~{jd_years} years, resume ~{resume_years} years (score {exp_score}%)"
            )
        else:
            parts.append(
                f"Experience: JD ~{jd_years} years, resume years not clearly stated (score {exp_score}%)"
            )
    else:
        parts.append(f"Experience: no clear years requirement in JD (score {exp_score}%)")

    # Education
    parts.append(f"Education score: {edu_score}% (higher degrees get more weight)")

    # Semantic vs lexical
    parts.append(
        f"Semantic similarity: {semantic_score}% (embedding match)"
    )
    parts.append(
        f"Text keyword relevance: {lexical_score}% (BM25 lexical match)"
    )

    return " | ".join(parts)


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
    return snippet


# ---------- Endpoints ----------

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/resumes")
def list_resumes():
    if not os.path.exists(DB_PATH):
        return []

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, filename FROM resumes ORDER BY id")
        rows = cur.fetchall()
        return [
            {"id": row["id"], "filename": row["filename"]}
            for row in rows
        ]
    finally:
        conn.close()


@app.get("/search", response_model=List[SearchResult])
def search(
    q: str = Query(..., description="Search query or job description"),
    limit: int = Query(10, ge=1, le=50),
):
    """
    Semantic + ATS-style search over resumes using:
      - Embeddings (Azure + Chroma)
      - BM25 lexical search
      - JD keyword coverage
      - HARD years-of-experience constraint from JD text
      - Years of experience score (for tie-breaking)
      - Degree/education score
      - Title proximity boost
      - Generic stack/domain gating based on tech stack terms
    """
    # 1) Load all resumes & build document frequency for tokens
    all_resumes = get_all_resumes_text()
    num_docs = len(all_resumes)
    df = build_doc_freq(all_resumes) if num_docs > 0 else {}

    # 2) Extract JD keywords + core tokens using IDF (rare across resumes)
    jd_keywords, core_tokens = extract_jd_keywords_and_core(q, df, num_docs)

    # 3) Parse experience constraint (hard filter)
    exp_constraint = parse_experience_constraint(q)

    # JD tokens used to derive stack tokens (only actual tech stack names)
    jd_tokens_set = set(tokenize(q))
    jd_stack_tokens = {t for t in jd_tokens_set if t in TECH_STACK_TERMS}

    # 4) Query Chroma using semantic embedding
    collection = get_chroma_collection()
    query_embedding = get_query_embedding(q)

    # Ask Chroma for a bit more than "limit", so we have room to filter
    chroma_n_results = min(limit * 3, 50)

    res = collection.query(
        query_embeddings=[query_embedding],
        n_results=chroma_n_results,
        include=["documents", "metadatas", "distances"],
    )

    docs = res.get("documents", [[]])[0]
    metadatas = res.get("metadatas", [[]])[0]
    distances = res.get("distances", [[]])[0]

    # 5) BM25 lexical search
    bm25_results = bm25_search(q, top_k=chroma_n_results)
    bm25_scores_map = {rid: score for rid, score in bm25_results}
    max_bm25_score = bm25_results[0][1] if bm25_results else 0.0
    if max_bm25_score <= 0:
        max_bm25_score = 1.0  # avoid division by zero

    results: List[SearchResult] = []

    for doc, meta, dist in zip(docs, metadatas, distances):
        filename = meta.get("filename", "unknown")
        resume_id = meta.get("resume_id")

        # Prefer full text from DB for scoring; fallback to doc from Chroma
        if resume_id is not None and resume_id in all_resumes:
            full_text = all_resumes[resume_id] or ""
        else:
            full_text = doc or ""

        if not full_text:
            continue

        # Token set for stack/domain gating and core token logic
        doc_tokens_set = set(tokenize(full_text))

        # --- STACK / DOMAIN GATE ---
        # Only apply if JD actually mentions some real stack tokens.
        if jd_stack_tokens and doc_tokens_set.isdisjoint(jd_stack_tokens):
            # e.g. JD has {"java"} and resume has no java-like term at all -> skip
            continue

        core_match_count = sum(1 for t in core_tokens if t in doc_tokens_set)

        # Scores
        semantic_score = distance_to_score(dist)
        skill_score, matched_keywords = compute_skill_coverage(full_text, jd_keywords)
        exp_score, jd_years, resume_years = compute_experience_score(q, full_text)
        title_boost = compute_title_boost(full_text, core_tokens)

        # Lexical BM25 score normalized to 0–100
        lexical_raw = bm25_scores_map.get(resume_id, 0.0) if resume_id is not None else 0.0
        if lexical_raw <= 0 or not bm25_results:
            lexical_score = 0
        else:
            lexical_score = int(round(min(lexical_raw / max_bm25_score, 1.0) * 100))

        # Education
        degree_level = extract_degree_level(full_text)
        edu_score = compute_education_score(degree_level)

        # ---- HARD EXPERIENCE FILTER ----
        # If JD has an explicit experience constraint, enforce it strictly.
        if exp_constraint["mode"] != "none":
            if not experience_satisfies_constraint(resume_years, exp_constraint):
                continue

        # --- GENERIC RELEVANCE FILTERS (extra safety net) ---

        # If JD has some core tokens but resume has none of them,
        # and also zero skill overlap, and low semantic similarity -> skip
        if core_tokens and core_match_count == 0 and skill_score == 0 and semantic_score < 40:
            continue

        # If there is absolutely no skill overlap and semantic is very low -> skip
        if skill_score == 0 and semantic_score < 25 and lexical_score < 25:
            continue

        final_score = combine_scores(
            semantic_score,
            lexical_score,
            skill_score,
            exp_score,
            edu_score,
            title_boost,
        )

        # Minimum final score gate to hide weak/noise matches
        if final_score < MIN_FINAL_SCORE:
            continue

        explanation = build_score_explanation(
            semantic_score=semantic_score,
            lexical_score=lexical_score,
            skill_score=skill_score,
            exp_score=exp_score,
            edu_score=edu_score,
            jd_years=jd_years,
            resume_years=resume_years,
            matched_keywords=matched_keywords,
            total_jd_keywords=len(jd_keywords),
        )

        snippet = make_snippet(full_text)

        results.append(
            SearchResult(
                id=resume_id,
                filename=filename,
                snippet=snippet,
                match_score=final_score,
                matched_keywords=matched_keywords,
                jd_years=jd_years,
                resume_years=resume_years,
                semantic_score=semantic_score,
                lexical_score=lexical_score,
                skill_score=skill_score,
                experience_score=exp_score,
                education_score=edu_score,
                degree_level=degree_level,
                score_explanation=explanation,
            )
        )

    # Sort by final match score descending and return top "limit"
    results.sort(key=lambda r: r.match_score, reverse=True)
    return results[:limit]


@app.get("/resume_file/{resume_id}")
def get_resume_file(resume_id: int):
    """
    Return the original resume file for a given resume ID.
    Frontend can call this when the user clicks a candidate row.
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT filename FROM resumes WHERE id = ?", (resume_id,))
        row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Resume not found")

    filename = row["filename"]
    path = os.path.join(RESUMES_DIR, filename)

    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Resume file not found on disk")

    return FileResponse(path, filename=filename)


@app.post("/reindex")
def reindex():
    """
    Re-ingest resumes from data/resumes and rebuild:
      - the Chroma embedding index
      - the BM25 lexical index
    """
    resumes_ingested = ingest_resumes_from_folder()
    build_index()         # embeddings (Chroma)
    build_bm25_index()    # BM25

    return {
        "status": "ok",
        "message": "Reindexed resumes successfully (embeddings + BM25)",
        "resumes_ingested": resumes_ingested,
    }
