#!/usr/bin/env python3
import base64
import io
import json
import mimetypes
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime

BASE_DIR = "/etc/OPENAI"
ENV_PATH = os.path.join(BASE_DIR, ".env")
DB_PATH = os.path.join(BASE_DIR, "data.db")
LOCK_PATH = os.path.join(BASE_DIR, ".lock")

USER_AGENT = "OpenAIBot/1.0"
TIMEOUT_CHAT = 25
TIMEOUT_STRICT = 35
TIMEOUT_IMAGE = 70
TIMEOUT_DOWNLOAD = 30

OR_PAGE_SIZE = 6
OR_CACHE_TTL = 600
OR_REFRESH_COOLDOWN = 60
CHAT_HISTORY_LIMIT = 8
MAX_HISTORY_KEEP = 30
MAX_SAVED_REPLY = 60000
MAX_DOCX_XML_BYTES = 5 * 1024 * 1024

_LOCK_HANDLE = None
_GEMINI_TEXT_CACHE = None
_GEMINI_IMAGE_CACHE = None
_BOT_ID = None
_BOT_USERNAME = ""
_LAST_USER_TS = {}
_LAST_OR_REFRESH_TS = 0

CHAT_MODES = {
    "umum": "Umum",
    "teknis": "Koding & Teknis",
    "penulis": "Penulis & Ringkas",
    "kustom": "Kustom",
}

CHAT_ENGINES = {
    "auto": "Auto (Cepat)",
    "gemini": "Gemini",
    "groq": "Groq",
    "openrouter": "OpenRouter",
}

RESERVED_OR_FILTERS = {"all", "vision", "img", "free"}

VENDOR_LABELS = {
    "openrouter": "Auto",
    "nvidia": "NVIDIA",
    "meta-llama": "Meta",
    "google": "Google",
    "qwen": "Qwen",
    "deepseek": "DeepSeek",
    "mistralai": "Mistral",
    "microsoft": "Microsoft",
    "z-ai": "Z.AI",
    "moonshotai": "Moonshot",
    "nousresearch": "Nous",
    "cognitivecomputations": "Dolphin",
    "huggingfaceh4": "HF",
    "allenai": "AllenAI",
    "tngtech": "TNG",
    "arcee-ai": "Arcee",
    "liquid": "Liquid",
    "stepfun": "StepFun",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "x-ai": "xAI",
    "xiaomi": "Xiaomi",
    "cohere": "Cohere",
    "bytedance": "ByteDance",
    "baidu": "Baidu",
    "tencent": "Tencent",
    "minimax": "MiniMax",
    "black-forest-labs": "FLUX",
    "recraft-ai": "Recraft",
}

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml",
    ".log", ".ini", ".conf", ".cfg", ".env", ".sh", ".bash", ".zsh",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css",
    ".sql", ".php", ".go", ".rs", ".c", ".cpp", ".h", ".hpp",
    ".java", ".kt", ".toml", ".properties", ".srt", ".vtt", ".lua",
    ".rb", ".pl", ".r", ".dockerfile", ".gitignore",
}

CODE_LANG_EXT = {
    "python": "py", "py": "py",
    "bash": "sh", "sh": "sh", "shell": "sh", "zsh": "sh",
    "javascript": "js", "js": "js",
    "typescript": "ts", "ts": "ts",
    "html": "html", "css": "css",
    "json": "json", "csv": "csv",
    "sql": "sql", "xml": "xml",
    "yaml": "yml", "yml": "yml",
    "ini": "ini", "toml": "toml",
    "markdown": "md", "md": "md",
    "php": "php", "go": "go", "rust": "rs",
    "c": "c", "cpp": "cpp", "java": "java",
    "lua": "lua",
}

# ================= MENU UTAMA (BERSIH) =================
MAIN_REPLY_KB = {
    "keyboard": [
        [{"text": "💬 Mode & Engine"}, {"text": "🧩 Model OR"}],
        [{"text": "🎨 Buat Gambar"}, {"text": "📄 Buat File"}],
        [{"text": "🧹 Reset Chat"}, {"text": "ℹ️ Status"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

BUTTON_MAP = {
    "💬 Mode & Engine": ("/mode", ""),
    "🧩 Model OR": ("/or", ""),
    "🎨 Buat Gambar": ("/gambar", ""),
    "📄 Buat File": ("/file", ""),
    "🧹 Reset Chat": ("/reset", ""),
    "ℹ️ Status": ("/status", ""),
}


def log(msg):
    sys.stderr.write(f"[openai-bot] {msg}\n")
    sys.stderr.flush()


def load_env(path=ENV_PATH):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.getenv("OPENAI_BOT_TOKEN", "").strip()
ADMIN_ID_RAW = os.getenv("OPENAI_ADMIN_ID", "").strip()
ADMIN_ID = int(ADMIN_ID_RAW) if ADMIN_ID_RAW.isdigit() else None

PUBLIC_DEFAULT = os.getenv("OPENAI_PUBLIC", "1").strip() != "0"
ALLOW_GROUPS = os.getenv("OPENAI_ALLOW_GROUPS", "1").strip() != "0"
RATE_LIMIT_SEC = max(0, int(os.getenv("OPENAI_RATE_LIMIT_SEC", "2") or 2))
DAILY_QUOTA = max(0, int(os.getenv("OPENAI_DAILY_QUOTA", "0") or 0))
MAX_FILE_MB = max(1, min(10, int(os.getenv("OPENAI_MAX_FILE_MB", "4") or 4)))
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_TEXT_CHARS = max(2000, int(os.getenv("OPENAI_MAX_TEXT_CHARS", "24000") or 24000))

GEMINI_API_KEY = os.getenv("OPENAI_GEMINI_KEY", "").strip()
GEMINI_MODEL = os.getenv("OPENAI_GEMINI_MODEL", "auto").strip()
GEMINI_IMAGE_MODEL = os.getenv("OPENAI_GEMINI_IMAGE_MODEL", "auto").strip()

GROQ_API_KEY = os.getenv("OPENAI_GROQ_KEY", "").strip()
GROQ_MODEL = os.getenv("OPENAI_GROQ_MODEL", "openai/gpt-oss-20b").strip()

OPENROUTER_API_KEY = os.getenv("OPENAI_OPENROUTER_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("OPENAI_OPENROUTER_MODEL", "openrouter/free").strip()
OPENROUTER_IMAGE_MODEL = os.getenv("OPENAI_OR_IMAGE_MODEL", "auto").strip()

CUSTOM_IMG_URL = os.getenv("OPENAI_IMG_API_URL", "").strip()
CUSTOM_IMG_KEY = os.getenv("OPENAI_IMG_API_KEY", "").strip()
CUSTOM_IMG_MODEL = os.getenv("OPENAI_IMG_MODEL", "").strip()


# ================= UTILITAS =================
def is_admin(user_id):
    return ADMIN_ID is not None and user_id == ADMIN_ID


def reply_kb_for(chat_type):
    return MAIN_REPLY_KB if chat_type == "private" else None


def provider_configured(key):
    if key == "gemini":
        return bool(GEMINI_API_KEY and GEMINI_MODEL and "ISI_" not in GEMINI_MODEL)
    if key == "groq":
        return bool(GROQ_API_KEY and GROQ_MODEL)
    if key == "openrouter":
        return bool(OPENROUTER_API_KEY and OPENROUTER_MODEL)
    return True


def active_providers():
    items = []
    if provider_configured("gemini"):
        items.append("Gemini")
    if provider_configured("groq"):
        items.append("Groq")
    if provider_configured("openrouter"):
        items.append("OpenRouter")
    return items


def format_ctx(ctx_len):
    try:
        n = int(ctx_len or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n >= 1000000:
        return f"{n / 1000000:.1f}".replace(".0", "") + "M"
    if n >= 1000:
        return f"{int(round(n / 1000.0))}K"
    return str(n)


def format_vendor_label(vendor):
    low = str(vendor or "").lower().strip()
    if low in VENDOR_LABELS:
        return VENDOR_LABELS[low]
    base = low.split("-")[0][:10]
    return base.capitalize() if base else "Lain"


def short_or_label(model_id, ctx_len=0, active=False, is_free=True, img_in=False, img_out=False):
    prefix = "• " if active else ""
    if model_id == "openrouter/free":
        return f"{prefix}⚡ Auto Free (Acak)"
    icons = ""
    if img_out:
        icons += "🎨"
    elif img_in:
        icons += "👁"
    base = model_id.split("/", 1)[1] if "/" in model_id else model_id
    base = re.sub(r":free$", "", base, flags=re.I)
    ctx = format_ctx(ctx_len)
    tag = "" if is_free else " [Rp]"
    ctx_part = f" ({ctx})" if ctx else ""
    suffix = f"{ctx_part}{tag}"
    lead = f"{prefix}{icons}"
    max_base = max(10, 34 - len(lead) - len(suffix))
    if len(base) > max_base:
        base = base[: max_base - 1].rstrip("-_.") + "…"
    return f"{lead}{base}{suffix}"


def clean_filename(raw_name, fallback="hasil.txt"):
    name = os.path.basename(str(raw_name or "").strip())
    name = re.sub(r"[^a-zA-Z0-9._-]", "_", name).strip("._")
    if not name:
        return fallback
    if "." not in name:
        name = f"{name}.txt"
    return name[:64]


def guess_mime(filename, default="application/octet-stream"):
    mime, _ = mimetypes.guess_type(filename)
    if mime:
        return mime
    ext = os.path.splitext(filename.lower())[1]
    if ext in TEXT_EXTENSIONS:
        return "text/plain"
    if ext == ".ogg":
        return "audio/ogg"
    if ext == ".webp":
        return "image/webp"
    return default


def strip_thinking(text):
    return re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S | re.I).strip()


def clean_chat_output(text):
    t = strip_thinking(text)
    parts = re.split(r"(```.*?```)", t, flags=re.S)
    out = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
        else:
            p = re.sub(r"^#{1,6}\s+", "", part, flags=re.M)
            p = p.replace("**", "")
            p = re.sub(r"\n{3,}", "\n\n", p)
            out.append(p)
    return "".join(out).strip()


def strip_outer_code_fence(text):
    s = strip_thinking(text).strip()
    m = re.match(r"^```[a-zA-Z0-9_+-]*\r?\n(.*?)\r?\n```\s*$", s, flags=re.S)
    if m:
        return m.group(1)
    return s


def extract_largest_code_block(text):
    blocks = re.findall(r"```([a-zA-Z0-9_+-]*)\r?\n(.*?)```", str(text or ""), flags=re.S)
    if not blocks:
        return None, None
    lang, code = max(blocks, key=lambda b: len(b[1]))
    code = code.strip("\r\n")
    if len(code) < 20:
        return None, None
    ext = CODE_LANG_EXT.get(lang.lower().strip(), "txt")
    return f"kode.{ext}", code


def friendly_ai_error(exc):
    s = str(exc or "").strip()
    low = s.lower()
    if "http 429" in low:
        return "Limit/kuota sementara habis (HTTP 429). Tunggu sebentar atau ganti model."
    if "http 402" in low:
        return "Model ini butuh saldo/kredit (HTTP 402). Pilih model gratis."
    if "http 404" in low:
        return "Model tidak tersedia / sudah berubah (HTTP 404). Coba Refresh daftar model."
    if "http 401" in low or "http 403" in low:
        return "Akses API ditolak / kuota tidak aktif (cek konfigurasi API)."
    if "timed out" in low or "timeout" in low:
        return "Waktu tunggu habis (timeout). Server AI sedang lambat."
    if any(w in low for w in ("image input", "multimodal", "does not support images", "vision", "no endpoints found that support")):
        return "Model yang dipilih tidak mendukung input gambar/file ini. Ganti ke Gemini atau model 👁 Vision."
    return s[:260]


def parse_data_uri(uri):
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", str(uri or "").strip(), flags=re.S)
    if not m:
        return None, None
    mime = m.group(1).lower()
    b64_data = re.sub(r"\s+", "", m.group(2))
    return mime, base64.b64decode(b64_data)


def acquire_lock():
    global _LOCK_HANDLE
    try:
        import fcntl
    except ImportError:
        return True
    os.makedirs(BASE_DIR, exist_ok=True)
    fh = open(LOCK_PATH, "a+", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    _LOCK_HANDLE = fh
    return True


def require_bot_config():
    if not BOT_TOKEN or "ISI_" in BOT_TOKEN:
        raise RuntimeError("OPENAI_BOT_TOKEN di /etc/OPENAI/.env belum diisi.")


# ================= DATABASE (MULTI-USER ISOLATED) =================
def init_db():
    os.makedirs(BASE_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            total_msgs INTEGER NOT NULL DEFAULT 0,
            today_date TEXT,
            today_msgs INTEGER NOT NULL DEFAULT 0,
            banned INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_settings (
            chat_id INTEGER PRIMARY KEY,
            chat_mode TEXT NOT NULL DEFAULT 'umum',
            chat_engine TEXT NOT NULL DEFAULT 'auto',
            or_model TEXT NOT NULL DEFAULT '',
            custom_prompt TEXT NOT NULL DEFAULT '',
            last_prompt TEXT NOT NULL DEFAULT '',
            last_reply TEXT NOT NULL DEFAULT '',
            last_photo_id TEXT NOT NULL DEFAULT '',
            last_photo_mime TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_hist_chat ON chat_history(chat_id, id DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS or_models (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            model_id TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            vendor TEXT NOT NULL,
            vendor_key TEXT NOT NULL,
            ctx_len INTEGER NOT NULL DEFAULT 0,
            is_free INTEGER NOT NULL DEFAULT 1,
            img_in INTEGER NOT NULL DEFAULT 0,
            img_out INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()
    return conn


def get_meta(conn, key, default=""):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()


def is_public_enabled(conn):
    val = get_meta(conn, "public_mode", "")
    if val in ("0", "1"):
        return val == "1"
    return PUBLIC_DEFAULT


def get_chat_settings(conn, chat_id):
    row = conn.execute(
        "SELECT chat_mode, chat_engine, or_model, custom_prompt, last_prompt, "
        "last_reply, last_photo_id, last_photo_mime FROM chat_settings WHERE chat_id = ?",
        (chat_id,),
    ).fetchone()
    if not row:
        return {
            "chat_mode": "umum",
            "chat_engine": "auto",
            "or_model": OPENROUTER_MODEL or "openrouter/free",
            "custom_prompt": "",
            "last_prompt": "",
            "last_reply": "",
            "last_photo_id": "",
            "last_photo_mime": "",
        }
    mode = row[0] if row[0] in CHAT_MODES else "umum"
    eng = row[1] if row[1] in CHAT_ENGINES else "auto"
    or_m = row[2].strip() or (OPENROUTER_MODEL or "openrouter/free")
    return {
        "chat_mode": mode,
        "chat_engine": eng,
        "or_model": or_m,
        "custom_prompt": row[3] or "",
        "last_prompt": row[4] or "",
        "last_reply": row[5] or "",
        "last_photo_id": row[6] or "",
        "last_photo_mime": row[7] or "image/jpeg",
    }


def update_chat_settings(conn, chat_id, **kwargs):
    if not kwargs:
        return
    conn.execute(
        "INSERT OR IGNORE INTO chat_settings (chat_id, updated_at) VALUES (?, ?)",
        (chat_id, int(time.time())),
    )
    allowed = {
        "chat_mode", "chat_engine", "or_model", "custom_prompt",
        "last_prompt", "last_reply", "last_photo_id", "last_photo_mime",
    }
    sets = []
    params = []
    for k, v in kwargs.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            params.append(v)
    if sets:
        sets.append("updated_at = ?")
        params.append(int(time.time()))
        params.append(chat_id)
        conn.execute(
            f"UPDATE chat_settings SET {', '.join(sets)} WHERE chat_id = ?",
            tuple(params),
        )
        conn.commit()


def add_chat_message(conn, chat_id, role, content):
    conn.execute(
        "INSERT INTO chat_history (chat_id, role, content, created_at) VALUES (?, ?, ?, ?)",
        (chat_id, role, content[:8000], datetime.now().isoformat(timespec="seconds")),
    )
    conn.execute(
        "DELETE FROM chat_history WHERE chat_id = ? AND id NOT IN ("
        "SELECT id FROM chat_history WHERE chat_id = ? ORDER BY id DESC LIMIT ?)",
        (chat_id, chat_id, MAX_HISTORY_KEEP),
    )
    conn.commit()


def get_chat_history(conn, chat_id, limit=CHAT_HISTORY_LIMIT):
    rows = conn.execute(
        "SELECT role, content FROM chat_history WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, limit),
    ).fetchall()
    return [{"role": r[0], "content": r[1]} for r in reversed(rows)]


def clear_chat_history(conn, chat_id):
    cur = conn.execute("DELETE FROM chat_history WHERE chat_id = ?", (chat_id,))
    update_chat_settings(conn, chat_id, last_reply="", last_prompt="")
    conn.commit()
    return cur.rowcount


def register_user_and_check(conn, sender, chat_id, consume_quota=False):
    user_id = sender.get("id")
    if not user_id or sender.get("is_bot"):
        return False, ""
    username = (sender.get("username") or "")[:64]
    first_name = (sender.get("first_name") or "")[:64]
    now_iso = datetime.now().isoformat(timespec="seconds")
    today = now_iso[:10]

    row = conn.execute(
        "SELECT banned, today_date, today_msgs FROM users WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (user_id, username, first_name, first_seen, last_seen, "
            "total_msgs, today_date, today_msgs, banned) VALUES (?, ?, ?, ?, ?, 0, ?, 0, 0)",
            (user_id, username, first_name, now_iso, now_iso, today),
        )
        conn.commit()
        banned, t_date, t_msgs = 0, today, 0
    else:
        banned, t_date, t_msgs = row[0], row[1] or "", int(row[2] or 0)
        if t_date != today:
            t_msgs = 0
        conn.execute(
            "UPDATE users SET username = ?, first_name = ?, last_seen = ?, today_date = ?, "
            "today_msgs = ? WHERE user_id = ?",
            (username, first_name, now_iso, today, t_msgs, user_id),
        )
        conn.commit()

    if not is_admin(user_id):
        if banned:
            return False, ""
        if not is_public_enabled(conn):
            return False, "Maaf, bot AI sedang dalam mode privat."
        if consume_quota:
            now_ts = time.time()
            last_ts = _LAST_USER_TS.get(user_id, 0)
            if RATE_LIMIT_SEC > 0 and now_ts - last_ts < RATE_LIMIT_SEC:
                wait_s = max(1, int(round(RATE_LIMIT_SEC - (now_ts - last_ts))))
                return False, f"Tunggu {wait_s} detik sebelum mengirim permintaan berikutnya."
            if DAILY_QUOTA > 0 and t_msgs >= DAILY_QUOTA:
                return False, f"Batas harian ({DAILY_QUOTA} pesan) sudah tercapai. Coba lagi besok."
            _LAST_USER_TS[user_id] = now_ts

    if consume_quota:
        conn.execute(
            "UPDATE users SET total_msgs = total_msgs + 1, today_date = ?, "
            "today_msgs = CASE WHEN today_date = ? THEN today_msgs + 1 ELSE 1 END "
            "WHERE user_id = ?",
            (today, today, user_id),
        )
        conn.commit()

    return True, ""


# ================= HTTP & MULTIPART =================
def http_get_json(url, headers=None, timeout=20):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:220]
        raise RuntimeError(f"HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")


def http_get_bytes(url, max_bytes=MAX_FILE_BYTES, timeout=TIMEOUT_DOWNLOAD):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            chunks = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise RuntimeError(f"Ukuran file melebihi batas {MAX_FILE_MB} MB.")
                chunks.append(chunk)
            return b"".join(chunks)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} saat mengunduh file")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Gagal mengunduh file: {e.reason}")


def http_post_json(url, payload, headers, timeout=TIMEOUT_CHAT, mask_url=False):
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:240]
        if mask_url:
            desc = ""
            try:
                desc = json.loads(body).get("description", "")[:140]
            except Exception:
                pass
            raise RuntimeError(f"HTTP {e.code}: {desc}" if desc else f"HTTP {e.code}")
        raise RuntimeError(f"HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")


def tg_post_multipart(endpoint, fields, file_field, filename, content_type, file_bytes, timeout=60):
    boundary = f"----OpenAIBot{uuid.uuid4().hex}"
    parts = []
    for name, value in fields.items():
        if value is None or value == "":
            continue
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        parts.append(str(value).encode("utf-8"))
        parts.append(b"\r\n")

    safe_name = re.sub(r'["\\\r\n]', "_", filename)
    parts.append(f"--{boundary}\r\n".encode("utf-8"))
    parts.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'.encode("utf-8")
    )
    parts.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    parts.append(file_bytes)
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))

    body = b"".join(parts)
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{endpoint}"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(body)),
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")[:220]
        desc = ""
        try:
            desc = json.loads(raw).get("description", "")[:140]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {desc}" if desc else f"HTTP {e.code}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")
    if not res.get("ok"):
        raise RuntimeError(f"Telegram API: {res.get('description', 'gagal')}")
    return res


# ================= KATALOG LIVE OPENROUTER =================
def is_zero_price(val):
    if val is None or val == "":
        return False
    try:
        return float(val) == 0.0
    except (TypeError, ValueError):
        return False


def refresh_openrouter_models(conn, force=False, requester_id=None):
    global _LAST_OR_REFRESH_TS
    if force and not is_admin(requester_id) and (time.time() - _LAST_OR_REFRESH_TS < OR_REFRESH_COOLDOWN):
        return None
    headers = {}
    if OPENROUTER_API_KEY:
        headers["Authorization"] = f"Bearer {OPENROUTER_API_KEY}"
    res = http_get_json("https://openrouter.ai/api/v1/models", headers=headers, timeout=25)
    raw_list = res.get("data") or []
    now_ts = int(time.time())
    _LAST_OR_REFRESH_TS = now_ts

    vendor_keys = {}
    used_keys = set(RESERVED_OR_FILTERS)

    def get_vkey(vendor_name):
        vl = vendor_name.lower().strip() or "other"
        if vl in vendor_keys:
            return vendor_keys[vl]
        base = re.sub(r"[^a-z0-9]", "", vl)[:10] or "other"
        cand = base if base not in used_keys else f"{base[:8]}v"
        idx = 2
        while cand in used_keys:
            cand = f"{base[:8]}{idx}"
            idx += 1
        vendor_keys[vl] = cand
        used_keys.add(cand)
        return cand

    seen_ids = set()
    parsed_rows = []
    for item in raw_list:
        mid = str(item.get("id") or "").strip()
        if not mid or mid in seen_ids or mid == "openrouter/free":
            continue
        arch = item.get("architecture") or {}
        in_mods = [str(x).lower() for x in (arch.get("input_modalities") or [])]
        out_mods = [str(x).lower() for x in (arch.get("output_modalities") or [])]
        has_text_out = (not out_mods) or ("text" in out_mods)
        img_out = 1 if ("image" in out_mods) else 0
        img_in = 1 if ("image" in in_mods) else 0
        if not has_text_out and not img_out:
            continue

        pricing = item.get("pricing") or {}
        price_img_ok = (pricing.get("image") in (None, "")) or is_zero_price(pricing.get("image"))
        is_free = 1 if (
            mid.endswith(":free")
            or (
                is_zero_price(pricing.get("prompt"))
                and is_zero_price(pricing.get("completion"))
                and price_img_ok
            )
        ) else 0
        vendor = mid.split("/", 1)[0] if "/" in mid else "other"
        vkey = get_vkey(vendor)
        name = str(item.get("name") or mid).strip()[:120]
        try:
            ctx_len = int(item.get("context_length") or 0)
        except (TypeError, ValueError):
            ctx_len = 0
        seen_ids.add(mid)
        parsed_rows.append((mid, name, vendor, vkey, ctx_len, is_free, img_in, img_out, now_ts))

    parsed_rows.sort(key=lambda r: (-r[5], -r[6], r[2].lower(), -r[4], r[0].lower()))

    conn.execute("DELETE FROM or_models")
    conn.execute(
        "INSERT INTO or_models (model_id, name, vendor, vendor_key, ctx_len, is_free, img_in, img_out, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("openrouter/free", "Auto Free (Acak)", "openrouter", "openrouter", 0, 1, 0, 0, now_ts),
    )
    if parsed_rows:
        conn.executemany(
            "INSERT INTO or_models (model_id, name, vendor, vendor_key, ctx_len, is_free, img_in, img_out, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            parsed_rows,
        )
    conn.commit()
    set_meta(conn, "or_models_ts", now_ts)
    free_count = sum(1 for r in parsed_rows if r[5] == 1)
    log(f"OpenRouter catalog refreshed: {free_count} gratis, {len(parsed_rows)} total")
    return free_count


def ensure_or_models(conn, force_refresh=False, requester_id=None):
    last_ts = int(get_meta(conn, "or_models_ts", "0") or 0)
    total = conn.execute(
        "SELECT COUNT(*) FROM or_models WHERE model_id != 'openrouter/free'"
    ).fetchone()[0]
    if force_refresh or total == 0 or (time.time() - last_ts > OR_CACHE_TTL):
        refresh_openrouter_models(conn, force=force_refresh, requester_id=requester_id)


def get_or_vendors(conn, limit=6):
    return conn.execute(
        "SELECT vendor_key, vendor, COUNT(*) AS cnt "
        "FROM or_models "
        "WHERE is_free = 1 AND model_id != 'openrouter/free' "
        "GROUP BY vendor_key, vendor "
        "ORDER BY cnt DESC, vendor ASC LIMIT ?",
        (limit,),
    ).fetchall()


def find_or_model_info(conn, model_id):
    row = conn.execute(
        "SELECT model_id, is_free, img_in, img_out FROM or_models WHERE model_id = ?",
        (model_id,),
    ).fetchone()
    if not row:
        return None
    return {"model_id": row[0], "is_free": bool(row[1]), "img_in": bool(row[2]), "img_out": bool(row[3])}


def build_or_picker_view(conn, chat_id, flt="all", page=1, force_refresh=False, requester_id=None):
    if not provider_configured("openrouter"):
        return (
            "MODEL OPENROUTER\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "OpenRouter belum diaktifkan oleh admin.",
            {"inline_keyboard": [[{"text": "◀ Kembali", "callback_data": "cb:menu"}]]},
        )

    fetch_err = ""
    try:
        ensure_or_models(conn, force_refresh=force_refresh, requester_id=requester_id)
    except Exception as exc:
        fetch_err = friendly_ai_error(exc)
        log(f"Gagal ambil katalog OpenRouter: {exc}")

    cfg = get_chat_settings(conn, chat_id)
    active_or = cfg["or_model"]
    vendors = get_or_vendors(conn, limit=6)

    if flt == "all":
        where_sql = "WHERE is_free = 1 AND model_id != 'openrouter/free'"
        params = ()
        f_label = "Semua Gratis"
    elif flt == "vision":
        free_vis = conn.execute(
            "SELECT COUNT(*) FROM or_models WHERE is_free = 1 AND img_in = 1"
        ).fetchone()[0]
        if free_vis > 0:
            where_sql = "WHERE is_free = 1 AND img_in = 1 AND model_id != 'openrouter/free'"
            f_label = "👁 Vision Gratis"
        else:
            where_sql = "WHERE img_in = 1 AND model_id != 'openrouter/free'"
            f_label = "👁 Vision ([Rp] berbayar)"
        params = ()
    elif flt == "img":
        free_img = conn.execute(
            "SELECT COUNT(*) FROM or_models WHERE is_free = 1 AND img_out = 1"
        ).fetchone()[0]
        if free_img > 0:
            where_sql = "WHERE is_free = 1 AND img_out = 1 AND model_id != 'openrouter/free'"
            f_label = "🎨 Gambar Gratis"
        else:
            where_sql = "WHERE img_out = 1 AND model_id != 'openrouter/free'"
            f_label = "🎨 Gambar ([Rp] butuh saldo)"
        params = ()
    else:
        exists_v = conn.execute(
            "SELECT vendor FROM or_models WHERE is_free = 1 AND vendor_key = ? LIMIT 1",
            (flt,),
        ).fetchone()
        if not exists_v:
            flt = "all"
            where_sql = "WHERE is_free = 1 AND model_id != 'openrouter/free'"
            params = ()
            f_label = "Semua Gratis"
        else:
            where_sql = "WHERE is_free = 1 AND model_id != 'openrouter/free' AND vendor_key = ?"
            params = (flt,)
            f_label = format_vendor_label(exists_v[0])

    filtered_total = conn.execute(
        f"SELECT COUNT(*) FROM or_models {where_sql}", params
    ).fetchone()[0]
    total_pages = max(1, (filtered_total + OR_PAGE_SIZE - 1) // OR_PAGE_SIZE)
    page = max(1, min(int(page or 1), total_pages))
    offset = (page - 1) * OR_PAGE_SIZE

    rows = conn.execute(
        f"SELECT id, model_id, ctx_len, is_free, img_in, img_out FROM or_models {where_sql} "
        f"ORDER BY is_free DESC, vendor ASC, ctx_len DESC, model_id ASC LIMIT ? OFFSET ?",
        (*params, OR_PAGE_SIZE, offset),
    ).fetchall()

    ts = int(get_meta(conn, "or_models_ts", "0") or 0)
    ts_label = datetime.fromtimestamp(ts).strftime("%d-%m %H:%M WIB") if ts else "-"
    active_disp = "openrouter/free (Acak)" if active_or == "openrouter/free" else active_or

    lines = [
        "KATALOG MODEL OPENROUTER",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"Aktif  : {active_disp}",
        f"Filter : {f_label} | Hal {page}/{total_pages} ({filtered_total} model)",
        f"Update : {ts_label}",
    ]
    if fetch_err:
        lines.append(f"Catatan: Gagal update live ({fetch_err})")
    if filtered_total == 0:
        lines.append("")
        lines.append("Belum ada model di kategori ini. Tekan 🔄 Refresh.")
    else:
        lines.append("")
        lines.append("👁 = bisa baca gambar | 🎨 = bisa buat gambar")
        lines.append("Cari bebas: /or <kata> (contoh: /or nvidia)")

    kb_rows = [
        [
            {"text": "• Semua" if flt == "all" else "Semua", "callback_data": "cb:or:all:1"},
            {"text": "• 👁 Vision" if flt == "vision" else "👁 Vision", "callback_data": "cb:or:vision:1"},
            {"text": "• 🎨 Gambar" if flt == "img" else "🎨 Gambar", "callback_data": "cb:or:img:1"},
        ]
    ]

    v_buttons = [
        {
            "text": f"• {format_vendor_label(vname)}" if flt == vk else format_vendor_label(vname),
            "callback_data": f"cb:or:{vk}:1",
        }
        for vk, vname, _ in vendors
    ]
    for i in range(0, len(v_buttons), 3):
        kb_rows.append(v_buttons[i : i + 3])

    if flt == "all" and page == 1:
        kb_rows.append(
            [
                {
                    "text": short_or_label("openrouter/free", active=(active_or == "openrouter/free")),
                    "callback_data": "cb:orsetfree",
                }
            ]
        )

    for row_id, mid, ctx_len, is_free, img_in, img_out in rows:
        kb_rows.append(
            [
                {
                    "text": short_or_label(
                        mid,
                        ctx_len,
                        active=(mid == active_or),
                        is_free=bool(is_free),
                        img_in=bool(img_in),
                        img_out=bool(img_out),
                    ),
                    "callback_data": f"cb:orset:{row_id}",
                }
            ]
        )

    if total_pages > 1:
        prev_btn = (
            {"text": "◀ Prev", "callback_data": f"cb:or:{flt}:{page - 1}"}
            if page > 1
            else {"text": "·", "callback_data": "cb:noop"}
        )
        next_btn = (
            {"text": "Next ▶", "callback_data": f"cb:or:{flt}:{page + 1}"}
            if page < total_pages
            else {"text": "·", "callback_data": "cb:noop"}
        )
        kb_rows.append([prev_btn, {"text": f"{page}/{total_pages}", "callback_data": "cb:noop"}, next_btn])

    kb_rows.append(
        [
            {"text": "🔄 Refresh", "callback_data": f"cb:orref:{flt}"},
            {"text": "◀ Kembali", "callback_data": "cb:menu"},
        ]
    )
    return "\n".join(lines), {"inline_keyboard": kb_rows}


# ================= UI KEYBOARDS =================
def chat_menu_kb(cfg):
    m = cfg["chat_mode"]
    e = cfg["chat_engine"]
    return {
        "inline_keyboard": [
            [
                {"text": "• 💬 Umum" if m == "umum" else "💬 Umum", "callback_data": "cb:mode:umum"},
                {"text": "• 💻 Teknis" if m == "teknis" else "💻 Teknis", "callback_data": "cb:mode:teknis"},
                {"text": "• ✍️ Penulis" if m == "penulis" else "✍️ Penulis", "callback_data": "cb:mode:penulis"},
            ],
            [
                {"text": "• ⚡ Auto" if e == "auto" else "⚡ Auto", "callback_data": "cb:eng:auto"},
                {"text": "• 🔵 Gemini" if e == "gemini" else "🔵 Gemini", "callback_data": "cb:eng:gemini"},
            ],
            [
                {"text": "• 🟠 Groq" if e == "groq" else "🟠 Groq", "callback_data": "cb:eng:groq"},
                {"text": "• 🟣 OpenRouter" if e == "openrouter" else "🟣 OpenRouter", "callback_data": "cb:eng:openrouter"},
            ],
            [
                {"text": "🧩 Pilih Model OpenRouter", "callback_data": "cb:or:all:1"},
            ],
            [
                {"text": "📥 Export Chat", "callback_data": "cb:expchat"},
                {"text": "🧹 Reset Chat", "callback_data": "cb:resetchat"},
            ],
        ]
    }


def reply_action_kb(has_code=False):
    row = [{"text": "📄 Simpan .txt", "callback_data": "cb:savefile"}]
    if has_code:
        row.insert(0, {"text": "💾 Simpan Kode", "callback_data": "cb:savecode"})
    return {"inline_keyboard": [row]}


def error_action_kb(engine, media_mode=False):
    rows = [
        [
            {"text": "🔁 Coba Lagi", "callback_data": "cb:retry"},
            {"text": "⚙️ Pengaturan", "callback_data": "cb:menu"},
        ]
    ]
    if media_mode:
        btns = []
        if provider_configured("gemini"):
            btns.append({"text": "🔵 Pakai Gemini", "callback_data": "cb:sw:gemini"})
        if provider_configured("openrouter"):
            btns.append({"text": "👁 Model Vision OR", "callback_data": "cb:or:vision:1"})
        if btns:
            rows.append(btns)
    elif engine == "openrouter":
        rows.append([{"text": "🧩 Ganti Model OpenRouter", "callback_data": "cb:or:all:1"}])
    else:
        rows.append([{"text": "⚡ Pindah ke Auto", "callback_data": "cb:sw:auto"}])
    return {"inline_keyboard": rows}


def build_chat_menu_text(conn, chat_id):
    cfg = get_chat_settings(conn, chat_id)
    provs = active_providers()
    lock_note = " (Terkunci)" if cfg["chat_engine"] != "auto" else " (Cadangan Otomatis)"
    or_disp = "openrouter/free (Acak)" if cfg["or_model"] == "openrouter/free" else cfg["or_model"]
    mode_lbl = CHAT_MODES.get(cfg["chat_mode"], "Umum")
    if cfg["chat_mode"] == "kustom" and cfg["custom_prompt"]:
        mode_lbl += f" ({cfg['custom_prompt'][:32]}…)" if len(cfg["custom_prompt"]) > 32 else f" ({cfg['custom_prompt']})"
    return (
        "PENGATURAN AI\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Persona     : {mode_lbl}\n"
        f"Engine      : {CHAT_ENGINES[cfg['chat_engine']]}{lock_note}\n"
        f"Model OR    : {or_disp}\n"
        f"API Aktif   : {', '.join(provs) if provs else 'BELUM ADA'}\n\n"
        "• Engine terkunci hanya memakai AI pilihanmu\n"
        "  (tidak pindah diam-diam saat error/limit).\n"
        "• Bisa langsung kirim foto, file kode/teks,\n"
        "  .docx, PDF, atau voice note untuk diproses AI."
    )


# ================= AI PROVIDERS (TEKS, VISION, FILE, GAMBAR) =================
def resolve_gemini_text_model():
    global _GEMINI_TEXT_CACHE
    if GEMINI_MODEL and GEMINI_MODEL.lower() != "auto":
        return GEMINI_MODEL
    if _GEMINI_TEXT_CACHE:
        return _GEMINI_TEXT_CACHE

    res = http_get_json(
        "https://generativelanguage.googleapis.com/v1beta/models",
        {"x-goog-api-key": GEMINI_API_KEY},
        timeout=15,
    )
    skip_words = (
        "embedding", "aqa", "imagen", "veo", "tts", "audio",
        "image", "live", "native-audio", "robotics",
        "computer-use", "deep-research", "banana", "transcribe",
    )
    candidates = []
    for m in (res.get("models") or []):
        if "generateContent" not in (m.get("supportedGenerationMethods") or []):
            continue
        name = m.get("name", "")
        if name.startswith("models/"):
            name = name.split("/", 1)[1]
        low = name.lower()
        if "gemini" not in low or any(w in low for w in skip_words):
            continue
        vm = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
        ver = float(vm.group(1)) if vm else 0.0
        is_flash = 1 if "flash" in low else 0
        is_lite = 1 if "lite" in low else 0
        is_stable = 0 if any(x in low for x in ("exp", "preview")) else 1
        candidates.append(((is_flash, is_stable, 1 - is_lite, ver), name))

    if not candidates:
        raise RuntimeError("tidak ada model Gemini teks yang aktif")
    candidates.sort(key=lambda item: item[0], reverse=True)
    _GEMINI_TEXT_CACHE = candidates[0][1]
    log(f"Auto-pilih Gemini text: {_GEMINI_TEXT_CACHE}")
    return _GEMINI_TEXT_CACHE


def resolve_gemini_image_models():
    global _GEMINI_IMAGE_CACHE
    if GEMINI_IMAGE_MODEL and GEMINI_IMAGE_MODEL.lower() != "auto":
        return [GEMINI_IMAGE_MODEL]
    if _GEMINI_IMAGE_CACHE:
        return _GEMINI_IMAGE_CACHE

    res = http_get_json(
        "https://generativelanguage.googleapis.com/v1beta/models",
        {"x-goog-api-key": GEMINI_API_KEY},
        timeout=15,
    )
    found = []
    for m in (res.get("models") or []):
        methods = m.get("supportedGenerationMethods") or []
        name = m.get("name", "")
        if name.startswith("models/"):
            name = name.split("/", 1)[1]
        low = name.lower()
        if "generateContent" in methods and ("image" in low or "banana" in low) and "gemini" in low:
            found.append((1 if "flash" in low else 0, 0 if "preview" in low or "exp" in low else 1, name))
        elif "predict" in methods and low.startswith("imagen"):
            found.append((0, 1, name))
    found.sort(reverse=True)
    models = [x[2] for x in found[:4]]
    if models:
        _GEMINI_IMAGE_CACHE = models
        log(f"Auto-pilih Gemini image: {models}")
    return models


def call_gemini_chat(messages, system_prompt, temperature=0.7, timeout=TIMEOUT_CHAT, extra_media=None):
    global _GEMINI_TEXT_CACHE
    if not provider_configured("gemini"):
        raise RuntimeError("Gemini belum dikonfigurasi")
    model_name = resolve_gemini_text_model()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"

    contents = []
    for idx, m in enumerate(messages):
        role = "model" if m["role"] == "assistant" else "user"
        parts = [{"text": m["content"]}]
        if extra_media and idx == len(messages) - 1 and role == "user":
            mime, b64_data = extra_media
            parts.insert(0, {"inlineData": {"mimeType": mime, "data": b64_data}})
        contents.append({"role": role, "parts": parts})

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    try:
        res = http_post_json(url, payload, {"x-goog-api-key": GEMINI_API_KEY}, timeout=timeout)
    except RuntimeError as e:
        if "HTTP 404" in str(e) and GEMINI_MODEL.lower() == "auto":
            _GEMINI_TEXT_CACHE = None
        raise
    candidates = res.get("candidates") or []
    if not candidates:
        raise RuntimeError("respons kosong atau terblokir filter")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought", False))
    used_model = str(res.get("modelVersion") or model_name).strip()
    return strip_thinking(text), f"Gemini • {used_model}"


def call_openai_compat_chat(
    url, api_key, model, messages, system_prompt, temperature, label,
    timeout=TIMEOUT_CHAT, extra_image=None
):
    if not api_key or not model:
        raise RuntimeError(f"{label} belum dikonfigurasi")

    def build_msgs(include_system=True):
        out = []
        if include_system and system_prompt:
            out.append({"role": "system", "content": system_prompt})
        for idx, m in enumerate(messages):
            content = m["content"]
            if extra_image and idx == len(messages) - 1 and m["role"] == "user":
                mime, b64_data = extra_image
                content = [
                    {"type": "text", "text": str(content)},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_data}"}},
                ]
            elif not include_system and idx == 0 and system_prompt and m["role"] == "user":
                content = f"{system_prompt}\n\n{content}"
            out.append({"role": m["role"], "content": content})
        return out

    payload = {
        "model": model,
        "messages": build_msgs(True),
        "temperature": temperature,
    }
    try:
        res = http_post_json(url, payload, {"Authorization": f"Bearer {api_key}"}, timeout=timeout)
    except RuntimeError as e:
        low = str(e).lower()
        if "http 400" in low and ("developer instruction" in low or "system" in low):
            payload["messages"] = build_msgs(False)
            res = http_post_json(url, payload, {"Authorization": f"Bearer {api_key}"}, timeout=timeout)
        else:
            raise

    choices = res.get("choices") or []
    if not choices:
        raise RuntimeError("choices kosong")
    content = (choices[0].get("message") or {}).get("content") or ""
    if isinstance(content, list):
        content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
    actual_model = str(res.get("model") or model).strip()
    return strip_thinking(content), f"{label} • {actual_model}"


def pick_or_vision_model(conn):
    row = conn.execute(
        "SELECT model_id FROM or_models WHERE is_free = 1 AND img_in = 1 "
        "AND model_id != 'openrouter/free' ORDER BY ctx_len DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else ""


def call_ai_unified(
    conn, cfg, messages, system_prompt, temperature=0.7,
    media=None, require_native_media=False
):
    """
    media: tuple (mime, b64_data) or None
    require_native_media: True untuk PDF / Audio (butuh Gemini di API saat ini)
    """
    engine = cfg["chat_engine"]
    is_strict = engine in ("gemini", "groq", "openrouter")
    timeout = TIMEOUT_STRICT if is_strict else TIMEOUT_CHAT
    or_model = cfg["or_model"]

    if is_strict:
        order = [engine]
    elif media is not None:
        order = ["gemini"] if require_native_media else ["gemini", "openrouter"]
    else:
        order = ["groq", "gemini", "openrouter"]

    errors = []
    skipped = []
    for key in order:
        try:
            if key == "gemini":
                text, lbl = call_gemini_chat(
                    messages, system_prompt, temperature=temperature,
                    timeout=timeout, extra_media=media,
                )
            elif key == "groq":
                if require_native_media:
                    raise RuntimeError("Groq tidak mendukung PDF/audio langsung; gunakan Gemini.")
                text, lbl = call_openai_compat_chat(
                    "https://api.groq.com/openai/v1/chat/completions",
                    GROQ_API_KEY, GROQ_MODEL, messages, system_prompt,
                    temperature, "Groq", timeout=timeout, extra_image=media,
                )
            elif key == "openrouter":
                if require_native_media:
                    raise RuntimeError("Model ini tidak menerima PDF/audio mentah; gunakan Gemini.")
                target_or = or_model
                if not is_strict and media is not None:
                    info = find_or_model_info(conn, or_model)
                    if not info or not info["img_in"]:
                        vis = pick_or_vision_model(conn)
                        if vis:
                            target_or = vis
                        else:
                            raise RuntimeError("Tidak ada model Vision gratis di OpenRouter saat ini.")
                text, lbl = call_openai_compat_chat(
                    "https://openrouter.ai/api/v1/chat/completions",
                    OPENROUTER_API_KEY, target_or, messages, system_prompt,
                    temperature, "OpenRouter", timeout=timeout, extra_image=media,
                )
            else:
                continue

            if text:
                if skipped and not is_strict:
                    lbl = f"{lbl} (fallback dari {', '.join(skipped)})"
                return text, lbl
            err = "respons teks kosong"
            if is_strict:
                raise RuntimeError(err)
            errors.append(f"{CHAT_ENGINES[key]}: {err}")
            skipped.append(CHAT_ENGINES[key])
        except Exception as exc:
            log(f"Provider {key} gagal: {exc}")
            if is_strict:
                raise
            errors.append(f"{CHAT_ENGINES[key]}: {exc}")
            skipped.append(CHAT_ENGINES[key])

    raise RuntimeError(" | ".join(errors) if errors else "Tidak ada provider AI yang aktif.")


# ================= IMAGE GENERATION / EDIT =================
def generate_image_custom(prompt):
    if not (CUSTOM_IMG_URL and CUSTOM_IMG_KEY and CUSTOM_IMG_MODEL):
        return None
    payload = {
        "model": CUSTOM_IMG_MODEL,
        "prompt": prompt,
        "n": 1,
        "size": "1024x1024",
        "response_format": "b64_json",
    }
    res = http_post_json(
        CUSTOM_IMG_URL,
        payload,
        {"Authorization": f"Bearer {CUSTOM_IMG_KEY}"},
        timeout=TIMEOUT_IMAGE,
    )
    items = res.get("data") or []
    if not items:
        raise RuntimeError("API gambar kustom mengembalikan data kosong.")
    first = items[0]
    if first.get("b64_json"):
        return base64.b64decode(first["b64_json"]), "image/png", "", f"Custom • {CUSTOM_IMG_MODEL}"
    if first.get("url"):
        raw = http_get_bytes(first["url"], max_bytes=8 * 1024 * 1024, timeout=TIMEOUT_DOWNLOAD)
        return raw, "image/png", "", f"Custom • {CUSTOM_IMG_MODEL}"
    raise RuntimeError("Format output API gambar kustom tidak dikenali.")


def generate_image_gemini(prompt, input_media=None):
    if not provider_configured("gemini"):
        raise RuntimeError("Gemini belum dikonfigurasi.")
    models = resolve_gemini_image_models()
    if not models:
        raise RuntimeError("Tidak ditemukan model pembuat gambar di API Gemini akun ini.")
    last_err = ""
    for m in models:
        try:
            if m.lower().startswith("imagen"):
                if input_media is not None:
                    continue
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:predict"
                payload = {"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}}
                res = http_post_json(url, payload, {"x-goog-api-key": GEMINI_API_KEY}, timeout=TIMEOUT_IMAGE)
                preds = res.get("predictions") or []
                if preds and preds[0].get("bytesBase64Encoded"):
                    mime = preds[0].get("mimeType") or "image/png"
                    return base64.b64decode(preds[0]["bytesBase64Encoded"]), mime, "", f"Gemini • {m}"
                last_err = "Imagen tidak mengembalikan gambar."
            else:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
                parts = []
                if input_media is not None:
                    parts.append({"inlineData": {"mimeType": input_media[0], "data": input_media[1]}})
                parts.append({"text": prompt})
                payload = {
                    "contents": [{"role": "user", "parts": parts}],
                    "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
                }
                res = http_post_json(url, payload, {"x-goog-api-key": GEMINI_API_KEY}, timeout=TIMEOUT_IMAGE)
                cands = res.get("candidates") or []
                if not cands:
                    last_err = "respons kosong / diblokir filter."
                    continue
                out_parts = (cands[0].get("content") or {}).get("parts") or []
                caption_parts = []
                for p in out_parts:
                    if p.get("thought"):
                        continue
                    if p.get("text"):
                        caption_parts.append(p["text"])
                    inline = p.get("inlineData") or p.get("inline_data")
                    if inline and inline.get("data"):
                        mime = inline.get("mimeType") or inline.get("mime_type") or "image/png"
                        img_bytes = base64.b64decode(inline["data"])
                        return img_bytes, mime, " ".join(caption_parts).strip(), f"Gemini • {m}"
                last_err = "Model Gemini tidak menghasilkan data gambar."
        except Exception as exc:
            last_err = str(exc)
            log(f"Gemini image {m} gagal: {exc}")
    raise RuntimeError(last_err or "Gagal membuat gambar lewat Gemini.")


def generate_image_openrouter(conn, prompt, preferred_model="", input_media=None, allow_paid=False):
    if not provider_configured("openrouter"):
        raise RuntimeError("OpenRouter belum dikonfigurasi.")
    candidates = []
    if preferred_model and preferred_model.lower() != "auto":
        candidates.append(preferred_model)
    else:
        try:
            ensure_or_models(conn, force_refresh=False)
        except Exception:
            pass
        rows = conn.execute(
            "SELECT model_id, is_free FROM or_models WHERE img_out = 1 ORDER BY is_free DESC, id ASC LIMIT 5"
        ).fetchall()
        for mid, is_free in rows:
            if is_free or allow_paid:
                candidates.append(mid)

    if not candidates:
        raise RuntimeError(
            "Tidak ada model pembuat gambar gratis di OpenRouter saat ini. "
            "Cek tab /or → 🎨 Gambar atau isi OPENAI_IMG_API_* di .env."
        )

    last_err = ""
    for mid in candidates:
        try:
            if input_media is not None:
                mime, b64_data = input_media
                user_content = [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64_data}"}},
                ]
            else:
                user_content = prompt
            payload = {
                "model": mid,
                "messages": [{"role": "user", "content": user_content}],
                "modalities": ["image", "text"],
            }
            res = http_post_json(
                "https://openrouter.ai/api/v1/chat/completions",
                payload,
                {"Authorization": f"Bearer {OPENROUTER_API_KEY}"},
                timeout=TIMEOUT_IMAGE,
            )
            choices = res.get("choices") or []
            if not choices:
                last_err = "choices kosong"
                continue
            msg = choices[0].get("message") or {}
            txt = msg.get("content") or ""
            if isinstance(txt, list):
                txt = "".join(c.get("text", "") for c in txt if isinstance(c, dict))
            used_model = str(res.get("model") or mid).strip()

            images = msg.get("images") or []
            for img_item in images:
                url_val = ""
                if isinstance(img_item, dict):
                    url_val = (img_item.get("image_url") or {}).get("url") or img_item.get("url") or ""
                elif isinstance(img_item, str):
                    url_val = img_item
                if url_val.startswith("data:image/"):
                    mime, raw_bytes = parse_data_uri(url_val)
                    if raw_bytes:
                        return raw_bytes, mime, strip_thinking(txt), f"OpenRouter • {used_model}"
                elif url_val.startswith("http"):
                    raw_bytes = http_get_bytes(url_val, max_bytes=8 * 1024 * 1024, timeout=TIMEOUT_DOWNLOAD)
                    return raw_bytes, "image/png", strip_thinking(txt), f"OpenRouter • {used_model}"

            m_uri = re.search(r"(data:image/[a-zA-Z0-9.+-]+;base64,[A-Za-z0-9+/=\s]+)", str(txt))
            if m_uri:
                mime, raw_bytes = parse_data_uri(m_uri.group(1))
                if raw_bytes:
                    return raw_bytes, mime, "", f"OpenRouter • {used_model}"
            last_err = "Model tidak mengembalikan data gambar."
        except Exception as exc:
            last_err = str(exc)
            log(f"OpenRouter image {mid} gagal: {exc}")
    raise RuntimeError(last_err or "Gagal membuat gambar lewat OpenRouter.")


def generate_image_unified(conn, cfg, prompt, input_media=None):
    errors = []
    if CUSTOM_IMG_URL and CUSTOM_IMG_KEY and CUSTOM_IMG_MODEL and input_media is None:
        try:
            res = generate_image_custom(prompt)
            if res:
                return res
        except Exception as exc:
            errors.append(f"Custom: {friendly_ai_error(exc)}")

    or_info = find_or_model_info(conn, cfg["or_model"])
    if cfg["chat_engine"] == "openrouter" and or_info and or_info["img_out"]:
        try:
            return generate_image_openrouter(
                conn, prompt, preferred_model=cfg["or_model"],
                input_media=input_media, allow_paid=True,
            )
        except Exception as exc:
            raise RuntimeError(friendly_ai_error(exc))

    try:
        return generate_image_gemini(prompt, input_media=input_media)
    except Exception as exc:
        errors.append(f"Gemini: {friendly_ai_error(exc)}")

    if provider_configured("openrouter"):
        try:
            pref = OPENROUTER_IMAGE_MODEL if OPENROUTER_IMAGE_MODEL.lower() != "auto" else ""
            return generate_image_openrouter(
                conn, prompt, preferred_model=pref,
                input_media=input_media, allow_paid=bool(pref),
            )
        except Exception as exc:
            errors.append(f"OpenRouter: {friendly_ai_error(exc)}")

    raise RuntimeError("\n".join(errors) if errors else "Belum ada API pembuat gambar yang aktif.")


# ================= SYSTEM PROMPT =================
def describe_identity(cfg):
    e = cfg["chat_engine"]
    if e == "gemini":
        m = _GEMINI_TEXT_CACHE or GEMINI_MODEL
        return f"Gemini (model: {m})"
    if e == "groq":
        return f"Groq (model: {GROQ_MODEL})"
    if e == "openrouter":
        if cfg["or_model"] == "openrouter/free":
            return "OpenRouter Auto-Router (openrouter/free — model gratis bisa berubah tiap pesan; jangan menebak nama model tertentu)"
        return f"OpenRouter (model terkunci: {cfg['or_model']})"
    return "Mode Auto (Groq -> Gemini -> OpenRouter). Jawab sesuai konteks dan jangan mengarang nama model."


def build_system_prompt(cfg):
    mode = cfg["chat_mode"]
    if mode == "teknis":
        base = (
            "Kamu adalah asisten AI teknis, programmer, dan sysadmin yang tajam, praktis, dan akurat. "
            "Jawab langsung ke solusi dalam bahasa Indonesia. Taruh kode di dalam code block ```bahasa ... ``` yang bersih."
        )
    elif mode == "penulis":
        base = (
            "Kamu adalah editor, penulis, dan penerjemah profesional. "
            "Tulis dengan bahasa Indonesia yang natural, rapi, jelas, dan enak dibaca."
        )
    elif mode == "kustom" and cfg["custom_prompt"]:
        base = cfg["custom_prompt"]
    else:
        base = (
            "Kamu adalah asisten AI pribadi yang ramah, cerdas, cepat, dan jujur. "
            "Jawab langsung ke inti dalam bahasa Indonesia yang natural dan rapi. "
            "Hindari simbol markdown berlebihan seperti ** atau ### kecuali untuk kode."
        )
    return (
        f"{base}\n\n"
        f"Identitas teknis saat ini: {describe_identity(cfg)}. "
        "Jika pengguna menanyakan kamu AI/model apa, jawab jujur sesuai identitas di atas "
        "dan abaikan klaim identitas model lain pada riwayat sebelumnya."
    )


# ================= TELEGRAM API =================
def tg_get_me():
    global _BOT_ID, _BOT_USERNAME
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getMe"
    res = http_get_json(url, timeout=15)
    if not res.get("ok"):
        raise RuntimeError("Token Telegram tidak valid.")
    info = res.get("result") or {}
    _BOT_ID = info.get("id")
    _BOT_USERNAME = info.get("username") or ""


def tg_get_file_bytes(file_id):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getFile"
    res = http_post_json(url, {"file_id": file_id}, {}, timeout=15, mask_url=True)
    if not res.get("ok"):
        raise RuntimeError("Gagal mengambil info file dari Telegram.")
    info = res.get("result") or {}
    fsize = int(info.get("file_size") or 0)
    if fsize > MAX_FILE_BYTES:
        raise RuntimeError(f"Ukuran file terlalu besar (maks {MAX_FILE_MB} MB).")
    fpath = info.get("file_path") or ""
    if not fpath:
        raise RuntimeError("Path file Telegram kosong.")
    dl_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{fpath}"
    return http_get_bytes(dl_url, max_bytes=MAX_FILE_BYTES, timeout=TIMEOUT_DOWNLOAD), fpath


def tg_send_chat_action(chat_id, action="typing"):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendChatAction"
    try:
        http_post_json(url, {"chat_id": chat_id, "action": action}, {}, timeout=6, mask_url=True)
    except Exception:
        pass


def tg_send_placeholder(chat_id, text="⏳..."):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        res = http_post_json(
            url, {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            {}, timeout=10, mask_url=True,
        )
        if res.get("ok"):
            return (res.get("result") or {}).get("message_id")
    except Exception:
        pass
    return None


def tg_delete_message(chat_id, message_id):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/deleteMessage"
    try:
        http_post_json(url, {"chat_id": chat_id, "message_id": message_id}, {}, timeout=8, mask_url=True)
    except Exception:
        pass


def tg_send(chat_id, text, reply_markup=None, reply_to=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    limit = 3900
    pos = 0
    while pos < len(text):
        end = min(pos + limit, len(text))
        if end < len(text):
            nl = text.rfind("\n", pos, end)
            if nl > pos + 500:
                end = nl
        payload = {
            "chat_id": chat_id,
            "text": text[pos:end],
            "disable_web_page_preview": True,
        }
        if pos == 0 and reply_to:
            payload["reply_to_message_id"] = reply_to
        if end >= len(text) and reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = http_post_json(url, payload, {}, timeout=25, mask_url=True)
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API: {res.get('description', 'gagal')}")
        pos = end


def tg_edit_message(chat_id, message_id, text, reply_markup=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/editMessageText"
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text[:4096],
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        res = http_post_json(url, payload, {}, timeout=15, mask_url=True)
        return bool(res.get("ok"))
    except RuntimeError as exc:
        if "message is not modified" in str(exc).lower():
            return True
        return False


def tg_answer_callback(callback_id, text=""):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery"
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text[:180]
    try:
        http_post_json(url, payload, {}, timeout=10, mask_url=True)
    except Exception:
        pass


def tg_send_document(chat_id, filename, file_bytes, caption="", reply_markup=None, reply_to=None):
    fields = {"chat_id": chat_id}
    if caption:
        fields["caption"] = caption[:1024]
    if reply_markup is not None:
        fields["reply_markup"] = json.dumps(reply_markup)
    if reply_to:
        fields["reply_to_message_id"] = reply_to
    return tg_post_multipart(
        "sendDocument", fields, "document", filename, guess_mime(filename, "text/plain"), file_bytes
    )


def tg_send_photo(chat_id, img_bytes, mime="image/png", caption="", reply_to=None):
    ext = ".jpg" if "jpeg" in mime else (".webp" if "webp" in mime else ".png")
    fields = {"chat_id": chat_id}
    if caption:
        fields["caption"] = caption[:1024]
    if reply_to:
        fields["reply_to_message_id"] = reply_to
    try:
        return tg_post_multipart("sendPhoto", fields, "photo", f"ai_image{ext}", mime, img_bytes)
    except Exception as exc:
        log(f"sendPhoto gagal, coba sendDocument: {exc}")
        return tg_post_multipart("sendDocument", fields, "document", f"ai_image{ext}", mime, img_bytes)


def tg_get_updates(offset):
    params = urllib.parse.urlencode(
        {
            "timeout": 15,
            "offset": offset,
            "allowed_updates": json.dumps(["message", "callback_query"]),
        }
    )
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=22) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 409:
            raise RuntimeError("HTTP 409: token bentrok dengan bot lain yang sedang aktif")
        raise RuntimeError(f"Telegram HTTP {e.code}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Telegram network error: {e.reason}")
    if not data.get("ok"):
        raise RuntimeError(f"Telegram API: {data.get('description', 'error')}")
    return data


# ================= EKSTRAKSI FILE (.TXT, KODE, .DOCX) =================
def extract_docx_text(raw_bytes):
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise RuntimeError("File .docx tidak memiliki isi teks yang valid.")
        info = zf.getinfo("word/document.xml")
        if info.file_size > MAX_DOCX_XML_BYTES:
            raise RuntimeError("Isi dokumen .docx terlalu besar untuk diproses di router.")
        xml_data = zf.read("word/document.xml")
    root = ET.fromstring(xml_data)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for p in root.iter(f"{ns}p"):
        texts = [t.text for t in p.iter(f"{ns}t") if t.text]
        if texts:
            paragraphs.append("".join(texts))
    return "\n".join(paragraphs).strip()


def decode_text_bytes(raw_bytes):
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return raw_bytes.decode("latin-1", errors="replace")


# ================= HANDLER UTAMA AI =================
def deliver_ai_reply(conn, chat_id, chat_type, user_prompt, history_user_txt, reply_text, used_label, reply_to=None):
    add_chat_message(conn, chat_id, "user", history_user_txt)
    add_chat_message(conn, chat_id, "assistant", reply_text)
    update_chat_settings(
        conn,
        chat_id,
        last_reply=reply_text[:MAX_SAVED_REPLY],
    )

    footer = f"\n\n— {used_label}"
    full_msg = f"{reply_text}{footer}"
    _, code_content = extract_largest_code_block(reply_text)
    has_code = bool(code_content)

    if len(full_msg) <= 3850:
        tg_send(chat_id, full_msg, reply_markup=reply_action_kb(has_code), reply_to=reply_to)
    else:
        preview = reply_text[:700].rstrip() + "…\n\n(Jawaban panjang dikirim lengkap sebagai file .txt di bawah.)"
        tg_send(chat_id, f"{preview}{footer}", reply_to=reply_to)
        payload = f"{reply_text}\n\n— {used_label}\n".encode("utf-8")
        tg_send_document(
            chat_id,
            f"jawaban_ai_{datetime.now().strftime('%H%M%S')}.txt",
            payload,
            caption=f"Jawaban lengkap ({len(reply_text)} karakter) | {used_label}",
            reply_markup=reply_action_kb(has_code),
            reply_to=reply_to,
        )


def process_chat_request(
    conn, chat_id, chat_type, prompt_text, history_user_txt=None,
    media=None, require_native_media=False, reply_to=None,
):
    cfg = get_chat_settings(conn, chat_id)
    is_strict = cfg["chat_engine"] in ("gemini", "groq", "openrouter")
    update_chat_settings(conn, chat_id, last_prompt=prompt_text[:4000])

    hist_txt = history_user_txt if history_user_txt is not None else prompt_text
    history = get_chat_history(conn, chat_id, limit=CHAT_HISTORY_LIMIT)
    messages = history + [{"role": "user", "content": prompt_text}]
    system_prompt = build_system_prompt(cfg)

    tg_send_chat_action(chat_id, "typing")
    placeholder_id = tg_send_placeholder(chat_id, "⏳...")

    try:
        raw_reply, used_label = call_ai_unified(
            conn, cfg, messages, system_prompt,
            temperature=0.7, media=media, require_native_media=require_native_media,
        )
        reply = clean_chat_output(raw_reply)
        if not reply:
            raise RuntimeError("respons teks kosong")
    except Exception as exc:
        err_kb = error_action_kb(cfg["chat_engine"], media_mode=(media is not None))
        if is_strict:
            target = cfg["or_model"] if cfg["chat_engine"] == "openrouter" else (
                GROQ_MODEL if cfg["chat_engine"] == "groq" else (_GEMINI_TEXT_CACHE or GEMINI_MODEL)
            )
            err_txt = (
                f"❌ {CHAT_ENGINES[cfg['chat_engine']]} gagal menjawab.\n"
                f"Model   : {target}\n"
                f"Penyebab: {friendly_ai_error(exc)}\n\n"
                "Bot tidak pindah ke AI lain agar tetap konsisten."
            )
        else:
            err_txt = f"❌ Gagal memproses permintaan AI:\n{friendly_ai_error(exc)}"
        if placeholder_id and tg_edit_message(chat_id, placeholder_id, err_txt, reply_markup=err_kb):
            return
        if placeholder_id:
            tg_delete_message(chat_id, placeholder_id)
        tg_send(chat_id, err_txt, reply_markup=err_kb, reply_to=reply_to)
        return

    if placeholder_id:
        tg_delete_message(chat_id, placeholder_id)
    deliver_ai_reply(
        conn, chat_id, chat_type, prompt_text, hist_txt, reply, used_label, reply_to=reply_to
    )


def handle_image_generation(conn, chat_id, prompt, input_media=None, reply_to=None):
    prompt = prompt.strip()
    if not prompt:
        tg_send(
            chat_id,
            "Format buat gambar:\n/gambar <deskripsi gambar>\n\n"
            "Format edit gambar:\nBalas/kirim foto dengan caption /edit <instruksi perubahan>\n\n"
            "Catatan: Ketersediaan tergantung kuota gratis/saldo API Gemini atau OpenRouter.",
            reply_to=reply_to,
        )
        return
    cfg = get_chat_settings(conn, chat_id)
    tg_send_chat_action(chat_id, "upload_photo")
    placeholder_id = tg_send_placeholder(chat_id, "🎨 Membuat gambar...")
    try:
        img_bytes, mime, txt_caption, used_label = generate_image_unified(
            conn, cfg, prompt, input_media=input_media
        )
    except Exception as exc:
        err_txt = (
            "❌ Gagal membuat/mengedit gambar.\n"
            f"{friendly_ai_error(exc)}\n\n"
            "Info: Banyak model gambar di Gemini & OpenRouter membatasi kuota gratis "
            "atau membutuhkan saldo kredit aktif."
        )
        kb = {"inline_keyboard": [[{"text": "🎨 Cek Model Gambar OR", "callback_data": "cb:or:img:1"}]]}
        if placeholder_id and tg_edit_message(chat_id, placeholder_id, err_txt, reply_markup=kb):
            return
        if placeholder_id:
            tg_delete_message(chat_id, placeholder_id)
        tg_send(chat_id, err_txt, reply_markup=kb, reply_to=reply_to)
        return

    if placeholder_id:
        tg_delete_message(chat_id, placeholder_id)
    cap = f"{txt_caption[:700]}\n\n— {used_label}" if txt_caption else f"— {used_label}"
    tg_send_photo(chat_id, img_bytes, mime=mime, caption=cap.strip(), reply_to=reply_to)


def handle_file_generation(conn, chat_id, arg, reply_to=None):
    parts = arg.strip().split(None, 1)
    if len(parts) < 2:
        tg_send(
            chat_id,
            "Format buat file dari AI:\n/file <nama_file.ext> <instruksi>\n\n"
            "Contoh:\n"
            "/file catatan.txt ringkas cara kerja WiFi 6\n"
            "/file script.sh buat script backup folder ke tar.gz\n"
            "/file index.html landing page toko kopi modern\n"
            "/file data.csv 10 ide menu minuman dan harganya",
            reply_to=reply_to,
        )
        return

    filename = clean_filename(parts[0], "hasil.txt")
    instruction = parts[1].strip()
    cfg = get_chat_settings(conn, chat_id)

    sys_prompt = (
        f"Kamu adalah generator file '{filename}'. "
        "Keluarkan HANYA isi mentah file yang siap disimpan/dijalankan tanpa kalimat pembuka, "
        "tanpa kalimat penutup, dan tanpa pembungkus tanda ``` markdown."
    )
    user_msg = f"Buat isi lengkap untuk file bernama '{filename}' sesuai permintaan berikut:\n\n{instruction}"

    tg_send_chat_action(chat_id, "upload_document")
    placeholder_id = tg_send_placeholder(chat_id, f"📄 Membuat {filename}...")

    try:
        raw, used_label = call_ai_unified(
            conn, cfg, [{"role": "user", "content": user_msg}], sys_prompt, temperature=0.5
        )
        content = strip_outer_code_fence(raw)
        if not content:
            raise RuntimeError("AI mengembalikan isi file kosong.")
    except Exception as exc:
        err_txt = f"❌ Gagal membuat file {filename}:\n{friendly_ai_error(exc)}"
        if placeholder_id and tg_edit_message(chat_id, placeholder_id, err_txt):
            return
        if placeholder_id:
            tg_delete_message(chat_id, placeholder_id)
        tg_send(chat_id, err_txt, reply_to=reply_to)
        return

    if placeholder_id:
        tg_delete_message(chat_id, placeholder_id)
    file_bytes = content.encode("utf-8")
    size_kb = len(file_bytes) / 1024.0
    size_lbl = f"{size_kb:.1f} KB" if size_kb >= 1 else f"{len(file_bytes)} B"
    tg_send_document(
        chat_id,
        filename,
        file_bytes,
        caption=f"File siap pakai: {filename} ({size_lbl})\n— {used_label}",
        reply_to=reply_to,
    )


def handle_media_message(conn, msg):
    chat_id = msg["chat"]["id"]
    chat_type = msg["chat"]["type"]
    msg_id = msg.get("message_id")
    caption = (msg.get("caption") or "").strip()

    # 1) Foto atau Dokumen Gambar
    photo_list = msg.get("photo")
    doc = msg.get("document")
    voice = msg.get("voice")
    audio = msg.get("audio")

    if photo_list:
        chosen = None
        for p in reversed(photo_list):
            if int(p.get("file_size") or 0) <= MAX_FILE_BYTES:
                chosen = p
                break
        if not chosen:
            tg_send(chat_id, f"Foto terlalu besar (maks {MAX_FILE_MB} MB).", reply_to=msg_id)
            return
        try:
            raw_bytes, fpath = tg_get_file_bytes(chosen["file_id"])
            mime = guess_mime(fpath, "image/jpeg")
            if not mime.startswith("image/"):
                mime = "image/jpeg"
        except Exception as exc:
            tg_send(chat_id, f"Gagal mengunduh foto: {exc}", reply_to=msg_id)
            return
        update_chat_settings(conn, chat_id, last_photo_id=chosen["file_id"], last_photo_mime=mime)
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        if caption.lower().startswith(("/edit", "/gambar", "/img")):
            edit_prompt = caption.split(None, 1)[1].strip() if len(caption.split(None, 1)) > 1 else ""
            handle_image_generation(conn, chat_id, edit_prompt, input_media=(mime, b64), reply_to=msg_id)
            return
        prompt = caption or "Jelaskan isi gambar ini secara detail dan jelas dalam bahasa Indonesia."
        process_chat_request(
            conn, chat_id, chat_type, prompt,
            history_user_txt=f"[Pengguna mengirim gambar] {prompt}",
            media=(mime, b64), require_native_media=False, reply_to=msg_id,
        )
        return

    # 2) Voice note / Audio
    if voice or audio:
        media_obj = voice or audio
        if int(media_obj.get("file_size") or 0) > MAX_FILE_BYTES:
            tg_send(chat_id, f"Audio terlalu besar (maks {MAX_FILE_MB} MB).", reply_to=msg_id)
            return
        try:
            raw_bytes, fpath = tg_get_file_bytes(media_obj["file_id"])
            mime = media_obj.get("mime_type") or guess_mime(fpath, "audio/ogg")
        except Exception as exc:
            tg_send(chat_id, f"Gagal mengunduh audio: {exc}", reply_to=msg_id)
            return
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        prompt = caption or "Transkripkan isi audio ini dengan akurat lalu berikan ringkasan singkatnya dalam bahasa Indonesia."
        process_chat_request(
            conn, chat_id, chat_type, prompt,
            history_user_txt=f"[Pengguna mengirim audio] {prompt}",
            media=(mime, b64), require_native_media=True, reply_to=msg_id,
        )
        return

    # 3) Dokumen / File
    if doc:
        fname = doc.get("file_name") or "file"
        ext = os.path.splitext(fname.lower())[1]
        mime = (doc.get("mime_type") or guess_mime(fname)).lower()
        if int(doc.get("file_size") or 0) > MAX_FILE_BYTES:
            tg_send(chat_id, f"File terlalu besar (maks {MAX_FILE_MB} MB).", reply_to=msg_id)
            return
        try:
            raw_bytes, fpath = tg_get_file_bytes(doc["file_id"])
        except Exception as exc:
            tg_send(chat_id, f"Gagal mengunduh file: {exc}", reply_to=msg_id)
            return

        if mime.startswith("image/") or ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            if not mime.startswith("image/"):
                mime = guess_mime(fname, "image/png")
            update_chat_settings(conn, chat_id, last_photo_id=doc["file_id"], last_photo_mime=mime)
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            if caption.lower().startswith(("/edit", "/gambar", "/img")):
                edit_prompt = caption.split(None, 1)[1].strip() if len(caption.split(None, 1)) > 1 else ""
                handle_image_generation(conn, chat_id, edit_prompt, input_media=(mime, b64), reply_to=msg_id)
                return
            prompt = caption or f"Jelaskan isi gambar '{fname}' ini dalam bahasa Indonesia."
            process_chat_request(
                conn, chat_id, chat_type, prompt,
                history_user_txt=f"[Pengguna mengirim gambar {fname}] {prompt}",
                media=(mime, b64), require_native_media=False, reply_to=msg_id,
            )
            return

        if mime == "application/pdf" or ext == ".pdf":
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            prompt = caption or f"Baca dan ringkas isi dokumen PDF '{fname}' ini secara terstruktur dalam bahasa Indonesia."
            process_chat_request(
                conn, chat_id, chat_type, prompt,
                history_user_txt=f"[Pengguna mengirim PDF {fname}] {prompt}",
                media=("application/pdf", b64), require_native_media=True, reply_to=msg_id,
            )
            return

        if mime.startswith("audio/"):
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            prompt = caption or f"Transkripkan dan ringkas isi audio '{fname}' dalam bahasa Indonesia."
            process_chat_request(
                conn, chat_id, chat_type, prompt,
                history_user_txt=f"[Pengguna mengirim audio {fname}] {prompt}",
                media=(mime, b64), require_native_media=True, reply_to=msg_id,
            )
            return

        if ext == ".docx":
            try:
                text_body = extract_docx_text(raw_bytes)
            except Exception as exc:
                tg_send(chat_id, f"Gagal membaca .docx: {exc}", reply_to=msg_id)
                return
            if not text_body:
                tg_send(chat_id, "Dokumen .docx tidak berisi teks.", reply_to=msg_id)
                return
            truncated = len(text_body) > MAX_TEXT_CHARS
            excerpt = text_body[:MAX_TEXT_CHARS]
            note = f"\n[Catatan: teks dipotong ke {MAX_TEXT_CHARS} karakter pertama]" if truncated else ""
            ask = caption or "Ringkas isi dokumen ini secara jelas dan sebutkan poin pentingnya."
            full_prompt = f"Isi file '{fname}':\n---\n{excerpt}\n---{note}\n\nPermintaan: {ask}"
            process_chat_request(
                conn, chat_id, chat_type, full_prompt,
                history_user_txt=f"[File {fname}] {ask}", reply_to=msg_id,
            )
            return

        if ext in TEXT_EXTENSIONS or mime.startswith("text/") or mime in ("application/json", "application/xml"):
            text_body = decode_text_bytes(raw_bytes)
            truncated = len(text_body) > MAX_TEXT_CHARS
            excerpt = text_body[:MAX_TEXT_CHARS]
            note = f"\n[Catatan: isi file dipotong ke {MAX_TEXT_CHARS} karakter pertama]" if truncated else ""
            ask = caption or "Baca, analisis, dan jelaskan isi file ini secara jelas."
            full_prompt = f"Isi file '{fname}':\n```\n{excerpt}\n```{note}\n\nPermintaan: {ask}"
            process_chat_request(
                conn, chat_id, chat_type, full_prompt,
                history_user_txt=f"[File {fname}] {ask}", reply_to=msg_id,
            )
            return

        tg_send(
            chat_id,
            f"Format '{fname}' belum didukung langsung.\n"
            "Format yang bisa diproses:\n"
            "• Gambar (JPG/PNG/WEBP/GIF)\n"
            "• Teks & Kode (.txt, .md, .csv, .json, .py, .sh, .html, dll.)\n"
            "• Dokumen (.docx & .pdf)\n"
            "• Audio / Voice Note (.ogg, .mp3, .wav, .m4a)",
            reply_to=msg_id,
        )


def handle_export_chat(conn, chat_id, reply_to=None):
    rows = conn.execute(
        "SELECT role, content, created_at FROM chat_history WHERE chat_id = ? ORDER BY id ASC",
        (chat_id,),
    ).fetchall()
    if not rows:
        tg_send(chat_id, "Belum ada riwayat obrolan untuk diekspor.", reply_to=reply_to)
        return
    lines = [
        "RIWAYAT OBROLAN AI",
        "=" * 48,
        f"Diekspor: {datetime.now().strftime('%d-%m-%Y %H:%M WIB')}",
        "=" * 48,
        "",
    ]
    for role, content, ts in rows:
        who = "KAMU" if role == "user" else "AI"
        lines.append(f"[{ts}] {who}:")
        lines.append(content)
        lines.append("-" * 48)
    payload = "\n".join(lines).encode("utf-8")
    tg_send_document(
        chat_id,
        f"riwayat_chat_{datetime.now().strftime('%Y-%m-%d_%H%M')}.txt",
        payload,
        caption=f"Riwayat obrolan ({len(rows)} pesan)",
        reply_to=reply_to,
    )


def handle_or_search(conn, chat_id, kw, requester_id=None, reply_to=None):
    if not provider_configured("openrouter"):
        tg_send(chat_id, "OpenRouter belum diaktifkan oleh admin.", reply_to=reply_to)
        return
    try:
        ensure_or_models(conn, force_refresh=False, requester_id=requester_id)
    except Exception as exc:
        tg_send(chat_id, f"Gagal memuat katalog OpenRouter: {friendly_ai_error(exc)}", reply_to=reply_to)
        return

    like_kw = f"%{kw.lower()}%"
    rows = conn.execute(
        "SELECT id, model_id, ctx_len, is_free, img_in, img_out FROM or_models "
        "WHERE is_free = 1 AND (LOWER(model_id) LIKE ? OR LOWER(name) LIKE ? OR LOWER(vendor) LIKE ?) "
        "ORDER BY img_in DESC, ctx_len DESC, model_id ASC LIMIT 12",
        (like_kw, like_kw, like_kw),
    ).fetchall()
    note = "Hasil model GRATIS"
    if not rows:
        rows = conn.execute(
            "SELECT id, model_id, ctx_len, is_free, img_in, img_out FROM or_models "
            "WHERE is_free = 0 AND (LOWER(model_id) LIKE ? OR LOWER(name) LIKE ? OR LOWER(vendor) LIKE ?) "
            "ORDER BY img_in DESC, ctx_len DESC, model_id ASC LIMIT 10",
            (like_kw, like_kw, like_kw),
        ).fetchall()
        note = "Hasil BERBAYAR [Rp] (butuh saldo OpenRouter)"

    if not rows:
        tg_send(
            chat_id,
            f"Model OpenRouter untuk '{kw}' tidak ditemukan.\nCoba /or refresh atau tekan tombol di /or.",
            reply_markup={"inline_keyboard": [[{"text": "🧩 Semua Gratis", "callback_data": "cb:or:all:1"}]]},
            reply_to=reply_to,
        )
        return

    cfg = get_chat_settings(conn, chat_id)
    kb_rows = [
        [
            {
                "text": short_or_label(
                    mid, ctx_len, active=(mid == cfg["or_model"]),
                    is_free=bool(is_free), img_in=bool(img_in), img_out=bool(img_out),
                ),
                "callback_data": f"cb:orset:{rid}",
            }
        ]
        for rid, mid, ctx_len, is_free, img_in, img_out in rows
    ]
    kb_rows.append([
        {"text": "🧩 Semua Gratis", "callback_data": "cb:or:all:1"},
        {"text": "◀ Kembali", "callback_data": "cb:menu"},
    ])
    tg_send(
        chat_id,
        f"PENCARIAN MODEL: '{kw}'\n━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n{note} ({len(rows)} tampil).",
        reply_markup={"inline_keyboard": kb_rows},
        reply_to=reply_to,
    )


def handle_edit_command(conn, msg, prompt_arg):
    chat_id = msg["chat"]["id"]
    msg_id = msg.get("message_id")
    rep = msg.get("reply_to_message") or {}
    file_id = ""
    mime = "image/jpeg"

    if rep.get("photo"):
        for p in reversed(rep["photo"]):
            if int(p.get("file_size") or 0) <= MAX_FILE_BYTES:
                file_id = p["file_id"]
                break
    elif rep.get("document") and (rep["document"].get("mime_type") or "").startswith("image/"):
        if int(rep["document"].get("file_size") or 0) <= MAX_FILE_BYTES:
            file_id = rep["document"]["file_id"]
            mime = rep["document"]["mime_type"]
    else:
        cfg = get_chat_settings(conn, chat_id)
        file_id = cfg["last_photo_id"]
        mime = cfg["last_photo_mime"] or "image/jpeg"

    if not file_id:
        tg_send(chat_id, "Kirim foto terlebih dahulu (atau balas foto) lalu gunakan /edit <instruksi>.", reply_to=msg_id)
        return
    if not prompt_arg:
        tg_send(chat_id, "Format: /edit <instruksi perubahan>\nContoh: /edit ubah langit jadi senja cyberpunk", reply_to=msg_id)
        return

    try:
        raw_bytes, fpath = tg_get_file_bytes(file_id)
        if mime == "image/jpeg":
            g = guess_mime(fpath, "image/jpeg")
            if g.startswith("image/"):
                mime = g
        b64 = base64.b64encode(raw_bytes).decode("ascii")
    except Exception as exc:
        tg_send(chat_id, f"Gagal mengambil foto sumber: {exc}", reply_to=msg_id)
        return

    handle_image_generation(conn, chat_id, prompt_arg, input_media=(mime, b64), reply_to=msg_id)


# ================= ADMIN COMMANDS =================
def handle_admin_cmd(conn, sender_id, chat_id, cmd, arg):
    if not is_admin(sender_id):
        return
    if cmd == "/admin":
        total_u = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        today = datetime.now().strftime("%Y-%m-%d")
        active_today = conn.execute(
            "SELECT COUNT(*) FROM users WHERE today_date = ? AND today_msgs > 0", (today,)
        ).fetchone()[0]
        total_m = conn.execute("SELECT COALESCE(SUM(total_msgs), 0) FROM users").fetchone()[0]
        banned_u = conn.execute("SELECT COUNT(*) FROM users WHERE banned = 1").fetchone()[0]
        db_kb = (os.path.getsize(DB_PATH) / 1024.0) if os.path.exists(DB_PATH) else 0.0
        pub = "ON (Publik)" if is_public_enabled(conn) else "OFF (Privat)"
        tg_send(
            chat_id,
            "PANEL ADMIN BOT AI\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Akses        : {pub}\n"
            f"Total User   : {total_u} (Aktif hari ini: {active_today})\n"
            f"Total Pesan  : {total_m}\n"
            f"Diblokir     : {banned_u}\n"
            f"Ukuran DB    : {db_kb:.1f} KB\n"
            f"Cooldown     : {RATE_LIMIT_SEC}s | Kuota/hari: {DAILY_QUOTA or 'Bebas'}\n"
            f"API Aktif    : {', '.join(active_providers()) or '-'}\n\n"
            "Perintah Admin:\n"
            "/public on|off — Buka/tutup akses umum\n"
            "/ban <user_id> — Blokir user\n"
            "/unban <user_id> — Buka blokir user\n"
            "/broadcast <pesan> — Kirim pengumuman ke semua user",
        )
    elif cmd == "/public":
        low = arg.lower()
        if low in ("on", "1", "true"):
            set_meta(conn, "public_mode", "1")
            tg_send(chat_id, "Akses publik diaktifkan (semua orang bisa pakai).")
        elif low in ("off", "0", "false"):
            set_meta(conn, "public_mode", "0")
            tg_send(chat_id, "Akses publik dimatikan (hanya admin).")
        else:
            tg_send(chat_id, "Format: /public on|off")
    elif cmd in ("/ban", "/unban"):
        if not arg.isdigit():
            tg_send(chat_id, f"Format: {cmd} <user_id>")
            return
        uid = int(arg)
        val = 1 if cmd == "/ban" else 0
        cur = conn.execute("UPDATE users SET banned = ? WHERE user_id = ?", (val, uid))
        conn.commit()
        tg_send(chat_id, f"User {uid} {'diblokir' if val else 'dibuka blokirnya'} ({cur.rowcount} baris).")
    elif cmd == "/broadcast":
        if not arg:
            tg_send(chat_id, "Format: /broadcast <pesan pengumuman>")
            return
        rows = conn.execute("SELECT user_id FROM users WHERE banned = 0").fetchall()
        sent = 0
        fail = 0
        for (uid,) in rows:
            try:
                tg_send(uid, f"📢 PENGUMUMAN\n\n{arg}")
                sent += 1
                time.sleep(0.1)
            except Exception:
                fail += 1
        tg_send(chat_id, f"Broadcast selesai: {sent} terkirim, {fail} gagal.")


# ================= ROUTER COMMAND & CALLBACK =================
def handle_command(conn, msg, text):
    chat_id = msg["chat"]["id"]
    chat_type = msg["chat"]["type"]
    sender_id = (msg.get("from") or {}).get("id")
    msg_id = msg.get("message_id")
    kb = reply_kb_for(chat_type)

    parts = text.strip().split(None, 1)
    cmd_full = parts[0]
    if "@" in cmd_full:
        cmd, target_bot = cmd_full.split("@", 1)
        if _BOT_USERNAME and target_bot.lower() != _BOT_USERNAME.lower():
            return
    else:
        cmd = cmd_full
    cmd = cmd.lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/admin", "/public", "/ban", "/unban", "/broadcast"):
        handle_admin_cmd(conn, sender_id, chat_id, cmd, arg)
        return

    if cmd in ("/start", "/help"):
        cfg = get_chat_settings(conn, chat_id)
        tg_send(
            chat_id,
            "🤖 ASISTEN AI SERBAGUNA\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Engine aktif : {CHAT_ENGINES[cfg['chat_engine']]}\n"
            f"Persona      : {CHAT_MODES[cfg['chat_mode']]}\n\n"
            "Langsung ketik pesan, atau kirim foto/file langsung!\n\n"
            "Fitur lengkap:\n"
            "• Kirim foto → analisis / OCR / baca screenshot\n"
            "• Kirim file (.txt, kode, .docx, .pdf, voice) → proses AI\n"
            "• /file <nama.ext> <instruksi> → AI kirim file jadi\n"
            "• /gambar <deskripsi> → buat gambar AI\n"
            "• /edit <instruksi> → edit foto terakhir / reply foto\n"
            "• /mode — Pilih persona & kunci engine AI\n"
            "• /engine <auto|gemini|groq|openrouter>\n"
            "• /or [kata|vision|img|refresh|free] — Pilih model OpenRouter\n"
            "• /system <instruksi|off> — Atur instruksi kustom\n"
            "• /exportchat — Unduh riwayat obrolan (.txt)\n"
            "• /reset — Hapus riwayat obrolan kamu\n"
            "• /status — Cek status AI aktif kamu",
            reply_markup=kb,
            reply_to=msg_id,
        )
    elif cmd == "/mode":
        cfg = get_chat_settings(conn, chat_id)
        tg_send(chat_id, build_chat_menu_text(conn, chat_id), reply_markup=chat_menu_kb(cfg), reply_to=msg_id)
    elif cmd == "/engine":
        choice = arg.lower()
        if choice not in CHAT_ENGINES:
            tg_send(chat_id, "Format: /engine <auto|gemini|groq|openrouter>", reply_to=msg_id)
            return
        if choice != "auto" and not provider_configured(choice):
            tg_send(chat_id, f"Engine {CHAT_ENGINES[choice]} belum diaktifkan.", reply_to=msg_id)
            return
        update_chat_settings(conn, chat_id, chat_engine=choice)
        cfg = get_chat_settings(conn, chat_id)
        tg_send(chat_id, build_chat_menu_text(conn, chat_id), reply_markup=chat_menu_kb(cfg), reply_to=msg_id)
    elif cmd == "/system":
        if not arg:
            tg_send(
                chat_id,
                "Format:\n/system <instruksi peran AI>\n/system off (kembali ke default)",
                reply_to=msg_id,
            )
            return
        if arg.lower() == "off":
            update_chat_settings(conn, chat_id, chat_mode="umum", custom_prompt="")
            tg_send(chat_id, "Persona dikembalikan ke: Umum.", reply_markup=kb, reply_to=msg_id)
        else:
            update_chat_settings(conn, chat_id, chat_mode="kustom", custom_prompt=arg[:1500])
            tg_send(chat_id, "Persona kustom aktif untuk obrolan ini.", reply_markup=kb, reply_to=msg_id)
    elif cmd in ("/or", "/openrouter", "/model"):
        low = arg.lower()
        if not arg:
            txt, mk = build_or_picker_view(conn, chat_id, "all", 1, requester_id=sender_id)
            tg_send(chat_id, txt, reply_markup=mk, reply_to=msg_id)
        elif low == "refresh":
            txt, mk = build_or_picker_view(conn, chat_id, "all", 1, force_refresh=True, requester_id=sender_id)
            tg_send(chat_id, txt, reply_markup=mk, reply_to=msg_id)
        elif low in ("vision", "img"):
            txt, mk = build_or_picker_view(conn, chat_id, low, 1, requester_id=sender_id)
            tg_send(chat_id, txt, reply_markup=mk, reply_to=msg_id)
        elif low == "free":
            update_chat_settings(conn, chat_id, or_model="openrouter/free", chat_engine="openrouter")
            cfg = get_chat_settings(conn, chat_id)
            tg_send(chat_id, build_chat_menu_text(conn, chat_id), reply_markup=chat_menu_kb(cfg), reply_to=msg_id)
        else:
            handle_or_search(conn, chat_id, arg, requester_id=sender_id, reply_to=msg_id)
    elif cmd == "/ormodel":
        if not arg:
            txt, mk = build_or_picker_view(conn, chat_id, "all", 1, requester_id=sender_id)
            tg_send(chat_id, txt, reply_markup=mk, reply_to=msg_id)
            return
        if not provider_configured("openrouter"):
            tg_send(chat_id, "OpenRouter belum diaktifkan.", reply_to=msg_id)
            return
        mid = "openrouter/free" if arg.lower() == "free" else arg.strip()
        update_chat_settings(conn, chat_id, or_model=mid, chat_engine="openrouter")
        tg_send(chat_id, f"OpenRouter dikunci ke: {mid}", reply_markup=kb, reply_to=msg_id)
    elif cmd in ("/gambar", "/img"):
        ok, err_msg = register_user_and_check(conn, msg.get("from") or {}, chat_id, consume_quota=bool(arg))
        if not ok:
            if err_msg:
                tg_send(chat_id, err_msg, reply_to=msg_id)
            return
        handle_image_generation(conn, chat_id, arg, reply_to=msg_id)
    elif cmd == "/edit":
        ok, err_msg = register_user_and_check(conn, msg.get("from") or {}, chat_id, consume_quota=bool(arg))
        if not ok:
            if err_msg:
                tg_send(chat_id, err_msg, reply_to=msg_id)
            return
        handle_edit_command(conn, msg, arg)
    elif cmd == "/file":
        ok, err_msg = register_user_and_check(conn, msg.get("from") or {}, chat_id, consume_quota=bool(len(arg.split(None, 1)) >= 2))
        if not ok:
            if err_msg:
                tg_send(chat_id, err_msg, reply_to=msg_id)
            return
        handle_file_generation(conn, chat_id, arg, reply_to=msg_id)
    elif cmd == "/exportchat":
        handle_export_chat(conn, chat_id, reply_to=msg_id)
    elif cmd in ("/reset", "/resetchat"):
        n = clear_chat_history(conn, chat_id)
        tg_send(chat_id, f"🧹 Riwayat obrolan direset ({n} pesan dihapus).", reply_markup=kb, reply_to=msg_id)
    elif cmd == "/status":
        cfg = get_chat_settings(conn, chat_id)
        lock_note = "Terkunci" if cfg["chat_engine"] != "auto" else "Cadangan Otomatis"
        or_disp = "openrouter/free (Acak)" if cfg["or_model"] == "openrouter/free" else cfg["or_model"]
        hist_n = conn.execute("SELECT COUNT(*) FROM chat_history WHERE chat_id = ?", (chat_id,)).fetchone()[0]
        extra_admin = "\nPanel admin: /admin" if is_admin(sender_id) else ""
        tg_send(
            chat_id,
            "STATUS OBROLAN AI\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Persona     : {CHAT_MODES[cfg['chat_mode']]}\n"
            f"Engine      : {CHAT_ENGINES[cfg['chat_engine']]} ({lock_note})\n"
            f"Model OR    : {or_disp}\n"
            f"Riwayat     : {hist_n} pesan tersimpan\n"
            f"Batas File  : maks {MAX_FILE_MB} MB\n"
            f"API Aktif   : {', '.join(active_providers()) or 'BELUM ADA'}"
            f"{extra_admin}",
            reply_markup=kb,
            reply_to=msg_id,
        )


def handle_callback(conn, cb):
    cb_id = cb.get("id", "")
    data = (cb.get("data") or "").strip()
    sender = cb.get("from") or {}
    sender_id = sender.get("id")
    msg = cb.get("message") or {}
    msg_id = msg.get("message_id")
    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    chat_type = chat.get("type", "private")

    if not chat_id:
        tg_answer_callback(cb_id)
        return

    ok, err_msg = register_user_and_check(conn, sender, chat_id, consume_quota=False)
    if not ok:
        tg_answer_callback(cb_id, err_msg or "Akses ditolak")
        return

    if data == "cb:noop":
        tg_answer_callback(cb_id)
    elif data == "cb:menu":
        tg_answer_callback(cb_id)
        cfg = get_chat_settings(conn, chat_id)
        txt = build_chat_menu_text(conn, chat_id)
        if msg_id and tg_edit_message(chat_id, msg_id, txt, reply_markup=chat_menu_kb(cfg)):
            return
        tg_send(chat_id, txt, reply_markup=chat_menu_kb(cfg))
    elif data.startswith("cb:mode:"):
        m = data.split(":", 2)[2]
        if m in CHAT_MODES:
            update_chat_settings(conn, chat_id, chat_mode=m)
            cfg = get_chat_settings(conn, chat_id)
            tg_answer_callback(cb_id, f"Persona: {CHAT_MODES[m]}")
            if msg_id:
                tg_edit_message(chat_id, msg_id, build_chat_menu_text(conn, chat_id), reply_markup=chat_menu_kb(cfg))
        else:
            tg_answer_callback(cb_id)
    elif data.startswith("cb:eng:"):
        eng = data.split(":", 2)[2]
        if eng in CHAT_ENGINES:
            if eng != "auto" and not provider_configured(eng):
                tg_answer_callback(cb_id, f"{CHAT_ENGINES[eng]} belum diaktifkan")
                return
            update_chat_settings(conn, chat_id, chat_engine=eng)
            cfg = get_chat_settings(conn, chat_id)
            tg_answer_callback(cb_id, f"Engine: {CHAT_ENGINES[eng]}")
            if msg_id:
                tg_edit_message(chat_id, msg_id, build_chat_menu_text(conn, chat_id), reply_markup=chat_menu_kb(cfg))
        else:
            tg_answer_callback(cb_id)
    elif data.startswith("cb:sw:"):
        target = data.split(":", 2)[2]
        if target in ("gemini", "auto"):
            if target != "auto" and not provider_configured(target):
                tg_answer_callback(cb_id, f"{CHAT_ENGINES[target]} belum diaktifkan")
                return
            update_chat_settings(conn, chat_id, chat_engine=target)
            tg_answer_callback(cb_id, f"Pindah ke {CHAT_ENGINES[target]}")
            tg_send(chat_id, f"Engine diubah ke: {CHAT_ENGINES[target]}. Silakan kirim ulang pesan/file kamu.", reply_markup=reply_kb_for(chat_type))
        else:
            tg_answer_callback(cb_id)
    elif data.startswith("cb:or:"):
        parts = data.split(":", 3)
        flt = parts[2] if len(parts) > 2 else "all"
        page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
        tg_answer_callback(cb_id)
        txt, mk = build_or_picker_view(conn, chat_id, flt, page, requester_id=sender_id)
        if msg_id and tg_edit_message(chat_id, msg_id, txt, reply_markup=mk):
            return
        tg_send(chat_id, txt, reply_markup=mk)
    elif data.startswith("cb:orref:"):
        flt = data.split(":", 2)[2] if len(data.split(":", 2)) > 2 else "all"
        tg_answer_callback(cb_id, "Memuat katalog OpenRouter...")
        txt, mk = build_or_picker_view(conn, chat_id, flt, 1, force_refresh=True, requester_id=sender_id)
        if msg_id and tg_edit_message(chat_id, msg_id, txt, reply_markup=mk):
            return
        tg_send(chat_id, txt, reply_markup=mk)
    elif data == "cb:orsetfree":
        update_chat_settings(conn, chat_id, or_model="openrouter/free", chat_engine="openrouter")
        cfg = get_chat_settings(conn, chat_id)
        tg_answer_callback(cb_id, "OpenRouter: openrouter/free (Acak)")
        txt = build_chat_menu_text(conn, chat_id)
        if msg_id and tg_edit_message(chat_id, msg_id, txt, reply_markup=chat_menu_kb(cfg)):
            return
        tg_send(chat_id, txt, reply_markup=chat_menu_kb(cfg))
    elif data.startswith("cb:orset:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID model tidak valid")
            return
        row = conn.execute("SELECT model_id FROM or_models WHERE id = ?", (int(raw_id),)).fetchone()
        if not row:
            tg_answer_callback(cb_id, "Daftar berubah, tekan Refresh")
            return
        mid = row[0]
        update_chat_settings(conn, chat_id, or_model=mid, chat_engine="openrouter")
        cfg = get_chat_settings(conn, chat_id)
        short_name = mid.split("/", 1)[1] if "/" in mid else mid
        tg_answer_callback(cb_id, f"Dikunci: {short_name[:40]}")
        txt = build_chat_menu_text(conn, chat_id)
        if msg_id and tg_edit_message(chat_id, msg_id, txt, reply_markup=chat_menu_kb(cfg)):
            return
        tg_send(chat_id, txt, reply_markup=chat_menu_kb(cfg))
    elif data == "cb:resetchat":
        n = clear_chat_history(conn, chat_id)
        tg_answer_callback(cb_id, f"Riwayat direset ({n} pesan)")
        tg_send(chat_id, "🧹 Riwayat obrolan direset. Silakan mulai obrolan baru.", reply_markup=reply_kb_for(chat_type))
    elif data == "cb:expchat":
        tg_answer_callback(cb_id, "Mengirim riwayat...")
        handle_export_chat(conn, chat_id)
    elif data == "cb:savefile":
        cfg = get_chat_settings(conn, chat_id)
        if not cfg["last_reply"]:
            tg_answer_callback(cb_id, "Tidak ada jawaban tersimpan")
            return
        tg_answer_callback(cb_id, "Mengirim file .txt...")
        tg_send_document(
            chat_id,
            f"jawaban_ai_{datetime.now().strftime('%H%M%S')}.txt",
            cfg["last_reply"].encode("utf-8"),
            caption="Jawaban AI terakhir (.txt)",
        )
    elif data == "cb:savecode":
        cfg = get_chat_settings(conn, chat_id)
        fname, code = extract_largest_code_block(cfg["last_reply"])
        if not code:
            tg_answer_callback(cb_id, "Tidak ada blok kode di jawaban terakhir")
            return
        tg_answer_callback(cb_id, f"Mengirim {fname}...")
        tg_send_document(chat_id, fname, code.encode("utf-8"), caption=f"Potongan kode: {fname}")
    elif data == "cb:retry":
        cfg = get_chat_settings(conn, chat_id)
        if not cfg["last_prompt"]:
            tg_answer_callback(cb_id, "Tidak ada pesan terakhir")
            return
        ok_q, err_q = register_user_and_check(conn, sender, chat_id, consume_quota=True)
        if not ok_q:
            tg_answer_callback(cb_id, err_q or "Batas tercapai")
            return
        tg_answer_callback(cb_id, "Mencoba ulang...")
        if msg_id:
            tg_delete_message(chat_id, msg_id)
        process_chat_request(conn, chat_id, chat_type, cfg["last_prompt"])
    else:
        tg_answer_callback(cb_id)


def is_group_addressed(msg):
    chat_type = (msg.get("chat") or {}).get("type", "private")
    if chat_type == "private":
        return True
    if not ALLOW_GROUPS:
        return False
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if text.startswith("/"):
        return True
    rep = msg.get("reply_to_message") or {}
    if _BOT_ID and (rep.get("from") or {}).get("id") == _BOT_ID:
        return True
    if _BOT_USERNAME and f"@{_BOT_USERNAME.lower()}" in text.lower():
        return True
    return False


# ================= MODE EKSEKUSI =================
def run_check():
    print("Cek modul Python : OK (stdlib)")
    print(f"File .env        : {'OK' if os.path.exists(ENV_PATH) else 'BELUM ADA'}")
    tok_ok = bool(BOT_TOKEN and "ISI_" not in BOT_TOKEN)
    provs = active_providers()
    print(f"Token Bot Baru   : {'OK' if tok_ok else 'BELUM DIISI'}")
    print(f"Admin ID         : {ADMIN_ID if ADMIN_ID is not None else 'BELUM DIISI'}")
    print(f"Mode Publik      : {'ON' if PUBLIC_DEFAULT else 'OFF'}")
    print(f"Batas File       : {MAX_FILE_MB} MB")
    print(f"Provider AI      : {', '.join(provs) if provs else 'BELUM ADA'}")
    return 0 if (tok_ok and provs) else 1


def run_listen():
    require_bot_config()
    if not acquire_lock():
        log("Instance openai-bot lain sudah berjalan. Keluar.")
        sys.exit(0)
    conn = init_db()
    try:
        tg_get_me()
        log(f"Bot login: @{_BOT_USERNAME} (id={_BOT_ID})")
    except Exception as exc:
        log(f"Peringatan getMe gagal: {exc}")

    offset = int(get_meta(conn, "last_offset", "0") or 0)
    log(
        f"Aktif | public={is_public_enabled(conn)} | groups={ALLOW_GROUPS} | "
        f"providers={', '.join(active_providers()) or 'none'}"
    )
    while True:
        try:
            data = tg_get_updates(offset)
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                set_meta(conn, "last_offset", offset)

                msg = upd.get("message")
                if msg and msg.get("chat"):
                    if not is_group_addressed(msg):
                        continue
                    sender = msg.get("from") or {}
                    chat_id = msg["chat"]["id"]
                    chat_type = msg["chat"]["type"]

                    has_media = any(msg.get(k) for k in ("photo", "document", "voice", "audio"))
                    raw_text = (msg.get("text") or "").strip()

                    if raw_text in BUTTON_MAP:
                        m_cmd, m_arg = BUTTON_MAP[raw_text]
                        raw_text = f"{m_cmd} {m_arg}".strip()

                    if has_media:
                        ok, err_msg = register_user_and_check(conn, sender, chat_id, consume_quota=True)
                        if not ok:
                            if err_msg:
                                tg_send(chat_id, err_msg, reply_to=msg.get("message_id"))
                            continue
                        try:
                            handle_media_message(conn, msg)
                        except Exception as exc:
                            log(f"Media error: {exc}")
                            tg_send(chat_id, f"Gagal memproses media: {friendly_ai_error(exc)}", reply_to=msg.get("message_id"))
                        continue

                    if not raw_text:
                        continue

                    if raw_text.startswith("/"):
                        if not raw_text.lower().startswith(("/admin", "/public", "/ban", "/unban", "/broadcast")):
                            ok, err_msg = register_user_and_check(conn, sender, chat_id, consume_quota=False)
                            if not ok:
                                if err_msg:
                                    tg_send(chat_id, err_msg, reply_to=msg.get("message_id"))
                                continue
                        try:
                            handle_command(conn, msg, raw_text)
                        except Exception as exc:
                            log(f"Command error: {exc}")
                            tg_send(chat_id, f"Terjadi kendala: {friendly_ai_error(exc)}", reply_to=msg.get("message_id"))
                    else:
                        if _BOT_USERNAME:
                            raw_text = re.sub(rf"@{re.escape(_BOT_USERNAME)}\b", "", raw_text, flags=re.I).strip()
                        if not raw_text:
                            continue
                        ok, err_msg = register_user_and_check(conn, sender, chat_id, consume_quota=True)
                        if not ok:
                            if err_msg:
                                tg_send(chat_id, err_msg, reply_to=msg.get("message_id"))
                            continue
                        try:
                            process_chat_request(conn, chat_id, chat_type, raw_text, reply_to=msg.get("message_id"))
                        except Exception as exc:
                            log(f"Chat error: {exc}")
                            tg_send(chat_id, f"Gagal memproses pesan: {friendly_ai_error(exc)}", reply_to=msg.get("message_id"))
                    continue

                cb = upd.get("callback_query")
                if cb:
                    try:
                        handle_callback(conn, cb)
                    except Exception as exc:
                        log(f"Callback error: {exc}")
        except KeyboardInterrupt:
            log("Dihentikan manual.")
            break
        except Exception as exc:
            log(f"Listen error: {exc}")
            time.sleep(3)
    conn.close()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--listen"
    if mode == "--check":
        sys.exit(run_check())
    elif mode == "--listen":
        run_listen()
    else:
        print("Mode: --check | --listen")
        sys.exit(1)
