import re

COMMENT_RE = re.compile(r'--.*?(\n|$)|/\*.*?\*/', re.DOTALL)
BLACKLIST_RE = re.compile(r'\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|commit|rollback)\b')

def is_read_only_sql(query: str) -> bool:
    """
    Fast validation if a SQL query is read-only (SELECT, WITH).
    """
    q = COMMENT_RE.sub('', query).lstrip(" (\t\r\n").lower()
    if not (q.startswith("select") or q.startswith("with")):
        return False
    return not BLACKLIST_RE.search(q)
