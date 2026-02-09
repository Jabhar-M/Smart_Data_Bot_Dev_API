import re

def preprocess_text_for_embedding(text: str) -> str:
    if not text or text == "NA":
        return text
    text = text.replace('\x00', '')  # Remove null bytes that cause PostgreSQL UTF-8 errors
    text = text.lower()
    text = re.sub(r'[_\[\]{}()\-.,;:!@#$%^&*+=|\\/<>?~`]', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    text = text.strip()
    return text