import os
from typing import Optional
from PyPDF2 import PdfReader
import docx

def extract_text_from_pdf(path: str) -> str:
    reader = PdfReader(path)
    text_parts = []
    for page in reader.pages:
        text_parts.append(page.extract_text() or "")
    return "\n".join(text_parts)

def extract_text_from_docx(path: str) -> str:
    doc = docx.Document(path)
    return "\n".join([para.text for para in doc.paragraphs])

def extract_text_from_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()

def extract_resume_text(path: str) -> Optional[str]:
    """
    Detect file type by extension and extract text.
    Supports: .pdf, .docx, .txt
    """
    ext = os.path.splitext(path)[1].lower()

    try:
        if ext == ".pdf":
            return extract_text_from_pdf(path)
        elif ext == ".docx":
            return extract_text_from_docx(path)
        elif ext == ".txt":
            return extract_text_from_txt(path)
        else:
            print(f"Unsupported file type for: {path}")
            return None
    except Exception as e:
        print(f"Error extracting text from {path}: {e}")
        return None
