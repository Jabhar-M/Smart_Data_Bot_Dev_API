import os
import time
import base64
import requests
from datetime import datetime, timezone
from docx import Document
import fitz 
import asyncio
import re
from collections import defaultdict
import pdfplumber
from openai import RateLimitError
from app.db.client import Database as pg_client
from app.agent_infrastructure.infrastructure.llm_clients import gpt_text_embedding_3
from app.core.config import settings
# from langchain_experimental.text_splitter import SemanticChunker
import unicodedata
from pptx import Presentation
import pandas as pd
import aiohttp
from urllib.parse import unquote
import aspose.words as aw
import uuid

# Global text splitter using semantic chunker
# text_splitter = SemanticChunker(gpt_text_embedding_3)

def generate_folder_path_id():
    """Generates a unique folder_path_id using UUID4."""
    return str(uuid.uuid4())

# ─────────────────────────────────────────────────────────────
# AUTHENTICATION
# ─────────────────────────────────────────────────────────────
async def get_access_token():
    """Gets SharePoint access token asynchronously."""
    url = f"https://login.microsoftonline.com/{settings.SP_TENANT_ID}/oauth2/v2.0/token"
    data = {
        "grant_type": "client_credentials",
        "client_id": settings.SP_CLIENT_ID,
        "client_secret": settings.SP_CLIENT_SECRET,
        "scope": "https://graph.microsoft.com/.default"
    }
    async with aiohttp.ClientSession() as session:
        async with session.post(url, data=data) as response:
            if response.status == 200:
                token_data = await response.json()
                token = token_data.get("access_token")
                print(f"✅ Retrieved access token: {token[:50]}...")  # Log the first 50 characters of the token
                return token
            else:
                print(f"❌ Failed to retrieve access token: {response.status} - {await response.text()}")
                return None


# ─────────────────────────────────────────────────────────────
# FILE RETRIEVAL AND METADATA
# ─────────────────────────────────────────────────────────────

async def get_file_metadata_from_link(file_link, access_token):
    """Retrieves metadata for a file using the Microsoft Graph API."""
    try:
        if not access_token:
            raise Exception("Missing access token.")
        # Encode the file link for the Graph API
        encoded = base64.b64encode(file_link.encode()).decode().rstrip('=')
        encoded = encoded.replace('/', '_').replace('+', '-')
        url = f"https://graph.microsoft.com/v1.0/shares/u!{encoded}/driveItem"
        headers = {"Authorization": f"Bearer {access_token}"}
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    # Extract file size, modified by, and file type
                    file_size = data.get("size")
                    modified_by = (
                        data.get("lastModifiedBy", {})
                        .get("user", {})
                        .get("displayName")
                    )
                    file_type = None
                    if data.get("file"):
                        file_type = data["file"].get("mimeType")
                    elif data.get("folder"):
                        file_type = "folder"
                    return {
                        "id": data.get("id"),
                        "last_modified": data.get("lastModifiedDateTime"),
                        "@microsoft.graph.downloadUrl": data.get("@microsoft.graph.downloadUrl"),
                        "parent_reference": data.get("parentReference", {}).get("path"),
                        "file_size": file_size,
                        "modified_by": modified_by,
                        "file_type": file_type,
                    }
                print(f"❌ Graph API failed: {response.status} - {await response.text()}")
    except Exception as e:
        print(f"❌ Error getting file metadata: {e}")
    return {"id": None, "last_modified": None, "@microsoft.graph.downloadUrl": None, "parent_reference": None, "file_size": None, "modified_by": None, "file_type": None}

DOWNLOAD_TIMEOUT = 120  # Timeout for file downloads

async def download_file(file_name, file_id, site_id, download_url, access_token):
    """Downloads a file asynchronously using the @microsoft.graph.downloadUrl."""
    if not access_token or not file_id or not site_id:
        print(f"❌ Missing access token, file ID, or site ID for {file_name}")
        return None
    if not download_url:
        print(f"❌ Could not retrieve download URL for {file_name}")
        return None
    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(download_url, headers=headers, timeout=aiohttp.ClientTimeout(total=DOWNLOAD_TIMEOUT)) as response:
                if response.status == 200:
                    os.makedirs("downloads", exist_ok=True)
                    file_path = os.path.join("downloads", file_name)
                    with open(file_path, "wb") as f:
                        while True:
                            chunk = await response.content.read(8192)
                            if not chunk:
                                break
                            f.write(chunk)
                    return file_path
                else:
                    print(f"❌ Failed to download {file_name}. Status: {response.status} | Msg: {await response.text()}")
    except Exception as e:
        print(f"❌ Error downloading {file_name}: {e}")
    return None


# Global pattern tracking
global_pattern_freq = defaultdict(int)
pattern_file_count = defaultdict(set)

# Regexes to detect noisy patterns
pattern_regexes = [
    re.compile(r'\([^\s()]{1,25}\)'),              
    re.compile(r'[_~][a-zA-Z0-9]{3,20}[_~]')       
]

def extract_suspicious_patterns(text, file_id=None):
    patterns_found = []
    for regex in pattern_regexes:
        matches = regex.findall(text)
        patterns_found.extend(matches)
    return patterns_found

def get_high_frequency_patterns(min_files=3, min_count=5):
    return [
        pattern for pattern, count in global_pattern_freq.items()
        if len(pattern_file_count[pattern]) >= min_files and count >= min_count
    ]

def preprocess_text(text, patterns_to_remove=None):
    """Cleans and normalizes extracted text."""
    if not isinstance(text, str):  # Ensure input is a string
        return ""

    # Remove specific patterns if provided
    if patterns_to_remove:
        for pattern in patterns_to_remove:
            text = text.replace(pattern, '')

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

    # Additional cleaning steps from the original function
    text = text.replace('\r\n', ' ').replace('\n', ' ').replace('\r', ' ').replace('\x0c', ' ')  # Normalize line breaks/form feeds
    text = text.lower()  # Convert to lowercase
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)  # Remove emojis, extended chars
    text = re.sub(r'(\s?[\u2022\-\*]{2,}\s?)+', ' ', text)  # Remove multi-bullets/dashes/stars
    text = re.sub(r'\s*\.\s*(?:\.\s*){2,}\s*', ' ', text)  # Remove dot leaders (3+ dots)
    text = re.sub(r'[^a-z0-9.,!?;:\'\"/()%$@&=*#+~\-_ ]+', ' ', text)  # Remove unwanted characters
    text = re.sub(r'\s+', ' ', text)  # Normalize whitespace
    text = re.sub(r'[-]{2,}', ' ', text)  # Remove multiple dashes

    return text.strip()

# ─────────────────────────────────────────────────────────────
# regex-based sentence chunking
# ─────────────────────────────────────────────────────────────
def simple_split_text(text, max_chunk_size=8000):
    # Regex to split text into sentences (periods, exclamations, question marks followed by a space)
    sentences = re.split(r'(?<=[.!?]) +', text)
    chunks = []
    current_chunk = ""

    for sentence in sentences:
        if len(current_chunk) + len(sentence) + 1 > max_chunk_size:
            chunks.append(current_chunk.strip())
            current_chunk = sentence
        else:
            current_chunk += " " + sentence

    if current_chunk:
        chunks.append(current_chunk.strip())

    return chunks

# ─────────────────────────────────────────────────────────────
# PDF and DOCX text extraction
# ─────────────────────────────────────────────────────────────
def extract_text_from_pdf(path):
    """Extracts text from PDF files."""
    try:
        doc = fitz.open(path)
        text = ""
        for page in doc:
            text += page.get_text()
        return text
    except Exception as e:
        print(f"❌ Error during PDF text extraction for {os.path.basename(path)}: {e}")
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
            for row in table.rows:
                row_cells = [cell.text.strip() for cell in row.cells]
                if any(row_cells):
                    row_text = ' | '.join(row_cells)
                    text_parts.append(row_text)
        full_text = "\n".join(text_parts)
        return full_text
    except Exception as e:
        print(f"❌ Error during DOCX text extraction for {os.path.basename(path)}: {e}")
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
        print(f"❌ Error during PPTX text extraction for {os.path.basename(path)}: {e}")
        return ""

def extract_text_from_ppt(path):
    """Extracts text from PPTX files directly using python-pptx."""
    try:
        return extract_text_from_pptx(path)
    except Exception as e:
        print(f"❌ Error during PPT text extraction for {os.path.basename(path)}: {e}")
        return ""

def extract_text_from_csv(path):
    """Extracts text from CSV files using pandas."""
    try:
        df = pd.read_csv(path, dtype=str, encoding="utf-8")
        df.fillna("", inplace=True)
        text = df.to_string(index=False)
        return text
    except Exception as e:
        print(f"❌ Error during CSV text extraction for {os.path.basename(path)}: {e}")
        return ""

def extract_text_from_txt(path):
    """Extracts text from TXT files."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read()
    except Exception as e:
        print(f"❌ Error during TXT text extraction for {os.path.basename(path)}: {e}")
        return ""

def extract_text_from_xlsb_xlsm(path):
    """Extracts text from XLSB and XLSM files using pandas."""
    try:
        if path.lower().endswith(".xlsb"):
            with pd.ExcelFile(path, engine="pyxlsb") as xl:
                text = ""
                for sheet in xl.sheet_names:
                    df = xl.parse(sheet)
                    df.dropna(how="all", inplace=True)
                    df.dropna(axis=1, how="all", inplace=True)
                    df = df.astype(str)
                    df.fillna("", inplace=True)
                    text += df.to_string(index=False) + "\n"
            return text
        elif path.lower().endswith(".xlsm"):
            with pd.ExcelFile(path, engine="openpyxl") as xl:
                text = ""
                for sheet in xl.sheet_names:
                    df = xl.parse(sheet)
                    df.dropna(how="all", inplace=True)
                    df.dropna(axis=1, how="all", inplace=True)
                    df = df.astype(str)
                    df.fillna("", inplace=True)
                    text += df.to_string(index=False) + "\n"
            return text
        else:
            return ""
    except Exception as e:
        print(f"❌ Error during XLSB/XLSM text extraction for {os.path.basename(path)}: {e}")
        return ""


def extract_text_from_xlsx(path):
    """Extracts text from Excel files."""
    try:
        with pd.ExcelFile(path) as xl:
            text = ""
            for sheet in xl.sheet_names:
                df = xl.parse(sheet)
                df.dropna(how="all", inplace=True)
                df.dropna(axis=1, how="all", inplace=True)
                df = df.astype(str)
                df.fillna("", inplace=True)
                text += df.to_string(index=False) + "\n"
        return text
    except Exception as e:
        print(f"❌ Error during Excel text extraction for {os.path.basename(path)}: {e}")
        return ""

def convert_doc_to_docx(doc_path):
    """Converts .doc to .docx using Aspose.Words."""
    try:
        doc = aw.Document(doc_path)
        docx_path = doc_path + "x" if not doc_path.lower().endswith(".docx") else doc_path
        doc.save(docx_path)
        print(f"✅ Converted {doc_path} to {docx_path}")
        return docx_path
    except Exception as e:
        print(f"❌ Aspose.Words conversion error: {e}")
        return None

def split_text_into_sentence_chunks(text, max_chunk_size=1500, min_chunk_size=300):
    # Split text into sentences using regex (handles ., !, ?)
    sentences = re.split(r'(?<=[.!?])\s+', text)
    chunks = []
    current_chunk = ''
    for sentence in sentences:
        if not sentence.strip():
            continue
        # If adding this sentence would exceed max_chunk_size, start a new chunk
        if len(current_chunk) + len(sentence) + 1 > max_chunk_size:
            if len(current_chunk) >= min_chunk_size:
                chunks.append(current_chunk.strip())
            current_chunk = sentence
        else:
            if current_chunk:
                current_chunk += ' '
            current_chunk += sentence
    if len(current_chunk) >= min_chunk_size:
        chunks.append(current_chunk.strip())
    return chunks

def extract_text_from_doc_sync(path, file_id):
    """Extracts text from DOC/DOCX files."""
    # Convert to docx if needed
    if path.lower().endswith((".doc", ".docs")) and not path.lower().endswith(".docx"):
        path = convert_doc_to_docx(path)
    # Now use python-docx for extraction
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
                    row_text = ' | '.join(row_cells)
                    text_parts.append(row_text)
            text_parts.append('[TABLE_END]\n')
        full_text = "\n".join(text_parts)
    except Exception as e:
        print(f"❌ Error during DOC/DOCS text extraction for {os.path.basename(path)}: {e}")
        return []
    cleaned = preprocess_text(full_text)
    # Use sentence-based chunking
    chunks = split_text_into_sentence_chunks(cleaned, max_chunk_size=1500, min_chunk_size=30)
    return chunks

# ─────────────────────────────────────────────────────────────
# Retry wrapper for API rate limits
# ─────────────────────────────────────────────────────────────

def retry_with_backoff(func):
    def wrapper(*args, **kwargs):
        for attempt in range(1, 6):
            try:
                return func(*args, **kwargs)
            except RateLimitError:
                wait = 2 ** attempt
                print(f"⏳ Rate limit hit. Retrying in {wait}s...")
                time.sleep(wait)
        raise Exception("❌ Max retries reached.")
    return wrapper


# ─────────────────────────────────────────────────────────────
# DATABASE HELPERS
# ─────────────────────────────────────────────────────────────
def parse_datetime(dt_str):
    try:
        return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

async def is_file_already_stored(file_name, file_link, modified, conn):
    async with conn.transaction():
        row = await conn.fetchrow("""
            SELECT last_modified FROM sharepoint_data
            WHERE file_name = $1 AND file_link = $2
            ORDER BY last_modified DESC LIMIT 1;
        """, file_name, file_link)
        return row and row['last_modified'] >= modified

async def delete_existing_entry(file_name, file_link, conn):
    async with conn.transaction():
        await conn.execute("""
            DELETE FROM sharepoint_data WHERE file_name = $1 AND file_link = $2;
        """, file_name, file_link)



async def get_folder_path_id_from_db(folder_path, conn):
    """
    Looks up the folder_path_id from sharepoint_data for the given folder_path.
    Returns the folder_path_id if found, else None.
    """
    try:
        async with conn._pool.acquire() as connection:
            row = await connection.fetchrow("""
                SELECT folder_path_id FROM sharepoint_data
                WHERE folder_path = $1
                LIMIT 1;
            """, folder_path)
            if row and row["folder_path_id"]:
                return row["folder_path_id"]
            else:
                return None
    except Exception as e:
        print(f"❌ Error retrieving folder_path_id from DB: {e}")
        return None



# ─────────────────────────────────────────────────────────────
# EMBEDDING
# ─────────────────────────────────────────────────────────────
def get_embedding(text):
    return gpt_text_embedding_3.embed_query(text[:16000])


# ─────────────────────────────────────────────────────────────
# CLEANUP
# ─────────────────────────────────────────────────────────────
def cleanup_downloads_folder():
    folder = "downloads"
    if os.path.exists(folder):
        for file in os.listdir(folder):
            path = os.path.join(folder, file)
            if os.path.isfile(path):
                try:
                    os.remove(path)
                except Exception as e:
                    print(f"❌ Could not delete {path}: {e}")

def cleanup_downloads_after_processing():
    folder = "downloads"
    if os.path.exists(folder) and os.listdir(folder):
        print("🧹 Cleaning up leftover files.")
        cleanup_downloads_folder()
    else:
        print("✅ No leftover files to clean.")

def human_readable_size(size_bytes):
    if size_bytes is None:
        return None
    try:
        size_bytes = float(size_bytes)
        if size_bytes < 1024:
            return f"{size_bytes:.2f} B"
        elif size_bytes < 1024 ** 2:
            return f"{size_bytes / 1024:.2f} KB"
        elif size_bytes < 1024 ** 3:
            return f"{size_bytes / (1024 ** 2):.2f} MB"
        else:
            return f"{size_bytes / (1024 ** 3):.2f} GB"
    except Exception:
        return str(size_bytes)

# ─────────────────────────────────────────────────────────────
# MAIN PIPELINE
# ─────────────────────────────────────────────────────────────
async def process_files_from_api(data: list):
    cleanup_downloads_folder()
    access_token = await get_access_token()
    if not access_token:
        print("❌ Could not retrieve access token. Exiting.")
        return
    conn = pg_client
    await conn.init()
    for idx, file in enumerate(data):
        file_path = None
        if not isinstance(file, dict):
            print(f"⚠️ Skipping invalid entry at index {idx}: {file}")
            continue
        file_name = file.get("file_name")
        file_link = file.get("file_link")
        sharepoint_site = file.get("sharepoint_site", "Unknown")
        metadata = await get_file_metadata_from_link(file_link, access_token)
        file_id = metadata.get("id")
        last_modified_str = metadata.get("last_modified")
        modified_dt = parse_datetime(last_modified_str) if last_modified_str else None
        parent_ref = metadata.get("parent_reference")
        folder_path = None
        library_name = None
        # Always use the full path from parent_reference if available
        if parent_ref:
            clean_path = parent_ref
            if "/root:/" in clean_path:
                clean_path = clean_path.split("/root:/", 1)[-1]
            clean_path = clean_path.strip(":/")
            if clean_path:
                library_name = clean_path.split("/", 1)[0]
                folder_path = clean_path  # Always use the full path from metadata
        else:
            # Fallback to input folder_path if no parent_reference
            folder_path = file.get("folder_path")
            # Optionally, prepend library_name if you can infer it from elsewhere
        # Guarantee folder_path starts with library_name
        if library_name:
            if not folder_path:
                folder_path = clean_path  # full path from metadata, starts with library_name
            elif not folder_path.startswith(library_name):
                folder_path = f"{library_name}/{folder_path}".strip("/")

        folder_path_id = file.get("folder_path_id") or metadata.get("folder_path_id")

        if not folder_path:
            print(f"❌ Skipping file due to missing folder_path: {file_name}")
            continue

        # Always try to get the folder_path_id from the DB first
        if not folder_path_id:
            folder_path_id = await get_folder_path_id_from_db(folder_path, conn)
            if not folder_path_id:
                folder_path_id = generate_folder_path_id()
                print(f"⚠️ Generated fallback folder_path_id for {file_name}: {folder_path_id}")

        if not file_name or not file_link:
            print(f"⚠️ Missing file_name or file_link: {file}")
            continue
        site_id = settings.SP_SITE_IDS.get(sharepoint_site)
        if not site_id:
            print(f"❌ SITE_ID not found for '{sharepoint_site}'")
            continue
        if not file_id:
            print(f"❌ Missing file ID for {file_name}")
            continue
        download_url = metadata.get("@microsoft.graph.downloadUrl")
        file_size = metadata.get("file_size")
        modified_by = metadata.get("modified_by")
        file_type = metadata.get("file_type")
        # Convert file_size, modified_by, and file_type to strings
        file_type = os.path.splitext(file_name)[1].lower().lstrip(".") if file_name else None
        file_size = human_readable_size(metadata.get("file_size"))
        modified_by = str(metadata.get("modified_by")) if metadata.get("modified_by") is not None else None
        try:
            async with conn._pool.acquire() as connection:
                row = await connection.fetchrow("""
                    SELECT last_modified FROM sharepoint_data
                    WHERE file_name = $1 AND file_link = $2
                    ORDER BY last_modified DESC LIMIT 1;
                """, file_name, file_link)
                if row and row['last_modified'] >= modified_dt:
                    print(f"⏩ Skipping {file_name} (no changes)")
                    file_path = None
                    continue
            file_path = await download_file(file_name, file_id, site_id, download_url, access_token)
            # Add file existence and size check before processing
            if not file_path or not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
                print(f"⚠️ {file_name} could not be downloaded or is empty. Saving folder and file name only.")
                embedding_input = f"Folder Path: {folder_path}\nFile Name: {file_name}".strip()
                embedding = get_embedding(embedding_input)
                embedding_str = '[' + ','.join(map(str, embedding)) + ']'
                async with conn._pool.acquire() as connection:
                    try:
                        await connection.execute("""
                            INSERT INTO sharepoint_data (
                                sharepoint_site, file_name, file_id, file_link, last_modified, content, vector_embedding,
                                folder_path, folder_path_id, file_size, modified_by, file_type, data_source
                            )
                            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                            ON CONFLICT (file_name, file_link)
                            DO UPDATE SET
                                sharepoint_site = EXCLUDED.sharepoint_site,
                                file_id = EXCLUDED.file_id,
                                last_modified = EXCLUDED.last_modified,
                                content = EXCLUDED.content,
                                vector_embedding = EXCLUDED.vector_embedding,
                                folder_path = EXCLUDED.folder_path,
                                folder_path_id = EXCLUDED.folder_path_id,
                                file_size = EXCLUDED.file_size,
                                modified_by = EXCLUDED.modified_by,
                                file_type = EXCLUDED.file_type,
                                data_source = EXCLUDED.data_source;
                        """, sharepoint_site, file_name, file_id, file_link, modified_dt, "", embedding_str, folder_path, folder_path_id, file_size, modified_by, file_type, "sharepoint")
                    except Exception as e:
                        print(f"❌ Error inserting fallback file: {e}")
                continue
            
            # Handle different file types for text extraction
            if file_name.lower().endswith(".pdf"):
                # PDF format supported
                text = extract_text_from_pdf(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            elif file_name.lower().endswith(".docx"):
                text = extract_text_from_docx(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            elif file_name.lower().endswith(".xlsx"):
                text = extract_text_from_xlsx(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            elif file_name.lower().endswith(".txt"):
                text = extract_text_from_txt(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            elif file_name.lower().endswith(".csv"):
                text = extract_text_from_csv(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            elif file_name.lower().endswith(".xlsb") or file_name.lower().endswith(".xlsm"):
                text = extract_text_from_xlsb_xlsm(file_path)
                preprocessed_text = preprocess_text(text)
                chunks = simple_split_text(preprocessed_text)
            else:
                print(f"⚠️ Unsupported file format: {file_name}")
                continue


            if not chunks:
                # If no chunks, assume the file contains only images
                embedding_input = f"Folder Path: {folder_path}\nFile Name: {file_name}".strip()
                embedding = get_embedding(embedding_input)
                embedding_str = '[' + ','.join(map(str, embedding)) + ']'
                # Insert folder path and file name into the database
                async with conn._pool.acquire() as connection:
                    try:
                        await connection.execute("""
                            INSERT INTO sharepoint_data (
                                sharepoint_site, file_name, file_id, file_link, last_modified, content, vector_embedding,
                                folder_path, folder_path_id, file_size, modified_by, file_type, data_source
                            )
                            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13);
                        """, sharepoint_site, file_name, file_id, file_link, modified_dt, "", embedding_str, folder_path, folder_path_id, file_size, modified_by, file_type, "sharepoint")
                    except Exception as e:
                        print(f"❌ Error inserting image-only file: {e}")
                continue

            # Before processing chunks, ensure folder_path_id is set
            if not folder_path_id:
                folder_path_id = generate_folder_path_id()
            # Insert chunks using Database connection pool
            async with conn._pool.acquire() as connection:
                for chunk in chunks:
                    time.sleep(3)
                    if chunk.strip():
                        try:
                            # Combine file name and chunk for embedding
                            combined_text = f"File Name: {file_name}\nContent: {chunk}"
                            # Generate embedding for the combined text
                            embedding = get_embedding(combined_text)
                            embedding_str = '[' + ','.join(map(str, embedding)) + ']'
                            # Store the chunk and embedding in the database
                            await connection.execute("""
                                INSERT INTO sharepoint_data (
                                    sharepoint_site, file_name, file_id, file_link, last_modified, content, vector_embedding,
                                    folder_path, folder_path_id, file_size, modified_by, file_type, data_source
                                )
                                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                                ON CONFLICT (file_name, file_link)
                                DO UPDATE SET
                                    sharepoint_site = EXCLUDED.sharepoint_site,
                                    file_id = EXCLUDED.file_id,
                                    last_modified = EXCLUDED.last_modified,
                                    content = EXCLUDED.content,
                                    vector_embedding = EXCLUDED.vector_embedding,
                                    folder_path = EXCLUDED.folder_path,
                                    folder_path_id = EXCLUDED.folder_path_id,
                                    file_size = EXCLUDED.file_size,
                                    modified_by = EXCLUDED.modified_by,
                                    file_type = EXCLUDED.file_type,
                                    data_source = EXCLUDED.data_source;
                            """, sharepoint_site, file_name, file_id, file_link, modified_dt, chunk, embedding_str, folder_path, folder_path_id, file_size, modified_by, file_type, "sharepoint")
                        except Exception as e:
                            print(f"❌ Embedding error: {e}")
            print(f"✅ {file_name} processed.")
        except Exception as e:
            print(f"❌ Error processing {file_name}: {e}")
        finally:
            if file_path and os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except Exception as e:
                    print(f"❌ Could not delete file: {e}")
            time.sleep(1.5)

    # Do NOT close the database connection pool here; let the app manage its lifecycle
    # await conn._pool.close()
    cleanup_downloads_after_processing()
    print("\n🚀 All files processed!")

def extract_folder_path_from_link(file_link):
    """Extracts and decodes the folder path from the file link."""
    try:
        # Extract the path after the SharePoint site URL
        path_parts = file_link.split("/sites/")[1].split("/")
        # Remove the file name from the path
        folder_path = "/".join(path_parts[1:-1])  # Skip the site name and file name
        # Decode the URL-encoded folder path
        decoded_folder_path = unquote(folder_path)
        return decoded_folder_path
    except Exception as e:
        print(f"❌ Error extracting folder path from file link: {e}")
        return ""


async def extract_folder_path_from_metadata(metadata, access_token):
    try:
        file_link = metadata.get("@microsoft.graph.downloadUrl")
        if not file_link:
            print("❌ File link not found in metadata.")
            return None, None
        if not access_token:
            print("❌ Missing access token.")
            return None, None
        encoded = base64.b64encode(file_link.encode()).decode().rstrip('=')
        encoded = encoded.replace('/', '_').replace('+', '-')
        url = f"https://graph.microsoft.com/v1.0/shares/u!{encoded}/driveItem"
        headers = {"Authorization": f"Bearer {access_token}"}
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    data = await response.json()
                    parent_reference = data.get("parentReference", {}).get("path")
                    drive_id = data.get("parentReference", {}).get("driveId")
                    if not parent_reference or not drive_id:
                        print("⚠️ Parent reference or driveId not found in metadata.")
                        return None, None
                    decoded_folder_path = unquote(parent_reference.split(":/")[-1])
                    path_parts = decoded_folder_path.split("/")
                    libraries = await get_document_libraries(access_token)
                    library = next((lib for lib in libraries if lib["id"] == drive_id), None)
                    if not library:
                        print(f"⚠️ Library with driveId '{drive_id}' not found in document libraries.")
                        return None, None
                    library_name = library["name"]
                    parent_folder = path_parts[0] if len(path_parts) > 1 else ""
                    folder_path = "/".join(path_parts[1:])
                    full_folder_path = f"{library_name}/{parent_folder}/{folder_path}" if folder_path else f"{library_name}/{parent_folder}"
                    return full_folder_path, library_name
                else:
                    print(f"❌ Graph API failed: {response.status} - {await response.text()}")
                    return None, None
    except Exception as e:
        print(f"❌ Error extracting folder path from metadata: {e}")
        return None, None

async def get_document_libraries(access_token):
    if not access_token:
        print("❌ Failed to retrieve access token for libraries.")
        return []
    headers = {"Authorization": f"Bearer {access_token}"}
    url = f"https://graph.microsoft.com/v1.0/sites/{settings.SP_SITE_ID_FINANCE}/drives"
    async with aiohttp.ClientSession() as session:
        async with session.get(url, headers=headers, timeout=30) as response:
            response.raise_for_status()
            data = await response.json()
            return [
                {"id": d.get("id"), "name": d.get("name"), "webUrl": d.get("webUrl")}
                for d in data.get("value", []) if d.get("driveType") == "documentLibrary"
            ]

# data = [{
#     "file_name": "Beeline_Supplier_Payment_Pune - Feb-21.xlsx",
#     "file_link": "https://priglobal.sharepoint.com/sites/Finance/_layouts/15/Doc.aspx?sourcedoc=%7B6C5553E1-1505-4E7D-8048-1877D8A9CAE4%7D&file=Beeline_Supplier_Payment_Pune%20-%20Feb-21.xlsx&action=default&mobileredirect=true",
#     "sharepoint_site": "Finance"
# }]
# response = asyncio.run(process_files_from_api(data))
# print(response)
