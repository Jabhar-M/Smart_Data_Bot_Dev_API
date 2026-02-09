import requests
import csv
import time
import json
import logging
import traceback
from datetime import datetime, timedelta
from app.db.client import Database as pg_client
from app.core.config import settings

# === CONFIGURATION ===
tenant_id = settings.SP_TENANT_ID
client_id = settings.SP_CLIENT_ID
client_secret = settings.SP_CLIENT_SECRET
content_type = 'Audit.SharePoint'  # Audit log content type for SharePoint

SITE_URLS = {
    "HumanResources": settings.SP_SITE_IDS.get("HumanResources"),
    "Finance": settings.SP_SITE_IDS.get("Finance"),
    "Sales": settings.SP_SITE_IDS.get("Sales")
}


# Accepted file access operation types
FILE_ACCESS_OPS = {'FileAccessed', 'FileViewed'}

# === LOGGING SETUP ===
logging.basicConfig(
    level=logging.WARNING,  # Change to WARNING to suppress INFO logs
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler()  # Console output only
    ]
)

# === DATABASE OPERATIONS ===
def parse_sharepoint_timestamp(timestamp_str):
    """Parse SharePoint timestamp string to datetime object."""
    try:
        # SharePoint timestamps are in format: '2025-07-25T20:01:26'
        # Remove any timezone info and parse as UTC
        if timestamp_str:
            # Remove 'Z' if present and parse
            clean_timestamp = timestamp_str.rstrip('Z')
            return datetime.fromisoformat(clean_timestamp)
        return None
    except Exception as e:
        logging.error(f"Error parsing timestamp '{timestamp_str}': {e}")
        return None

async def insert_access_data_to_db(access_data):
    conn = pg_client
    await conn.init()
    async with conn._pool.acquire() as connection:
        for file_name, info in access_data.items():
            existing_file = await connection.fetchrow("""
                SELECT id FROM sharepoint_data WHERE file_name = $1 LIMIT 1
            """, file_name)
            if existing_file:
                last_viewed_dt = parse_sharepoint_timestamp(info['last_viewed'])
                await connection.execute("""
                    UPDATE sharepoint_data 
                    SET view_count = $1, last_viewed = $2, last_accessed_user = $3
                    WHERE file_name = $4
                """, info['view_count'], last_viewed_dt, info['last_accessed_user'], file_name)
            # No print or logging here
            # Skipped files are ignored silently
    # Only output success statement
    print("Database update completed successfully.")

# === AUTHENTICATION ===
def get_access_token():
    url = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
    data = {
        'client_id': client_id,
        'client_secret': client_secret,
        'grant_type': 'client_credentials',
        'scope': 'https://manage.office.com/.default'
    }
    try:
        r = requests.post(url, headers=headers, data=data)
        r.raise_for_status()
        token = r.json()['access_token']
        logging.info("Obtained access token successfully.")
        return token
    except Exception as e:
        logging.critical(f"Failed to get access token: {e}\n{traceback.format_exc()}")
        raise

# === SUBSCRIPTION MANAGEMENT ===
def list_subscriptions(token):
    url = f"https://manage.office.com/api/v1.0/{tenant_id}/activity/feed/subscriptions/list"
    headers = {'Authorization': f'Bearer {token}'}
    r = requests.get(url, headers=headers)
    r.raise_for_status()
    subs = [s['contentType'] for s in r.json()]
    logging.info(f"Current active subscriptions: {subs}")
    return subs

def start_subscription(token, retries=5, delay=10):
    try:
        existing = list_subscriptions(token)
        if content_type in existing:
            logging.info(f"Subscription already active for {content_type}")
            return
    except Exception as e:
        logging.error(f"Error listing subscriptions: {e}\n{traceback.format_exc()}")

    url = f"https://manage.office.com/api/v1.0/{tenant_id}/activity/feed/subscriptions/start"
    headers = {'Authorization': f'Bearer {token}'}
    data = {'contentType': content_type}

    for attempt in range(retries):
        try:
            r = requests.post(url, headers=headers, json=data)
            if r.status_code in [200, 201, 202, 409]:  # 409 = Already subscribed
                logging.info(f"Subscription started or already active for {content_type}")
                return
            else:
                logging.warning(f"Subscription attempt {attempt + 1} failed: {r.status_code} - {r.text}")
        except Exception as e:
            logging.error(f"Exception during subscription attempt {attempt + 1}: {e}\n{traceback.format_exc()}")
        time.sleep(delay)
    raise Exception(f"Failed to start subscription for {content_type} after {retries} attempts.")

# === FETCH CONTENT URIS ===
def get_content_uris(token, start_time, end_time):
    url = f"https://manage.office.com/api/v1.0/{tenant_id}/activity/feed/subscriptions/content"
    params = {
        'contentType': content_type,
        'startTime': start_time.isoformat() + 'Z',
        'endTime': end_time.isoformat() + 'Z'
    }
    headers = {'Authorization': f'Bearer {token}'}
    try:
        r = requests.get(url, headers=headers, params=params)
        r.raise_for_status()
        uris = r.json()
        # logging.info(f"Fetched {len(uris)} content URIs for {start_time.date()} to {end_time.date()}")
        return uris
    except requests.HTTPError as http_err:
        logging.error(f"HTTP error fetching content URIs: {http_err}\nResponse: {r.text}")
        raise
    except Exception as e:
        logging.error(f"Error fetching content URIs: {e}\n{traceback.format_exc()}")
        raise

# === FETCH LOG DATA WITH RETRIES & RATE LIMIT HANDLING ===
def fetch_logs(content_uris, token):
    logs = []
    headers = {'Authorization': f'Bearer {token}'}
    for item in content_uris:
        url = item['contentUri']
        success = False
        for attempt in range(5):
            try:
                r = requests.get(url, headers=headers)
                r.raise_for_status()
                logs.extend(r.json())
                # logging.info(f"Successfully fetched logs from {url}")  # <-- Remove or comment out this line
                success = True
                break
            except requests.exceptions.HTTPError as http_err:
                if r.status_code == 429:
                    retry_after = int(r.headers.get("Retry-After", "30"))
                    logging.warning(f"Rate limited; retrying after {retry_after} seconds.")
                    time.sleep(retry_after)
                elif 500 <= r.status_code < 600:
                    logging.warning(f"Server error {r.status_code} on {url}, retry {attempt + 1}/5.")
                    time.sleep(5 * (attempt + 1))
                else:
                    logging.error(f"HTTP error fetching logs from {url}: {http_err}\nResponse: {r.text}")
                    break
            except requests.exceptions.RequestException as req_err:
                logging.error(f"Request error on {url}: {req_err}")
                time.sleep(5)
            except Exception as e:
                logging.error(f"Unexpected error fetching logs from {url}: {e}\n{traceback.format_exc()}")
        if not success:
            logging.error(f"Failed to fetch {url} after 5 attempts.")
    return logs

# === PARSE FILE ACCESSED EVENTS (ONLY FOR TRACKED FILES) ===
def parse_file_accessed(logs):
    access_counts = {}
    allowed_exts = {'.pdf', '.xls', '.xlsx', '.xlsm', '.xlsb', '.ppt', '.pptx', '.doc', '.docx'}
    for log in logs:
        try:
            op = log.get('Operation')
            if op not in FILE_ACCESS_OPS:
                continue
            site_url = log.get('SiteUrl')
            if not site_url or not site_url.startswith(HumanResources_site_url):
                continue

            file_link = log.get('ObjectId')
            file_name = file_link.split('/')[-1] if file_link else None
            if not file_name:
                continue
            # Only include allowed file types
            if not any(file_name.lower().endswith(ext) for ext in allowed_exts):
                continue

            timestamp = log.get('CreationTime')
            user_id = log.get('UserId', 'Unknown')

            # Track access count and last accessed details
            if file_name not in access_counts:
                access_counts[file_name] = {
                    'view_count': 0,
                    'last_viewed': timestamp,
                    'last_accessed_user': user_id
                }
            access_counts[file_name]['view_count'] += 1
            # Update last viewed/user if this event is newer
            if timestamp > access_counts[file_name]['last_viewed']:
                access_counts[file_name]['last_viewed'] = timestamp
                access_counts[file_name]['last_accessed_user'] = user_id

        except Exception as e:
            logging.error(f"Error parsing log entry: {e}\n{traceback.format_exc()}")

    logging.info(f"Parsed {len(access_counts)} files with access logs.")
    for file_name, info in access_counts.items():
        logging.info(f"File: {file_name}, View Count: {info['view_count']}, Last Viewed: {info['last_viewed']}, Last Accessed User: {info['last_accessed_user']}")
    return access_counts

# === MAIN EXECUTION ===
if __name__ == '__main__':
    import sys

    try:
        token = get_access_token()
        start_subscription(token)

        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=7)

        all_content_uris = []
        window_start = start_time
        while window_start < end_time:
            window_end = min(window_start + timedelta(days=1), end_time)
            try:
                content_uris = get_content_uris(token, window_start, window_end)
                all_content_uris.extend(content_uris)
            except Exception:
                pass
            window_start = window_end

        if all_content_uris:
            logs = fetch_logs(all_content_uris, token)
            access_data = parse_file_accessed(logs)
            import asyncio
            asyncio.run(insert_access_data_to_db(access_data))
            print("SharePoint Audit Log Retrieval Completed Successfully.")
        else:
            print("No audit log content URIs found for the specified date range.")

    except Exception:
        print("Fatal error during audit log retrieval.")

async def trigger_site_audit_log_update(site_name: str):
    site_url = SITE_URLS.get(site_name)
    if not site_url:
        return {"error": f"Unknown site: {site_name}"}
    global HumanResources_site_url
    HumanResources_site_url = site_url  # Dynamically set for this run

    try:
        token = get_access_token()
        start_subscription(token)
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(days=7)
        all_content_uris = []
        window_start = start_time
        while window_start < end_time:
            window_end = min(window_start + timedelta(days=1), end_time)
            content_uris = get_content_uris(token, window_start, window_end)
            all_content_uris.extend(content_uris)
            window_start = window_end

        if all_content_uris:
            logs = fetch_logs(all_content_uris, token)
            access_data = parse_file_accessed(logs)
            # Only process files with non-zero view_count
            filtered_access_data = {k: v for k, v in access_data.items() if v['view_count'] > 0}
            await insert_access_data_to_db(filtered_access_data)
            return {
                "total_uris": len(all_content_uris),
                "total_logs": len(logs),
                "total_files": len(filtered_access_data)
            }
        else:
            return {"total_uris": 0, "total_logs": 0, "total_files": 0}
    except Exception as e:
        return {"error": str(e)}
