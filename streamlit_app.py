import re
from typing import List, Dict
import os
import html  # for safe HTML escaping

import requests
import streamlit as st
from io import BytesIO

# Optional PDF/DOCX parsers for JD text extraction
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

API_URL = "http://localhost:8000"  # FastAPI backend


st.set_page_config(
    page_title="Aleroh Resume Matcher",
    page_icon="✨",
    layout="wide",
)

# ---------- GLOBAL DARK CSS ----------
st.markdown(
    """
    <style>
    [data-testid="stAppViewContainer"] {
        background: radial-gradient(circle at top left, #020617 0, #020617 40%, #020617 100%);
        color: #e5e7eb;
    }

    [data-testid="stHeader"] {
        background: transparent;
        height: 0rem;
    }

    .block-container {
        padding-top: 0.5rem;
        padding-bottom: 2rem;
        max-width: 1200px;
    }

    .main-shell {
        margin: 0 auto;
    }

    /* Top nav */
    .top-nav {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 0.4rem 0.2rem 0.5rem 0.2rem;
        margin-bottom: 0.5rem;
    }
    .nav-left {
        display: flex;
        align-items: center;
        gap: 0.6rem;
    }
    .nav-logo {
        width: 30px;
        height: 30px;
        border-radius: 999px;
        background: radial-gradient(circle at 30% 30%, #38bdf8 0, #1d4ed8 50%, #020617 100%);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 0.9rem;
        font-weight: 700;
        color: #e5e7eb;
        box-shadow: 0 0 0 1px #1f2937, 0 10px 25px rgba(15, 23, 42, 0.9);
    }
    .nav-title {
        font-size: 1.1rem;
        font-weight: 650;
        letter-spacing: 0.04em;
        color: #e5e7eb;
    }
    .nav-subtitle {
        font-size: 0.75rem;
        color: #9ca3af;
    }
    .nav-right {
        font-size: 0.8rem;
        color: #9ca3af;
    }
    .nav-pill {
        border-radius: 999px;
        border: 1px solid #1f2937;
        padding: 0.25rem 0.6rem;
        background: #020617;
        color: #9ca3af;
        font-size: 0.75rem;
    }

    .hero {
        background: radial-gradient(circle at top left, #0f172a 0%, #020617 60%, #020617 100%);
        border-radius: 18px;
        padding: 1.1rem 1.4rem 1.3rem 1.4rem;
        border: 1px solid #1f2937;
        box-shadow: 0 18px 40px rgba(15, 23, 42, 0.85);
        margin-bottom: 1.2rem;
    }

    .hero-top {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 1.5rem;
        margin-bottom: 0.8rem;
    }

    .app-title {
        font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        font-size: 1.6rem;
        font-weight: 750;
        letter-spacing: 0.03em;
        color: #e5e7eb;
    }

    .app-title span.brand {
        color: #38bdf8;
    }

    .app-subtitle {
        font-size: 0.9rem;
        color: #9ca3af;
        margin-top: 0.3rem;
        max-width: 540px;
    }

    .hero-right {
        text-align: right;
        font-size: 0.8rem;
        color: #9ca3af;
    }

    .hero-badge {
        display: inline-block;
        font-size: 0.76rem;
        font-weight: 600;
        color: #e5e7eb;
        background: #0f172a;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        border: 1px solid #38bdf8;
        text-transform: uppercase;
        letter-spacing: 0.09em;
        margin-bottom: 0.4rem;
    }

    .hero-metric-label {
        color: #9ca3af;
    }

    .hero-metric-value {
        color: #e5e7eb;
        font-weight: 600;
    }

    .hero-subline {
        font-size: 0.9rem;
        color: #d1d5db;
        margin-bottom: 0.6rem;
    }

    .hero-subline span {
        color: #e5e7eb;
        font-weight: 500;
    }

    .search-label {
        font-size: 0.85rem;
        font-weight: 600;
        color: #e5e7eb;
        margin-bottom: 0.25rem;
    }

    /* Text input */
    div[data-testid="stTextInput"] > div > div > input {
        border-radius: 999px;
        border: 1px solid #374151;
        background: #020617;
        padding-left: 1rem;
        color: #e5e7eb;
    }
    div[data-testid="stTextInput"] > div > div > input::placeholder {
        color: #6b7280;
    }

    /* Text area (JD paste, extracted text) */
    textarea {
        background-color: #020617 !important;
        color: #e5e7eb !important;
        border-radius: 12px !important;
        border: 1px solid #374151 !important;
        font-size: 0.9rem !important;
    }
    textarea::placeholder {
        color: #6b7280 !important;
    }

    /* Buttons */
    div.stButton > button {
        border-radius: 999px;
        border: none;
        background: #2563eb;
        color: #f9fafb;
        font-weight: 600;
        padding: 0.45rem 0;
        box-shadow: 0 10px 20px rgba(37, 99, 235, 0.55);
    }
    div.stButton > button:hover {
        background: #1d4ed8;
        box-shadow: 0 12px 26px rgba(37, 99, 235, 0.7);
    }

    .results-header {
        font-size: 0.9rem;
        color: #e5e7eb;
        margin-bottom: 0.4rem;
    }

    .result-card {
        padding: 0.8rem 1rem;
        border-radius: 14px;
        border: 1px solid #1f2937;
        background: #020617;
        margin-bottom: 0.65rem;
        box-shadow: 0 12px 26px rgba(15, 23, 42, 0.8);
        border-left-width: 4px;
        border-left-style: solid;
    }

    .result-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin-bottom: 0.35rem;
    }

    .result-title {
        font-size: 0.98rem;
        font-weight: 600;
        color: #f9fafb;
    }

    .result-meta {
        font-size: 0.78rem;
        color: #9ca3af;
    }

    .score-pill {
        font-size: 0.8rem;
        font-weight: 600;
        color: #e5e7eb;
        background: #1d4ed8;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        border: 1px solid #60a5fa;
        cursor: default;
    }

    .score-bar-bg {
        background-color:#111827;
        height:6px;
        width:100%;
        border-radius:999px;
        overflow:hidden;
    }

    .score-bar-fill {
        background: linear-gradient(90deg, #2563eb, #38bdf8);
        height:100%;
        border-radius:999px;
    }

    .snippet-text {
        font-size: 0.85rem;
        color: #e5e7eb;
    }

    .snippet-label {
        font-size: 0.78rem;
        color: #9ca3af;
        margin-bottom: 0.15rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
    }

    .summary-row {
        margin-bottom: 0.6rem;
    }
    .summary-card {
        border-radius: 12px;
        border: 1px solid #1f2937;
        background: #020617;
        padding: 0.5rem 0.7rem;
        box-shadow: 0 12px 26px rgba(15, 23, 42, 0.85);
        font-size: 0.8rem;
    }
    .summary-label {
        color: #9ca3af;
        font-size: 0.75rem;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        margin-bottom: 0.15rem;
    }
    .summary-value {
        color: #e5e7eb;
        font-weight: 600;
        font-size: 0.95rem;
    }

    mark {
        background: rgba(250, 204, 21, 0.85);
        color: #111827;
        padding: 0 2px;
        border-radius: 3px;
    }

    section[data-testid="stSidebar"] {
        background: #020617;
        border-right: 1px solid #1f2937;
    }
    section[data-testid="stSidebar"] h1 {
        color: #e5e7eb;
    }

    /* File uploader styling */
    [data-testid="stFileUploaderDropzone"] {
        background-color: #0b1120;
        border: 1.5px dashed #64748b;
        border-radius: 16px;
    }

    [data-testid="stFileUploaderDropzone"] > div {
        padding-top: 0.75rem;
        padding-bottom: 0.75rem;
    }

    [data-testid="stFileUploaderDropzone"] span {
        color: #e5e7eb !important;
        font-weight: 500;
    }

    [data-testid="stFileUploaderDropzone"] button {
        background-color: #111827 !important;
        color: #e5e7eb !important;
        border-radius: 999px !important;
        border: 1px solid #38bdf8 !important;
        font-weight: 600 !important;
        padding: 0.25rem 0.9rem !important;
        box-shadow: 0 0 0 transparent !important;
    }

    [data-testid="stFileUploaderDropzone"] button:hover {
        background-color: #1f2937 !important;
        border-color: #60a5fa !important;
    }

    /* Radio buttons */
    div[data-testid="stRadio"] * {
        color: #e5e7eb !important;
    }

    </style>
    """,
    unsafe_allow_html=True,
)

# ---------- HELPERS ----------

def degree_level_to_label(level) -> str:
    """
    Map backend degree_level (0–4) to a human-readable label.
    """
    if level is None:
        return "Unknown"
    try:
        level = int(level)
    except (TypeError, ValueError):
        return "Unknown"

    mapping = {
        0: "No clear degree",
        1: "Associate / Diploma",
        2: "Bachelor",
        3: "Master / MBA",
        4: "PhD / Doctorate",
    }
    return mapping.get(level, "Unknown")


def call_semantic_search(query: str, limit: int = 5) -> List[Dict]:
    """Call the FastAPI /search endpoint."""
    try:
        resp = requests.get(
            f"{API_URL}/search",
            params={"q": query, "limit": limit},
            timeout=15,
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            st.error(f"API error: {resp.status_code} - {resp.text}")
            return []
    except Exception as e:
        st.error(f"Could not reach backend API: {e}")
        return []


def get_resume_count() -> int:
    """Get number of resumes from /resumes endpoint."""
    try:
        resp = requests.get(f"{API_URL}/resumes", timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            return len(data)
        return 0
    except Exception:
        return 0


def get_all_resumes() -> List[Dict]:
    """Return list of all resumes from backend /resumes."""
    try:
        resp = requests.get(f"{API_URL}/resumes", timeout=10)
        if resp.status_code == 200:
            return resp.json()
        return []
    except Exception:
        return []


def filename_to_display_name(filename: str) -> str:
    """
    Convert a filename into a nicer display name.
    Example:
      'john_doe_backend.pdf' -> 'John Doe'
      'jane_smith.txt'       -> 'Jane Smith'
    """
    name_part = filename.rsplit(".", 1)[0]
    name_part = name_part.replace("_", " ").replace("-", " ")
    words = [w for w in name_part.split() if w.strip()]
    if not words:
        return filename
    display_words = words[:2]
    return " ".join(w.capitalize() for w in display_words)


def highlight_snippet(snippet: str, query: str) -> str:
    """
    Highlight query keywords inside the snippet using <mark>.
    """
    if not snippet:
        return ""

    safe = html.escape(snippet)

    if not query.strip():
        return safe

    tokens = re.findall(r"\b\w+\b", query.lower())
    if not tokens:
        return safe

    highlighted = safe
    for token in set(tokens):
        pattern = re.compile(r"({})".format(re.escape(token)), re.IGNORECASE)
        highlighted = pattern.sub(r"<mark>\1</mark>", highlighted)

    return highlighted


def score_to_border_color(score: int) -> str:
    """Return a border color based on match score (subtle)."""
    if score >= 80:
        return "#22c55e"
    elif score >= 60:
        return "#2563eb"
    else:
        return "#4b5563"


def extract_text_from_upload(uploaded_file) -> str:
    """Extract plain text from an uploaded JD file (pdf/docx/txt)."""
    name = uploaded_file.name.lower()
    suffix = os.path.splitext(name)[1]

    data = uploaded_file.getvalue()

    if suffix == ".pdf" and PdfReader is not None:
        reader = PdfReader(BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)
    elif suffix == ".docx" and docx2txt is not None:
        tmp_path = os.path.join(os.getcwd(), "_tmp_jd_upload.docx")
        with open(tmp_path, "wb") as f:
            f.write(data)
        text = docx2txt.process(tmp_path)
        os.remove(tmp_path)
        return text or ""
    else:
        try:
            return data.decode("utf-8", errors="ignore")
        except Exception:
            return ""


def render_results(results: List[Dict], query_label: str):
    """
    Render search results (used for both keyword and JD search).

    Includes:
      - Summary bar (total resumes, matched, best, average).
      - Tooltip on match score using score_explanation from backend.
      - 'Open resume' link using /resume_file/{id}.
      - Shows YOE and education derived by backend.
      - Uses backend snippet (already cleaned & truncated).
    """
    total_resumes = get_resume_count()

    if not results:
        if total_resumes > 0:
            st.info(f"No matching resumes found for this query out of {total_resumes} indexed resumes.")
        else:
            st.info("No resumes indexed yet. Upload some resumes first.")
        return

    scores = [r.get("match_score", 0) for r in results]
    best_score = max(scores) if scores else 0
    avg_score = sum(scores) / len(scores) if scores else 0.0

    # Summary row
    st.markdown("<div class='summary-row'>", unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            f"<div class='summary-card'><div class='summary-label'>Total resumes</div>"
            f"<div class='summary-value'>{total_resumes}</div></div>",
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            f"<div class='summary-card'><div class='summary-label'>Matched resumes</div>"
            f"<div class='summary-value'>{len(results)}</div></div>",
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            f"<div class='summary-card'><div class='summary-label'>Best match</div>"
            f"<div class='summary-value'>{best_score:.0f}%</div></div>",
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            f"<div class='summary-card'><div class='summary-label'>Average match</div>"
            f"<div class='summary-value'>{avg_score:.1f}%</div></div>",
            unsafe_allow_html=True,
        )
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(
        f"<div class='results-header'>Showing top {len(results)} matches for <strong>{query_label}</strong></div>",
        unsafe_allow_html=True,
    )
    st.write("")

    for res in results:
        score = res.get("match_score", 0)
        rid = res.get("id")
        filename = res.get("filename", "")
        snippet = (res.get("snippet", "") or "").strip()
        explanation = res.get("score_explanation", "") or ""

        resume_years = res.get("resume_years", None)
        degree_level = res.get("degree_level", None)
        degree_label = degree_level_to_label(degree_level)

        display_name = filename_to_display_name(filename)
        score_width = max(0, min(100, score))
        border_color = score_to_border_color(score)

        safe_explanation = html.escape(explanation, quote=True)
        resume_url = f"{API_URL}/resume_file/{rid}" if rid is not None else "#"

        st.markdown(
            f"<div class='result-card' style='border-left-color: {border_color};'>",
            unsafe_allow_html=True,
        )

        meta_parts = [f"ID: {rid}", f"File: {filename}"]
        if resume_years is not None:
            try:
                y = float(resume_years)
                meta_parts.append(f"YOE: {y:.1f} yrs")
            except (TypeError, ValueError):
                pass
        if degree_label:
            meta_parts.append(f"Degree: {degree_label}")

        meta_text = " • ".join(meta_parts)

        st.markdown(
            f"""
            <div class='result-header'>
                <div>
                    <div class='result-title'>{display_name}</div>
                    <div class='result-meta'>
                        {meta_text}
                        • <a href="{resume_url}" target="_blank" style="color:#38bdf8;text-decoration:none;">
                            Open resume ↗
                          </a>
                    </div>
                </div>
                <div class='score-pill' title="{safe_explanation}">
                    {score}% match
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        bar_html = f"""
        <div class='score-bar-bg'>
          <div class='score-bar-fill' style='width:{score_width}%;'></div>
        </div>
        """
        col_bar, col_snip = st.columns([1.2, 3.8])
        with col_bar:
            st.markdown(bar_html, unsafe_allow_html=True)
        with col_snip:
            st.markdown("<div class='snippet-label'>Snippet</div>", unsafe_allow_html=True)
            highlighted = highlight_snippet(snippet, query_label)
            st.markdown(f"<div class='snippet-text'>{highlighted}</div>", unsafe_allow_html=True)

        st.markdown("</div>", unsafe_allow_html=True)


def save_uploaded_resumes(files):
    """Save uploaded resume files into data/resumes folder."""
    if not files:
        return 0, None

    base_dir = os.getcwd()
    resumes_dir = os.path.join(base_dir, "data", "resumes")
    os.makedirs(resumes_dir, exist_ok=True)

    saved = 0
    for f in files:
        target_path = os.path.join(resumes_dir, f.name)
        with open(target_path, "wb") as out:
            out.write(f.getbuffer())
        saved += 1

    return saved, resumes_dir


def trigger_reindex():
    """Call the backend /reindex endpoint to re-ingest and rebuild the index."""
    try:
        resp = requests.post(f"{API_URL}/reindex", timeout=120)
        if resp.status_code == 200:
            return True, resp.json()
        else:
            return False, {"error": f"API error {resp.status_code}: {resp.text}"}
    except Exception as e:
        return False, {"error": str(e)}


# ---------- SIDEBAR ----------
st.sidebar.title("Settings")
limit = st.sidebar.slider("Max results", min_value=3, max_value=20, value=8)
st.sidebar.caption("Control how many candidates to show per search.")


# ---------- MAIN LAYOUT ----------
st.markdown("<div class='main-shell'>", unsafe_allow_html=True)

# Top nav
st.markdown(
    """
    <div class="top-nav">
        <div class="nav-left">
            <div class="nav-logo">AR</div>
            <div>
                <div class="nav-title">Aleroh Resume Matcher</div>
                <div class="nav-subtitle">Internal AI tool • Candidate ranking for JDs</div>
            </div>
        </div>
        <div class="nav-right">
            <span class="nav-pill">v1.0 • Prototype</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

resume_count = get_resume_count()

# HERO
st.markdown(
    f"""
    <div class="hero">
        <div class="hero-top">
            <div>
                <div class="app-title"><span class="brand">Aleroh</span> Resume Matcher</div>
                <div class="app-subtitle">
                    AI-powered resume search that ranks candidates by how closely their profiles
                    match your requirements, combining semantic AI, keyword relevance, years of
                    experience, and education.
                </div>
            </div>
            <div class="hero-right">
                <div class="hero-badge">AI POWERED</div>
                <div>
                    <span class="hero-metric-label">Indexed resumes: </span>
                    <span class="hero-metric-value">{resume_count}</span><br/>
                    <span class="hero-metric-label">Engine: </span>
                    <span class="hero-metric-value">Azure OpenAI + BM25</span>
                </div>
            </div>
        </div>
        <div class="hero-subline">
            Run <span>keyword searches</span>, match full <span>job descriptions</span>, upload new resumes, 
            and explore the resume pool in one place.
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------- MODE SELECTOR ----------
mode = st.radio(
    "Choose what you want to do",
    ["Keyword search", "Job description match", "Resume list", "Upload resumes"],
    horizontal=True,
)

st.markdown("")

# ---------- KEYWORD SEARCH ----------
if mode == "Keyword search":
    st.subheader("🔎 Keyword search")
    st.caption("Type a short query like a role or skill combination.")

    col_query, col_btn = st.columns([4, 1])
    with col_query:
        query = st.text_input(
            "Search query",
            placeholder="e.g. senior python backend developer, react frontend, aws cloud, data engineer",
            label_visibility="visible",
        )
    with col_btn:
        st.write("")
        search_button = st.button("Search", use_container_width=True)

    st.markdown("---")

    if search_button:
        if not query.strip():
            st.warning("Please enter a query.")
        else:
            with st.spinner("Running semantic search..."):
                results = call_semantic_search(query, limit=limit)
            render_results(results, f'"{query}"')
    else:
        st.info("Type a query above and click **Search** to see matching candidates.")

# ---------- JD MATCH ----------
elif mode == "Job description match":
    st.subheader("📄 Job description match")
    st.caption("Paste a full job description or upload a JD document. The system will rank all resumes against this JD.")

    jd_mode = st.radio(
        "How do you want to provide the JD?",
        ["Paste text", "Upload file"],
        horizontal=True,
    )

    jd_text = ""

    if jd_mode == "Paste text":
        jd_text = st.text_area(
            "Job description text",
            placeholder="Paste the full job description here...",
            height=220,
        )
    else:
        jd_file = st.file_uploader(
            "Upload JD document (.pdf, .docx, .txt)",
            type=["pdf", "docx", "txt"],
        )
        if jd_file is not None:
            with st.spinner("Extracting text from JD file..."):
                jd_text = extract_text_from_upload(jd_file)
            if not jd_text.strip():
                st.error("Could not extract text from this file. Try a different format or paste the JD text.")
            else:
                st.success("Extracted text from JD. You can review or edit it below.")
                jd_text = st.text_area(
                    "Extracted job description (you can edit if needed)",
                    value=jd_text,
                    height=220,
                )
        else:
            jd_text = ""

    match_button = st.button("Match JD with resumes")

    st.markdown("---")

    if match_button:
        if not jd_text or not jd_text.strip():
            st.warning("Please paste the job description text or upload a valid JD file.")
        else:
            with st.spinner("Running JD-based semantic matching..."):
                results = call_semantic_search(jd_text, limit=limit)
            render_results(results, "Job Description")
    else:
        st.info("Provide a job description above and click **Match JD with resumes**.")

# ---------- RESUME LIST ----------
elif mode == "Resume list":
    st.subheader("📚 Resume pool")
    st.caption("View all resumes currently indexed by the system.")

    resumes = get_all_resumes()
    total = len(resumes)
    st.markdown(f"**Total resumes indexed:** {total}")

    if not resumes:
        st.info("No resumes found. Upload some resumes in the *Upload resumes* tab.")
    else:
        st.markdown("---")
        for r in resumes:
            rid = r.get("id")
            filename = r.get("filename", "")
            display = filename_to_display_name(filename)
            resume_url = f"{API_URL}/resume_file/{rid}" if rid is not None else "#"

            st.markdown(
                f"""
                <div class='result-card' style='border-left-color:#4b5563; margin-bottom:0.4rem;'>
                    <div class='result-header'>
                        <div>
                            <div class='result-title'>{display}</div>
                            <div class='result-meta'>
                                ID: {rid} • File: {filename}
                            </div>
                        </div>
                        <div>
                            <a href="{resume_url}" target="_blank" style="color:#38bdf8;text-decoration:none;font-size:0.8rem;">
                                Open resume ↗
                            </a>
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

# ---------- RESUME UPLOAD ----------
else:
    st.subheader("📤 Upload resumes")
    st.caption(
        "Upload one or more resume files. They will be saved into the local "
        "`data/resumes` folder and the system will automatically re-ingest and reindex them."
    )

    uploaded_files = st.file_uploader(
        "Upload resume files (.pdf, .docx, .txt)",
        type=["pdf", "docx", "txt"],
        accept_multiple_files=True,
    )

    if st.button("Upload & reindex resumes"):
        if not uploaded_files:
            st.warning("Please select at least one resume file to upload.")
        else:
            with st.spinner("Saving resumes to data/resumes..."):
                saved_count, dir_path = save_uploaded_resumes(uploaded_files)

            if saved_count == 0:
                st.error("No resumes were saved. Please try again.")
            else:
                st.success(
                    f"Saved {saved_count} resume(s) into `{dir_path}`."
                )

                with st.spinner("Re-indexing resumes (ingest + embeddings)..."):
                    ok, info = trigger_reindex()

                if ok:
                    st.success(
                        f"Reindex complete. Backend reports {info.get('resumes_ingested', 'unknown')} "
                        "resumes ingested. New resumes are now searchable."
                    )
                else:
                    st.error(
                        "Resumes were saved, but automatic reindexing failed. "
                        "Details: " + str(info.get('error'))
                    )
                    st.info("You can still manually run the embedding_index script as a fallback.")

st.markdown("</div>", unsafe_allow_html=True)  # close main-shell
