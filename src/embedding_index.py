import os
import sqlite3
from typing import List, Dict

import chromadb
from openai import AzureOpenAI
from dotenv import load_dotenv

# -------- PATHS (match app.py) --------
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "resumes.db")
CHROMA_PATH = os.path.join(BASE_DIR, "chroma")
COLLECTION_NAME = "resumes"

# -------- Load .env --------
env_path = os.path.join(BASE_DIR, ".env")
load_dotenv(env_path)


def _get_azure_client() -> AzureOpenAI:
    """
    Create and return an AzureOpenAI client.
    Uses env vars, including the embedding deployment name.
    """
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    api_version = os.getenv("AZURE_OPENAI_API_VERSION")
    deployment = os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT")  # should be 3-large deployment

    missing = [
        name
        for name, val in [
            ("AZURE_OPENAI_API_KEY", api_key),
            ("AZURE_OPENAI_ENDPOINT", endpoint),
            ("AZURE_OPENAI_API_VERSION", api_version),
            ("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", deployment),
        ]
        if not val
    ]

    if missing:
        raise RuntimeError(
            "Azure OpenAI environment variables are not fully set. "
            f"Missing: {', '.join(missing)}. "
            "Please define them in your .env file at the project root."
        )

    client = AzureOpenAI(
        api_key=api_key,
        api_version=api_version,
        azure_endpoint=endpoint,
    )

    # store deployment name on client instance so we reuse it elsewhere
    client._embedding_deployment = deployment  # type: ignore[attr-defined]
    return client


# ---------- DB helpers ----------

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_all_resumes() -> List[Dict]:
    """
    Read all resumes from SQLite.
    Schema: resumes(id, filename, text_content)
    """
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id, filename, text_content FROM resumes")
        rows = cur.fetchall()
        return [
            {
                "id": row["id"],
                "filename": row["filename"],
                "text_content": row["text_content"] or "",
            }
            for row in rows
        ]
    finally:
        conn.close()


# ---------- Embedding helpers ----------

def _embed_texts(client: AzureOpenAI, deployment: str, texts: List[str]) -> List[List[float]]:
    """
    Call Azure OpenAI to get embeddings for a list of texts.
    Uses the deployment set in AZURE_OPENAI_EMBEDDING_DEPLOYMENT,
    which should be a deployment of model `text-embedding-3-large`.
    """
    # To be safe with token limits, truncate each resume to first ~3000 chars
    truncated = [t[:3000] for t in texts]

    response = client.embeddings.create(
        model=deployment,   # deployment name, not raw model name
        input=truncated,
    )

    embeddings = [item.embedding for item in response.data]
    return embeddings


def get_query_embedding(text: str) -> List[float]:
    """
    Public helper used by app.py to embed a single query/JD
    with the SAME deployment/model that was used to build the index.
    """
    client = _get_azure_client()
    deployment = client._embedding_deployment  # type: ignore[attr-defined]
    emb = _embed_texts(client, deployment, [text])
    return emb[0]


# ---------- Index builder ----------

def build_index():
    """
    Build (or rebuild) the Chroma index from the resumes DB.
    - Each resume becomes one document.
    - Metadata includes resume_id and filename.
    """
    client = _get_azure_client()
    deployment = client._embedding_deployment  # type: ignore[attr-defined]

    print(f"Building Chroma index from resumes.db using deployment '{deployment}' ...")
    resumes = get_all_resumes()
    print(f"Found {len(resumes)} resumes in DB.")

    if not resumes:
        print("No resumes found. Nothing to index.")
        return

    client_chroma = chromadb.PersistentClient(path=CHROMA_PATH)

    # Drop existing collection if any, then recreate
    try:
        client_chroma.delete_collection(COLLECTION_NAME)
        print("Deleted existing Chroma collection.")
    except Exception:
        # Collection might not exist yet; that's fine
        pass

    collection = client_chroma.create_collection(name=COLLECTION_NAME)

    ids = []
    documents = []
    metadatas = []

    for r in resumes:
        rid = r["id"]
        fname = r["filename"]
        text = r["text_content"] or ""

        if not text.strip():
            continue

        ids.append(str(rid))
        documents.append(text)
        metadatas.append(
            {
                "resume_id": rid,
                "filename": fname,
            }
        )

    print("Calling Azure OpenAI for embeddings...")
    embeddings = _embed_texts(client, deployment, documents)
    print("Embeddings created. Adding to Chroma...")

    collection.add(
        ids=ids,
        documents=documents,
        metadatas=metadatas,
        embeddings=embeddings,
    )

    print("Chroma index build complete.")


if __name__ == "__main__":
    build_index()
