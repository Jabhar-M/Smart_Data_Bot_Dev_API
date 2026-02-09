import base64
import os
import re
import unicodedata
import tempfile
from typing import Dict, Any, Optional
import fitz
import tiktoken
from docx import Document
from pptx import Presentation
import pandas as pd
import aspose.words as aw  # For DOC to DOCX conversion
from langchain_text_splitters import RecursiveCharacterTextSplitter

enc = tiktoken.get_encoding("o200k_base")

def preprocess_text(text):
    """Cleans and normalizes extracted text."""
    if not isinstance(text, str):  # Ensure input is a string
        return ""

    # Normalize Unicode characters
    lines = text.splitlines()
    cleaned_lines = []

    for line in lines:
        line = unicodedata.normalize("NFKD", line)  # Normalize Unicode
        line = re.sub(r"[^\x20-\x7E]", "", line)  # Remove non-ASCII characters
        line = re.sub(r"([.\-_])(?:\s*\1){4,}", " ", line)  # Replace repeated patterns like .... or ----
        line = re.sub(r"(?:\s*[.\-_]\s*){4,}", " ", line)  # Handle spaced patterns
        line = re.sub(r"\s{2,}", " ", line).strip()  # Normalize whitespace

        if line and not re.fullmatch(r"[.\-_ ]{3,}", line):  # Skip lines with only repeated patterns
            cleaned_lines.append(line)

    # Join cleaned lines into a single paragraph
    paragraph = " ".join(cleaned_lines)
    paragraph = re.sub(r"-\s+", "", paragraph)  # Remove hyphenated line breaks
    text = paragraph.strip()

    # Additional cleaning steps
    text = text.replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ').replace('\x0c', ' ')
    text = text.replace('\x00', '')  # Remove null bytes that cause PostgreSQL UTF-8 errors
    text = text.lower()
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)  # Remove emojis
    text = re.sub(r'(\s?[\u2022\-\*]{2,}\s?)+', ' ', text)  # Remove multi-bullets
    text = re.sub(r'\s*\.\s*(?:\.\s*){2,}\s*', ' ', text)  # Remove dot leaders
    text = re.sub(r'[^a-z0-9.,!?;:\'\"/()%$@&=*#+~\-_ ]+', ' ', text)  # Remove unwanted characters
    text = re.sub(r'\s+', ' ', text)  # Normalize whitespace
    text = re.sub(r'[-]{2,}', ' ', text)  # Remove multiple dashes

    return text.strip()

def extract_text_from_pdf(path):
    """Extracts text from PDF files."""
    try:
        doc = fitz.open(path)
        text = ""
        for page in doc:
            text += page.get_text()
        doc.close()
        return text
    except Exception as e:
        print(f"❌ Error during PDF text extraction: {e}")
        return ""

def extract_text_from_docx(path):
    """Extracts text from DOCX files."""
    try:
        doc = Document(path)
        text_parts = []
        for para in doc.paragraphs:
            cleaned_para = para.text.strip()
            if cleaned_para:
                text_parts.append(cleaned_para)
        
        for table_num, table in enumerate(doc.tables):
            text_parts.append(f'\n[TABLE_START table={table_num+1}]')
            for row in table.rows:
                row_cells = [cell.text.strip() for cell in row.cells]
                if any(row_cells):
                    text_parts.append(' | '.join(row_cells))
            text_parts.append('[TABLE_END]\n')
        
        return "\n".join(text_parts)
    except Exception as e:
        print(f"❌ Error during DOCX text extraction: {e}")
        return ""

def convert_doc_to_docx(doc_path):
    """Converts .doc to .docx using Aspose.Words."""
    try:
        doc = aw.Document(doc_path)
        docx_path = doc_path + "x"
        doc.save(docx_path)
        return docx_path
    except Exception as e:
        print(f"❌ Aspose.Words conversion error: {e}")
        return None

def extract_text_from_doc(path):
    """Extracts text from DOC files by converting to DOCX first."""
    try:
        # Convert DOC to DOCX
        docx_path = convert_doc_to_docx(path)
        if docx_path and os.path.exists(docx_path):
            text = extract_text_from_docx(docx_path)
            # Clean up converted file
            os.remove(docx_path)
            return text
        return ""
    except Exception as e:
        print(f"❌ Error during DOC text extraction: {e}")
        return ""

def extract_text_from_pptx(path):
    """Extracts text from PPTX files."""
    try:
        prs = Presentation(path)
        text = ""
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    text += shape.text + "\n"
        return text
    except Exception as e:
        print(f"❌ Error during PPTX text extraction: {e}")
        return ""

def extract_text_from_xlsx(path):
    """Extracts text from Excel files."""
    try:
        text = ""
        with pd.ExcelFile(path) as xl:
            for sheet in xl.sheet_names:
                df = xl.parse(sheet)
                df.dropna(how="all", inplace=True)
                df.dropna(axis=1, how="all", inplace=True)
                df = df.astype(str)
                df.fillna("", inplace=True)
                text += f"\n[SHEET: {sheet}]\n"
                text += df.to_string(index=False) + "\n"
        return text
    except Exception as e:
        print(f"❌ Error during Excel text extraction: {e}")
        return ""

def extract_text_from_csv(path):
    """Extracts text from CSV files."""
    try:
        df = pd.read_csv(path, dtype=str, encoding="utf-8")
        df.fillna("", inplace=True)
        return df.to_string(index=False)
    except Exception as e:
        print(f"❌ Error during CSV text extraction: {e}")
        return ""

def extract_text_from_txt(path):
    """Extracts text from TXT files."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        print(f"❌ Error during TXT text extraction: {e}")
        return ""

def convert_data_to_file_and_extract_text(data: Dict[str, Any]) -> Optional[str]:
    """
    Converts base64 data to a file and extracts text from it.
    
    Args:
        data: Dictionary containing:
            - file_name: Name of the file
            - file_type: Type/extension of the file
            - file_content_base64: Base64 encoded content
    
    Returns:
        Extracted and preprocessed text from the file, or None if extraction fails
    """
    try:
        # Validate required fields
        required_fields = ['file_name', 'file_type', 'file_content_base64']
        for field in required_fields:
            if field not in data:
                print(f"❌ Missing required field: {field}")
                return None
        
        file_name = data['file_name']
        file_type = data['file_type'].lower().strip('.')
        file_content_base64 = data['file_content_base64']
        
        # Create temporary file
        with tempfile.NamedTemporaryFile(suffix=f".{file_type}", delete=False) as temp_file:
            temp_path = temp_file.name
            
            # Decode base64 and write to temporary file
            try:
                file_content = base64.b64decode(file_content_base64)
                temp_file.write(file_content)
            except Exception as e:
                print(f"❌ Error decoding base64 content: {e}")
                return None
        
        print(f"📄 Processing file: {file_name}.{file_type}")
        
        # Extract text based on file type
        extracted_text = ""
        
        if file_type == "pdf":
            extracted_text = extract_text_from_pdf(temp_path)
        elif file_type == "docx":
            extracted_text = extract_text_from_docx(temp_path)
        elif file_type == "doc":
            extracted_text = extract_text_from_doc(temp_path)
        elif file_type in ["pptx", "ppt"]:
            extracted_text = extract_text_from_pptx(temp_path)
        elif file_type in ["xlsx", "xls"]:
            extracted_text = extract_text_from_xlsx(temp_path)
        elif file_type == "csv":
            extracted_text = extract_text_from_csv(temp_path)
        elif file_type == "txt":
            extracted_text = extract_text_from_txt(temp_path)
        else:
            print(f"⚠️ Unsupported file format: {file_type}")
            return None
        
        # Clean up temporary file
        try:
            os.unlink(temp_path)
        except Exception as e:
            print(f"⚠️ Could not delete temporary file: {e}")
        
        if not extracted_text.strip():
            print(f"⚠️ No text could be extracted from {file_name}.{file_type}")
            return None
        
        preprocessed_text = preprocess_text(extracted_text)

        encoded_text = enc.encode(preprocessed_text)
        len_of_extracted_text = len(encoded_text)
        print(f"length of token = {len_of_extracted_text}")

        if len_of_extracted_text > 1000:
            text_splitter = RecursiveCharacterTextSplitter(
                chunk_size=4000,
                chunk_overlap=100,
                length_function=len,
                is_separator_regex=False,
            )
            chunked_documents = text_splitter.create_documents([extracted_text])
            chunked_texts = [f"File name: {file_name}.{file_type}\n\n{doc.page_content}" for doc in chunked_documents]
        else:
            chunked_texts = [f"File name: {file_name}.{file_type}\n\n{preprocessed_text}"]
        print(f"Total chunks created: {len(chunked_texts)}")
        return chunked_texts
        
    except Exception as e:
        print(f"❌ Error in convert_data_to_file_and_extract_text: {e}")
        return None