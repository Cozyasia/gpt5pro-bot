from pathlib import Path


class DocumentProvider:
    """Small extraction boundary; richer PDF/DOCX extractors can be plugged in later."""

    SUPPORTED_SUFFIXES = {".txt", ".md", ".csv", ".json", ".pdf", ".docx"}

    def extract(self, filename: str, content: bytes) -> str:
        suffix = Path(filename).suffix.lower()
        if suffix not in self.SUPPORTED_SUFFIXES:
            raise ValueError(f"Unsupported document type: {suffix or 'unknown'}")
        if suffix in {".txt", ".md", ".csv", ".json"}:
            return content.decode("utf-8", errors="replace")
        if suffix == ".pdf":
            from io import BytesIO
            from PyPDF2 import PdfReader

            return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages)
        from io import BytesIO
        from docx import Document

        document = Document(BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs)
