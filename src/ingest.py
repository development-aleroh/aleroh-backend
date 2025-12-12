import os
from typing import List
from parser import extract_resume_text
from database import init_db, get_connection, DB_PATH

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESUME_DIR = os.path.join(BASE_DIR, "data", "resumes")

def ingest_resumes():
    print(f"Using resume directory: {RESUME_DIR}")
    print(f"Using database: {DB_PATH}")

    # Ensure DB and table exist
    init_db()

    conn = get_connection()
    cursor = conn.cursor()

    files = os.listdir(RESUME_DIR)
    if not files:
        print("No files found in resumes directory.")
        return

    for filename in files:
        path = os.path.join(RESUME_DIR, filename)

        if not os.path.isfile(path):
            continue

        print(f"Processing: {filename}")

        text = extract_resume_text(path)
        if not text:
            print(f"Skipping {filename}: no text extracted.")
            continue

        # Optional: check if already exists to avoid duplicates
        cursor.execute(
            "SELECT id FROM resumes WHERE filename = ?",
            (filename,),
        )
        exists = cursor.fetchone()
        if exists:
            print(f"Already in DB, skipping: {filename}")
            continue

        cursor.execute(
            "INSERT INTO resumes (filename, text_content) VALUES (?, ?)",
            (filename, text),
        )
        conn.commit()
        print(f"Inserted: {filename}")

    conn.close()
    print("Ingestion complete.")

if __name__ == "__main__":
    ingest_resumes()
