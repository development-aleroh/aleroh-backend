import os
from typing import List, Dict

def load_resumes(resume_dir: str) -> List[Dict]:
    """
    Loads all .txt resumes from a directory.
    Returns a list of dicts: { 'filename': str, 'content': str }
    """
    resumes = []
    for filename in os.listdir(resume_dir):
        if not filename.lower().endswith(".txt"):
            continue

        path = os.path.join(resume_dir, filename)
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            resumes.append({"filename": filename, "content": content})
        except Exception as e:
            print(f"Error reading {filename}: {e}")

    return resumes
