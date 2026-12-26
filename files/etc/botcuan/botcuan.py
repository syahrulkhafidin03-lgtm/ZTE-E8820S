#!/usr/bin/env python3
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

BASE_DIR = "/etc/botcuan"
ENV_PATH = os.path.join(BASE_DIR, ".env")
DB_PATH = os.path.join(BASE_DIR, "data.db")
LOCK_PATH = os.path.join(BASE_DIR, ".lock")
TIMEOUT_AI = 60
TIMEOUT_CHAT = 20
TIMEOUT_CHAT_STRICT = 30
USER_AGENT = "BotCuan/1.9"
DB_PAGE_SIZE = 5
OR_PAGE_SIZE = 6
OR_CACHE_TTL = 600
CHAT_HISTORY_LIMIT = 8

_LOCK_HANDLE = None
_GEMINI_MODEL_CACHE = None

EXTRA_COLUMNS = {
    "uploaded": "INTEGER NOT NULL DEFAULT 0",
    "uploaded_at": "TEXT",
    "platform": "TEXT",
    "views": "INTEGER",
    "revenue": "INTEGER",
    "notes": "TEXT",
}

PLATFORM_MAP = {
    "yt": "YouTube",
    "youtube": "YouTube",
    "shorts": "YouTube Shorts",
    "tt": "TikTok",
    "tiktok": "TikTok",
    "ig": "Instagram Reels",
    "reels": "Instagram Reels",
    "instagram": "Instagram Reels",
    "fb": "Facebook",
    "facebook": "Facebook",
    "snack": "SnackVideo",
    "snackvideo": "SnackVideo",
    "x": "X",
}

UNIT_WORDS = {
    "detik", "menit", "jam", "hari", "minggu", "bulan", "tahun",
    "x", "kali", "persen", "like", "likes", "komen", "sub", "subs",
    "follower", "followers", "share", "shares",
}

DB_FILTERS = ("all", "new", "up", "top")
DB_FILTER_LABELS = {
    "all": "Semua",
    "new": "Baru",
    "up": "Upload",
    "top": "Ramai",
}

CHAT_MODES = {
    "bebas": "Ngobrol Bebas",
    "konten": "Asisten Konten",
}

CHAT_ENGINES = {
    "auto": "Auto (Cepat)",
    "gemini": "Gemini",
    "groq": "Groq",
    "openrouter": "OpenRouter",
}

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
    "rekaai": "Reka",
    "bytedance": "ByteDance",
    "baidu": "Baidu",
    "tencent": "Tencent",
    "minimax": "MiniMax",
}

# ================= TOMBOL TELEGRAM =================
MAIN_REPLY_KB = {
    "keyboard": [
        [{"text": "🎲 Ide Baru Sekarang"}, {"text": "🔄 Ganti Sudut Pandang"}],
        [{"text": "🗄️ Database Ide"}, {"text": "📊 Ringkasan Cuan"}],
        [{"text": "💬 Mode Chat"}, {"text": "🧹 Reset Chat"}],
        [{"text": "📄 Kirim DB (.txt)"}],
        [{"text": "ℹ️ Status Bot"}, {"text": "❓ Panduan"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

BUTTON_MAP = {
    "🎲 Ide Baru Sekarang": ("/ide", ""),
    "🔄 Ganti Sudut Pandang": ("/regen", ""),
    "🗄️ Database Ide": ("/db", ""),
    "📚 10 Riwayat": ("/db", ""),
    "📊 Ringkasan Cuan": ("/cuan", ""),
    "💬 Mode Chat": ("/modechat", ""),
    "🧹 Reset Chat": ("/resetchat", ""),
    "📄 Kirim DB (.txt)": ("/export", ""),
    "ℹ️ Status Bot": ("/status", ""),
    "❓ Panduan": ("/help", ""),
}


def short_title(text, limit=22):
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def format_iso_wib(raw):
    if not raw:
        return "-"
    s = str(raw).replace("T", " ")
    if len(s) >= 16 and s[4] == "-" and s[7] == "-":
        return f"{s[8:10]}-{s[5:7]}-{s[0:4]} {s[11:16]} WIB"
    return s


def format_ctx(ctx_len):
    try:
        n = int(ctx_len or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n >= 1000000:
        val = f"{n / 1000000:.1f}".replace(".0", "")
        return f"{val}M"
    if n >= 1000:
        return f"{int(round(n / 1000.0))}K"
    return str(n)


def format_vendor_label(vendor):
    low = str(vendor or "").lower().strip()
    if low in VENDOR_LABELS:
        return VENDOR_LABELS[low]
    base = low.split("-")[0][:10]
    return base.capitalize() if base else "Lain"


def short_or_label(model_id, ctx_len=0, active=False, is_free=True):
    prefix = "• " if active else ""
    if model_id == "openrouter/free":
        return f"{prefix}⚡ Auto Free (Acak)"
    base = model_id.split("/", 1)[1] if "/" in model_id else model_id
    base = re.sub(r":free$", "", base, flags=re.I)
    ctx = format_ctx(ctx_len)
    tag = "" if is_free else " [Rp]"
    suffix = f" ({ctx}){tag}" if ctx else tag
    max_base = max(12, 34 - len(prefix) - len(suffix))
    if len(base) > max_base:
        base = base[: max_base - 1].rstrip("-_.") + "…"
    return f"{prefix}{base}{suffix}"


def clean_chat_output(text):
    t = re.sub(r"<think>.*?</think>", "", str(text or ""), flags=re.S | re.I)
    t = re.sub(r"^#{1,6}\s+", "", t, flags=re.M)
    t = t.replace("**", "")
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def friendly_ai_error(exc):
    s = str(exc or "").strip()
    low = s.lower()
    if "http 429" in low:
        return "Limit/kuota sementara habis (HTTP 429). Tunggu sebentar atau ganti model."
    if "http 402" in low:
        return "Model ini butuh saldo/kredit OpenRouter (HTTP 402). Pilih model gratis."
    if "http 404" in low:
        return "Model tidak tersedia / sudah berubah (HTTP 404). Coba Refresh daftar model."
    if "http 401" in low or "http 403" in low:
        return f"API key ditolak ({s[:140]})."
    if "timed out" in low or "timeout" in low:
        return "Waktu tunggu habis (timeout). Server AI sedang lambat."
    return s[:260]


def chat_mode_kb(current_mode, current_engine):
    return {
        "inline_keyboard": [
            [
                {
                    "text": "• 💬 Ngobrol Bebas" if current_mode == "bebas" else "💬 Ngobrol Bebas",
                    "callback_data": "cb:chatmode:bebas",
                },
                {
                    "text": "• 🎬 Asisten Konten" if current_mode == "konten" else "🎬 Asisten Konten",
                    "callback_data": "cb:chatmode:konten",
                },
            ],
            [
                {
                    "text": "• ⚡ Auto" if current_engine == "auto" else "⚡ Auto",
                    "callback_data": "cb:chateng:auto",
                },
                {
                    "text": "• 🔵 Gemini" if current_engine == "gemini" else "🔵 Gemini",
                    "callback_data": "cb:chateng:gemini",
                },
            ],
            [
                {
                    "text": "• 🟠 Groq" if current_engine == "groq" else "🟠 Groq",
                    "callback_data": "cb:chateng:groq",
                },
                {
                    "text": "• 🟣 OpenRouter" if current_engine == "openrouter" else "🟣 OpenRouter",
                    "callback_data": "cb:chateng:openrouter",
                },
            ],
            [
                {"text": "🧩 Pilih Model OpenRouter", "callback_data": "cb:orlist:all:1"},
            ],
            [
                {"text": "🧹 Reset Obrolan", "callback_data": "cb:resetchat"},
            ],
        ]
    }


def chat_error_kb(engine):
    rows = [
        [
            {"text": "🔁 Coba Lagi", "callback_data": "cb:chatretry"},
            {"text": "⚙️ Pengaturan Chat", "callback_data": "cb:chatmenu"},
        ]
    ]
    if engine == "openrouter":
        rows.append([{"text": "🧩 Ganti Model OpenRouter", "callback_data": "cb:orlist:all:1"}])
    else:
        rows.append([{"text": "⚡ Pindah ke Auto", "callback_data": "cb:chateng:auto"}])
    return {"inline_keyboard": rows}


def idea_inline_kb(idea_id, uploaded=False, platform=""):
    rows = [
        [
            {"text": "⚡ Ide Baru", "callback_data": "cb:new"},
            {"text": "🔄 Beda Tema", "callback_data": "cb:regen"},
        ]
    ]
    if idea_id is not None:
        if uploaded:
            plat_label = f"✅ {platform}" if platform else "✅ Sudah Upload"
            rows.append(
                [
                    {"text": plat_label, "callback_data": f"cb:up:{idea_id}"},
                    {"text": "💸 Catat Views", "callback_data": f"cb:views:{idea_id}"},
                ]
            )
            rows.append(
                [
                    {"text": "🗄️ Database Ide", "callback_data": "cb:dbnew:all:1"},
                    {"text": f"🗑 Hapus #{idea_id}", "callback_data": f"cb:del:{idea_id}"},
                ]
            )
        else:
            rows.append(
                [
                    {"text": "📤 Sudah Upload", "callback_data": f"cb:up:{idea_id}"},
                    {"text": f"🗑 Hapus #{idea_id}", "callback_data": f"cb:del:{idea_id}"},
                ]
            )
            rows.append(
                [
                    {"text": "🗄️ Database Ide", "callback_data": "cb:dbnew:all:1"},
                    {"text": "📊 Cuan & Views", "callback_data": "cb:cuan"},
                ]
            )
    return {"inline_keyboard": rows}


def delete_confirm_kb(idea_id):
    return {
        "inline_keyboard": [
            [
                {"text": f"✅ Ya, Hapus #{idea_id}", "callback_data": f"cb:delyes:{idea_id}"},
                {"text": "✖ Batal", "callback_data": f"cb:delno:{idea_id}"},
            ]
        ]
    }


def delete_db_confirm_kb(idea_id, flt, page):
    return {
        "inline_keyboard": [
            [
                {
                    "text": f"✅ Ya, Hapus #{idea_id}",
                    "callback_data": f"cb:deldbyes:{idea_id}:{flt}:{page}",
                },
                {
                    "text": "✖ Batal",
                    "callback_data": f"cb:deldbno:{flt}:{page}",
                },
            ]
        ]
    }


def clear_all_confirm_kb(total, flt="cmd", page=0):
    return {
        "inline_keyboard": [
            [
                {
                    "text": f"⚠️ Ya, Hapus Semua ({total})",
                    "callback_data": "cb:clearall_yes",
                },
                {
                    "text": "✖ Batal",
                    "callback_data": f"cb:clearall_no:{flt}:{page}",
                },
            ]
        ]
    }


def post_delete_kb(has_ideas=True):
    row = [{"text": "⚡ Ide Baru", "callback_data": "cb:new"}]
    if has_ideas:
        row.append({"text": "🗄️ Database Ide", "callback_data": "cb:dbnew:all:1"})
    return {"inline_keyboard": [row]}


def quick_views_kb(idea_id):
    return {
        "inline_keyboard": [
            [
                {"text": "100", "callback_data": f"cb:sv:{idea_id}:100"},
                {"text": "500", "callback_data": f"cb:sv:{idea_id}:500"},
                {"text": "1K", "callback_data": f"cb:sv:{idea_id}:1000"},
            ],
            [
                {"text": "5K", "callback_data": f"cb:sv:{idea_id}:5000"},
                {"text": "10K", "callback_data": f"cb:sv:{idea_id}:10000"},
                {"text": "50K", "callback_data": f"cb:sv:{idea_id}:50000"},
            ],
            [
                {"text": "100K", "callback_data": f"cb:sv:{idea_id}:100000"},
                {"text": "500K", "callback_data": f"cb:sv:{idea_id}:500000"},
                {"text": "1JT", "callback_data": f"cb:sv:{idea_id}:1000000"},
            ],
            [
                {"text": "✍️ Isi Manual / Rp", "callback_data": f"cb:hint_cuan:{idea_id}"},
                {"text": "✖ Batal", "callback_data": f"cb:delno:{idea_id}"},
            ],
        ]
    }


def upload_platform_kb(idea_id):
    return {
        "inline_keyboard": [
            [
                {"text": "YouTube", "callback_data": f"cb:plat:{idea_id}:yt"},
                {"text": "Shorts", "callback_data": f"cb:plat:{idea_id}:shorts"},
                {"text": "TikTok", "callback_data": f"cb:plat:{idea_id}:tt"},
            ],
            [
                {"text": "Reels", "callback_data": f"cb:plat:{idea_id}:ig"},
                {"text": "Facebook", "callback_data": f"cb:plat:{idea_id}:fb"},
                {"text": "Umum", "callback_data": f"cb:plat:{idea_id}:none"},
            ],
            [
                {"text": "✖ Batal", "callback_data": f"cb:plat:{idea_id}:cancel"},
            ],
        ]
    }


def cuan_dashboard_kb(top_id=None):
    rows = [
        [
            {"text": "🗄️ Database Ide", "callback_data": "cb:dbnew:all:1"},
            {"text": "📤 Sudah Upload", "callback_data": "cb:dbnew:up:1"},
        ]
    ]
    second_row = []
    if top_id is not None:
        second_row.append({"text": f"👁 Buka Top #{top_id}", "callback_data": f"cb:open:{top_id}"})
    second_row.append({"text": "⚡ Ide Baru", "callback_data": "cb:new"})
    rows.append(second_row)
    return {"inline_keyboard": rows}


def log(msg):
    sys.stderr.write(f"[botcuan] {msg}\n")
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
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)


def parse_daily_time(raw):
    val = (raw or "").strip().upper()
    if not val or val == "OFF":
        return None
    m = re.match(r"^(\d{1,2}):(\d{2})$", val)
    if not m:
        log(f"Format BOTCUAN_DAILY_TIME tidak valid ({raw}), auto-kirim dimatikan.")
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        log(f"Jam BOTCUAN_DAILY_TIME di luar batas ({raw}), auto-kirim dimatikan.")
        return None
    return (hour, minute)


def parse_db_filter_page(flt, page_raw):
    f_val = flt if flt in DB_FILTERS else "all"
    p_val = int(page_raw) if str(page_raw).isdigit() else 1
    return f_val, max(1, p_val)


load_env()

BOT_TOKEN = os.getenv("BOTCUAN_TOKEN", "").strip()
OWNER_ID_RAW = os.getenv("BOTCUAN_OWNER_ID", "").strip()
OWNER_ID = int(OWNER_ID_RAW) if OWNER_ID_RAW.isdigit() else None
DAILY_SCHEDULE = parse_daily_time(os.getenv("BOTCUAN_DAILY_TIME", "07:00"))

GEMINI_API_KEY = os.getenv("BOTCUAN_GEMINI_KEY", "").strip()
GEMINI_MODEL = os.getenv("BOTCUAN_GEMINI_MODEL", "auto").strip()

GROQ_API_KEY = os.getenv("BOTCUAN_GROQ_KEY", "").strip()
GROQ_MODEL = os.getenv("BOTCUAN_GROQ_MODEL", "openai/gpt-oss-20b").strip()

OPENROUTER_API_KEY = os.getenv("BOTCUAN_OPENROUTER_KEY", "").strip()
OPENROUTER_MODEL = os.getenv("BOTCUAN_OPENROUTER_MODEL", "openrouter/free").strip()


def format_num(val):
    return f"{int(val):,}".replace(",", ".")


def format_rp(val):
    return f"Rp{format_num(val)}"


def parse_amount(raw):
    if not raw:
        return None
    s = raw.strip().lower()
    s = re.sub(r"^rp[=:\s]*", "", s)
    m = re.match(r"^(\d+(?:[.,]\d+)*)\s*(rb|ribu|k|jt|juta|m)?$", s)
    if not m:
        return None
    num_str, suffix = m.group(1), m.group(2)
    mult = 1
    if suffix in ("rb", "ribu", "k"):
        mult = 1000
    elif suffix in ("jt", "juta", "m"):
        mult = 1000000

    if suffix:
        if "," in num_str and "." in num_str:
            return None
        val = float(num_str.replace(",", "."))
    else:
        if re.match(r"^\d{1,3}([.,]\d{3})+$", num_str):
            val = float(re.sub(r"[.,]", "", num_str))
        elif re.match(r"^\d+$", num_str):
            val = float(num_str)
        else:
            return None
    result = int(round(val * mult))
    return result if result >= 0 else None


def active_providers():
    items = []
    if GEMINI_API_KEY and GEMINI_MODEL and "ISI_" not in GEMINI_MODEL:
        items.append("Gemini")
    if GROQ_API_KEY and GROQ_MODEL:
        items.append("Groq")
    if OPENROUTER_API_KEY and OPENROUTER_MODEL:
        items.append("OpenRouter")
    return items


def provider_configured(key):
    if key == "gemini":
        return bool(GEMINI_API_KEY and GEMINI_MODEL and "ISI_" not in GEMINI_MODEL)
    if key == "groq":
        return bool(GROQ_API_KEY and GROQ_MODEL)
    if key == "openrouter":
        return bool(OPENROUTER_API_KEY and OPENROUTER_MODEL)
    return True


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


def require_telegram_config():
    if not BOT_TOKEN or "ISI_" in BOT_TOKEN:
        raise RuntimeError("BOTCUAN_TOKEN di /etc/botcuan/.env belum diisi.")
    if OWNER_ID is None:
        raise RuntimeError("BOTCUAN_OWNER_ID di /etc/botcuan/.env harus angka ID Telegram.")


# ================= DATABASE =================
def get_idea_columns(conn):
    rows = conn.execute("PRAGMA table_info(ideas)").fetchall()
    return {r[1] for r in rows}


def init_db():
    os.makedirs(BASE_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            pillar TEXT NOT NULL,
            visual_style TEXT NOT NULL,
            ratio TEXT NOT NULL,
            concept_json TEXT NOT NULL,
            full_output TEXT NOT NULL,
            provider TEXT NOT NULL,
            created_at TEXT NOT NULL,
            uploaded INTEGER NOT NULL DEFAULT 0,
            uploaded_at TEXT,
            platform TEXT,
            views INTEGER,
            revenue INTEGER,
            notes TEXT
        )
        """
    )
    existing_cols = get_idea_columns(conn)
    for col, col_def in EXTRA_COLUMNS.items():
        if col not in existing_cols:
            conn.execute(f"ALTER TABLE ideas ADD COLUMN {col} {col_def}")
            log(f"Migrasi DB: tambah kolom {col}")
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
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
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
            updated_at INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()
    return conn


def open_db_readonly():
    if not os.path.exists(DB_PATH):
        return None
    return sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10)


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


def get_chat_mode(conn):
    mode = get_meta(conn, "chat_mode", "konten")
    return mode if mode in CHAT_MODES else "konten"


def get_chat_engine(conn):
    eng = get_meta(conn, "chat_engine", "auto")
    return eng if eng in CHAT_ENGINES else "auto"


def get_openrouter_chat_model(conn):
    val = get_meta(conn, "openrouter_chat_model", "").strip()
    return val or (OPENROUTER_MODEL or "openrouter/free")


def add_chat_message(conn, role, content):
    conn.execute(
        "INSERT INTO chat_history (role, content, created_at) VALUES (?, ?, ?)",
        (role, content, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    conn.execute(
        "DELETE FROM chat_history WHERE id NOT IN "
        "(SELECT id FROM chat_history ORDER BY id DESC LIMIT 30)"
    )
    conn.commit()


def get_chat_history(conn, limit=CHAT_HISTORY_LIMIT):
    rows = conn.execute(
        "SELECT role, content FROM chat_history ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [{"role": r[0], "content": r[1]} for r in reversed(rows)]


def clear_chat_history(conn):
    cur = conn.execute("DELETE FROM chat_history")
    conn.commit()
    return cur.rowcount


# ================= KATALOG LIVE OPENROUTER =================
def is_zero_price(val):
    if val is None or val == "":
        return False
    try:
        return float(val) == 0.0
    except (TypeError, ValueError):
        return False


def refresh_openrouter_models(conn):
    headers = {}
    if OPENROUTER_API_KEY:
        headers["Authorization"] = f"Bearer {OPENROUTER_API_KEY}"
    res = http_get_json("https://openrouter.ai/api/v1/models", headers=headers, timeout=25)
    raw_list = res.get("data") or []
    now_ts = int(time.time())

    vendor_keys = {}
    used_keys = set()

    def get_vkey(vendor_name):
        vl = vendor_name.lower().strip() or "other"
        if vl in vendor_keys:
            return vendor_keys[vl]
        base = re.sub(r"[^a-z0-9]", "", vl)[:10] or "other"
        if base == "all":
            base = "allv"
        cand = base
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
        out_mods = arch.get("output_modalities")
        if isinstance(out_mods, list) and out_mods:
            if "text" not in [str(x).lower() for x in out_mods]:
                continue
        pricing = item.get("pricing") or {}
        is_free = 1 if (
            mid.endswith(":free")
            or (is_zero_price(pricing.get("prompt")) and is_zero_price(pricing.get("completion")))
        ) else 0
        vendor = mid.split("/", 1)[0] if "/" in mid else "other"
        vkey = get_vkey(vendor)
        name = str(item.get("name") or mid).strip()[:120]
        try:
            ctx_len = int(item.get("context_length") or 0)
        except (TypeError, ValueError):
            ctx_len = 0
        seen_ids.add(mid)
        parsed_rows.append((mid, name, vendor, vkey, ctx_len, is_free, now_ts))

    parsed_rows.sort(key=lambda r: (-r[5], r[2].lower(), -r[4], r[0].lower()))

    conn.execute("DELETE FROM or_models")
    conn.execute(
        "INSERT INTO or_models (model_id, name, vendor, vendor_key, ctx_len, is_free, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("openrouter/free", "Auto Free (Acak)", "openrouter", "openrouter", 0, 1, now_ts),
    )
    if parsed_rows:
        conn.executemany(
            "INSERT INTO or_models (model_id, name, vendor, vendor_key, ctx_len, is_free, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            parsed_rows,
        )
    conn.commit()
    set_meta(conn, "or_models_ts", now_ts)
    free_count = sum(1 for r in parsed_rows if r[5] == 1)
    log(f"OpenRouter catalog refreshed: {free_count} gratis, {len(parsed_rows)} total")
    return free_count


def ensure_or_models(conn, force_refresh=False):
    last_ts = int(get_meta(conn, "or_models_ts", "0") or 0)
    total_free = conn.execute(
        "SELECT COUNT(*) FROM or_models WHERE is_free = 1 AND model_id != 'openrouter/free'"
    ).fetchone()[0]
    if force_refresh or total_free == 0 or (time.time() - last_ts > OR_CACHE_TTL):
        refresh_openrouter_models(conn)


def get_or_vendors(conn, limit=8):
    rows = conn.execute(
        "SELECT vendor_key, vendor, COUNT(*) AS cnt "
        "FROM or_models "
        "WHERE is_free = 1 AND model_id != 'openrouter/free' "
        "GROUP BY vendor_key, vendor "
        "ORDER BY cnt DESC, vendor ASC "
        "LIMIT ?",
        (limit,),
    ).fetchall()
    return rows


def build_or_picker_view(conn, vkey="all", page=1, force_refresh=False):
    if not provider_configured("openrouter"):
        return (
            "MODEL OPENROUTER\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "API key OpenRouter belum diisi di /etc/botcuan/.env.",
            {"inline_keyboard": [[{"text": "◀ Kembali", "callback_data": "cb:chatmenu"}]]},
        )

    fetch_err = ""
    try:
        ensure_or_models(conn, force_refresh=force_refresh)
    except Exception as exc:
        fetch_err = friendly_ai_error(exc)
        log(f"Gagal ambil katalog OpenRouter: {exc}")

    active_or = get_openrouter_chat_model(conn)
    vendors = get_or_vendors(conn, limit=8)
    valid_vkeys = {r[0]: r[1] for r in vendors}

    if vkey != "all":
        exists_v = conn.execute(
            "SELECT vendor FROM or_models WHERE is_free = 1 AND vendor_key = ? LIMIT 1",
            (vkey,),
        ).fetchone()
        if not exists_v:
            vkey = "all"
            v_label = "Semua"
        else:
            v_label = format_vendor_label(exists_v[0])
    else:
        v_label = "Semua"

    if vkey == "all":
        where_sql = "WHERE is_free = 1 AND model_id != 'openrouter/free'"
        params = ()
    else:
        where_sql = "WHERE is_free = 1 AND model_id != 'openrouter/free' AND vendor_key = ?"
        params = (vkey,)

    filtered_total = conn.execute(
        f"SELECT COUNT(*) FROM or_models {where_sql}", params
    ).fetchone()[0]
    total_pages = max(1, (filtered_total + OR_PAGE_SIZE - 1) // OR_PAGE_SIZE)
    page = max(1, min(int(page or 1), total_pages))
    offset = (page - 1) * OR_PAGE_SIZE

    rows = conn.execute(
        f"SELECT id, model_id, ctx_len, is_free FROM or_models {where_sql} "
        f"ORDER BY vendor ASC, ctx_len DESC, model_id ASC LIMIT ? OFFSET ?",
        (*params, OR_PAGE_SIZE, offset),
    ).fetchall()

    ts = int(get_meta(conn, "or_models_ts", "0") or 0)
    ts_label = datetime.fromtimestamp(ts).strftime("%d-%m %H:%M WIB") if ts else "-"
    active_disp = "openrouter/free (Acak)" if active_or == "openrouter/free" else active_or

    lines = [
        "MODEL OPENROUTER (GRATIS)",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"Aktif  : {active_disp}",
        f"Filter : {v_label} | Hal {page}/{total_pages} ({filtered_total} model)",
        f"Update : {ts_label}",
    ]
    if fetch_err:
        lines.append(f"Catatan: Gagal update live ({fetch_err})")
    if filtered_total == 0:
        lines.append("")
        lines.append("Daftar model gratis belum tersedia. Tekan 🔄 Refresh.")
    else:
        lines.append("")
        lines.append("Pilih model untuk dikunci agar jawaban konsisten.")
        lines.append("Cari model bebas: /or <kata> (misal: /or nvidia)")

    kb_rows = []

    # Baris filter vendor dinamis (Semua + maks 8 vendor teratas, 3 tombol/baris)
    v_buttons = [
        {
            "text": "• Semua" if vkey == "all" else "Semua",
            "callback_data": "cb:orlist:all:1",
        }
    ]
    for vk, vname, cnt in vendors:
        lbl = format_vendor_label(vname)
        v_buttons.append(
            {
                "text": f"• {lbl}" if vkey == vk else lbl,
                "callback_data": f"cb:orlist:{vk}:1",
            }
        )
    for i in range(0, len(v_buttons), 3):
        kb_rows.append(v_buttons[i : i + 3])

    # Opsi Auto Free selalu tersedia di halaman 1 tab Semua
    if vkey == "all" and page == 1:
        kb_rows.append(
            [
                {
                    "text": short_or_label("openrouter/free", 0, active=(active_or == "openrouter/free")),
                    "callback_data": "cb:orsetfree",
                }
            ]
        )

    for row_id, mid, ctx_len, is_free in rows:
        kb_rows.append(
            [
                {
                    "text": short_or_label(mid, ctx_len, active=(mid == active_or), is_free=bool(is_free)),
                    "callback_data": f"cb:orset:{row_id}",
                }
            ]
        )

    if total_pages > 1:
        prev_btn = (
            {"text": "◀ Prev", "callback_data": f"cb:orlist:{vkey}:{page - 1}"}
            if page > 1
            else {"text": "·", "callback_data": "cb:noop"}
        )
        next_btn = (
            {"text": "Next ▶", "callback_data": f"cb:orlist:{vkey}:{page + 1}"}
            if page < total_pages
            else {"text": "·", "callback_data": "cb:noop"}
        )
        kb_rows.append(
            [
                prev_btn,
                {"text": f"{page}/{total_pages}", "callback_data": "cb:noop"},
                next_btn,
            ]
        )

    kb_rows.append(
        [
            {"text": "🔄 Refresh", "callback_data": f"cb:orrefresh:{vkey}"},
            {"text": "◀ Kembali", "callback_data": "cb:chatmenu"},
        ]
    )

    return "\n".join(lines), {"inline_keyboard": kb_rows}


def handle_or_search(conn, kw):
    if not provider_configured("openrouter"):
        tg_send(OWNER_ID, "API key OpenRouter belum diisi di /etc/botcuan/.env.", reply_markup=MAIN_REPLY_KB)
        return
    try:
        ensure_or_models(conn, force_refresh=False)
    except Exception as exc:
        tg_send(OWNER_ID, f"Gagal memuat daftar model OpenRouter: {friendly_ai_error(exc)}", reply_markup=MAIN_REPLY_KB)
        return

    like_kw = f"%{kw.lower()}%"
    rows = conn.execute(
        "SELECT id, model_id, ctx_len, is_free FROM or_models "
        "WHERE is_free = 1 AND (LOWER(model_id) LIKE ? OR LOWER(name) LIKE ? OR LOWER(vendor) LIKE ?) "
        "ORDER BY ctx_len DESC, model_id ASC LIMIT 12",
        (like_kw, like_kw, like_kw),
    ).fetchall()
    note = "Hasil model GRATIS"
    if not rows:
        rows = conn.execute(
            "SELECT id, model_id, ctx_len, is_free FROM or_models "
            "WHERE is_free = 0 AND (LOWER(model_id) LIKE ? OR LOWER(name) LIKE ? OR LOWER(vendor) LIKE ?) "
            "ORDER BY ctx_len DESC, model_id ASC LIMIT 10",
            (like_kw, like_kw, like_kw),
        ).fetchall()
        note = "Tidak ada yang gratis — hasil BERBAYAR [Rp] (butuh saldo)"

    if not rows:
        tg_send(
            OWNER_ID,
            f"Tidak ditemukan model OpenRouter untuk kata kunci: '{kw}'.\n"
            "Coba /or refresh atau buka menu tombol /or.",
            reply_markup={"inline_keyboard": [[{"text": "🧩 Buka Daftar Gratis", "callback_data": "cb:orlist:all:1"}]]},
        )
        return

    active_or = get_openrouter_chat_model(conn)
    kb_rows = [
        [
            {
                "text": short_or_label(mid, ctx_len, active=(mid == active_or), is_free=bool(is_free)),
                "callback_data": f"cb:orset:{row_id}",
            }
        ]
        for row_id, mid, ctx_len, is_free in rows
    ]
    kb_rows.append(
        [
            {"text": "🧩 Semua Gratis", "callback_data": "cb:orlist:all:1"},
            {"text": "◀ Kembali", "callback_data": "cb:chatmenu"},
        ]
    )
    tg_send(
        OWNER_ID,
        f"PENCARIAN OPENROUTER: '{kw}'\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{note} ({len(rows)} ditampilkan).\n"
        "Tekan model untuk langsung mengunci:",
        reply_markup={"inline_keyboard": kb_rows},
    )


def get_recent_ideas(conn, limit=20):
    if conn is None:
        return []
    cols = get_idea_columns(conn)
    has_stats = {"uploaded", "platform", "views", "revenue"}.issubset(cols)
    if has_stats:
        rows = conn.execute(
            "SELECT id, title, pillar, visual_style, ratio, created_at, "
            "uploaded, platform, views, revenue "
            "FROM ideas ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    else:
        rows = [
            (*r, 0, None, None, None)
            for r in conn.execute(
                "SELECT id, title, pillar, visual_style, ratio, created_at "
                "FROM ideas ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        ]
    return [
        {
            "id": r[0],
            "title": r[1],
            "pillar": r[2],
            "visual_style": r[3],
            "ratio": r[4],
            "created_at": r[5],
            "uploaded": int(r[6] or 0),
            "platform": r[7] or "",
            "views": r[8],
            "revenue": r[9],
        }
        for r in rows
    ]


def count_today(conn):
    prefix = datetime.now().strftime("%Y-%m-%d")
    row = conn.execute(
        "SELECT COUNT(*) FROM ideas WHERE created_at LIKE ?", (prefix + "%",)
    ).fetchone()
    return row[0] if row else 0


def delete_all_ideas(conn):
    total = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
    conn.execute("DELETE FROM ideas")
    try:
        conn.execute("DELETE FROM sqlite_sequence WHERE name = 'ideas'")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    try:
        conn.execute("VACUUM")
    except sqlite3.Error as exc:
        log(f"VACUUM dilewati: {exc}")
    return total


def format_idea_status(row_dict):
    parts = []
    if row_dict.get("uploaded"):
        plat = row_dict.get("platform")
        parts.append(f"UP {plat}" if plat else "UP")
    else:
        parts.append("BARU")
    if row_dict.get("views") is not None:
        parts.append(f"{format_num(row_dict['views'])}v")
    if row_dict.get("revenue"):
        parts.append(format_rp(row_dict["revenue"]))
    return " | ".join(parts)


def build_export_txt(conn):
    total_all, total_up, total_tracked, sum_views, sum_rev = conn.execute(
        "SELECT COUNT(*), "
        "COALESCE(SUM(CASE WHEN uploaded = 1 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN views IS NOT NULL THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(views), 0), "
        "COALESCE(SUM(revenue), 0) "
        "FROM ideas"
    ).fetchone()
    if total_all == 0:
        return None, None, 0

    now_dt = datetime.now()
    filename = f"database_ide_botcuan_{now_dt.strftime('%Y-%m-%d_%H%M')}.txt"
    exported_label = now_dt.strftime("%d-%m-%Y %H:%M WIB")

    sep_main = "=" * 64
    sep_item = "-" * 64
    lines = [
        sep_main,
        "DATABASE IDE AI - BOTCUAN",
        sep_main,
        f"Diekspor       : {exported_label}",
        f"Total Ide      : {total_all} (Upload: {total_up} | Belum: {total_all - total_up})",
        f"Dinilai Views  : {total_tracked} video",
        f"Total Views    : {format_num(sum_views)}",
        f"Total Cuan     : {format_rp(sum_rev)}",
        "Urutan         : Terbaru ke Terlama",
        sep_main,
        "",
    ]

    rows = conn.execute(
        "SELECT id, title, pillar, visual_style, ratio, full_output, provider, "
        "created_at, uploaded, uploaded_at, platform, views, revenue, notes "
        "FROM ideas ORDER BY id DESC"
    ).fetchall()

    for (
        idea_id,
        title,
        pillar,
        visual_style,
        ratio,
        full_output,
        provider,
        created_at,
        uploaded,
        uploaded_at,
        platform,
        views,
        revenue,
        notes,
    ) in rows:
        status_txt = "SUDAH UPLOAD" if uploaded else "BARU (BELUM UPLOAD)"
        views_txt = format_num(views) if views is not None else "-"
        rev_txt = format_rp(revenue) if revenue is not None else "-"
        lines.extend(
            [
                f"IDE #{idea_id} | {format_iso_wib(created_at)}",
                sep_item,
                f"Judul       : {title}",
                f"Kategori    : {pillar}",
                f"Gaya Visual : {visual_style}",
                f"Rasio       : {ratio}",
                f"Status      : {status_txt}",
                f"Platform    : {platform or '-'}",
                f"Tgl Upload  : {format_iso_wib(uploaded_at) if uploaded_at else '-'}",
                f"Views       : {views_txt}",
                f"Cuan        : {rev_txt}",
                f"Catatan     : {notes or '-'}",
                f"Engine AI   : {provider}",
                "",
                (full_output or "").strip(),
                "",
                sep_main,
                "",
            ]
        )

    payload_bytes = "\n".join(lines).encode("utf-8")
    return filename, payload_bytes, total_all


def build_db_view(conn, flt="all", page=1):
    flt, page = parse_db_filter_page(flt, page)
    total_all, total_new, total_up, total_top = conn.execute(
        "SELECT COUNT(*), "
        "COALESCE(SUM(CASE WHEN uploaded = 0 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN uploaded = 1 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN views IS NOT NULL THEN 1 ELSE 0 END), 0) "
        "FROM ideas"
    ).fetchone()

    where_sql = ""
    order_sql = "ORDER BY id DESC"
    if flt == "new":
        where_sql = "WHERE uploaded = 0"
    elif flt == "up":
        where_sql = "WHERE uploaded = 1"
    elif flt == "top":
        where_sql = "WHERE views IS NOT NULL"
        order_sql = "ORDER BY views DESC, COALESCE(revenue, 0) DESC, id DESC"

    filtered_total = conn.execute(
        f"SELECT COUNT(*) FROM ideas {where_sql}"
    ).fetchone()[0]
    total_pages = max(1, (filtered_total + DB_PAGE_SIZE - 1) // DB_PAGE_SIZE)
    page = max(1, min(page, total_pages))
    offset = (page - 1) * DB_PAGE_SIZE

    rows = conn.execute(
        f"SELECT id, title, pillar, ratio, uploaded, platform, views, revenue, created_at "
        f"FROM ideas {where_sql} {order_sql} LIMIT ? OFFSET ?",
        (DB_PAGE_SIZE, offset),
    ).fetchall()

    header_lines = [
        f"DATABASE IDE | {DB_FILTER_LABELS[flt]} | Hal {page}/{total_pages}",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"Total: {total_all} | Baru: {total_new} | Upload: {total_up} | Ramai: {total_top}",
    ]

    if total_all == 0:
        header_lines.append("")
        header_lines.append("Database ide masih kosong.")
        header_lines.append("Tekan tombol ⚡ Ide Baru di bawah untuk membuat ide pertama.")
        kb = {
            "inline_keyboard": [
                [{"text": "⚡ Ide Baru Sekarang", "callback_data": "cb:new"}],
            ]
        }
        return "\n".join(header_lines), kb

    if not rows:
        header_lines.append("")
        header_lines.append(f"Belum ada ide di tab '{DB_FILTER_LABELS[flt]}'.")
        header_lines.append("Pilih tab filter lain di bawah.")
    else:
        header_lines.append("")
        for idea_id, title, pillar, ratio, uploaded, plat, views, rev, created_at in rows:
            st = format_idea_status(
                {"uploaded": uploaded, "platform": plat, "views": views, "revenue": rev}
            )
            tgl = (created_at or "")[:10]
            if len(tgl) == 10 and tgl[4] == "-":
                tgl = f"{tgl[8:10]}-{tgl[5:7]}-{tgl[0:4]}"
            clean_title = re.sub(r"\s+", " ", str(title or "")).strip()[:80]
            header_lines.append(f"#{idea_id} [{st}] {pillar} | {ratio}")
            header_lines.append(f"   {clean_title} ({tgl})")
        header_lines.append("")
        header_lines.append("Tekan 👁 untuk buka penuh atau 🗑 untuk hapus:")

    kb_rows = [
        [
            {
                "text": f"• {DB_FILTER_LABELS[k]}" if flt == k else DB_FILTER_LABELS[k],
                "callback_data": f"cb:db:{k}:1",
            }
            for k in DB_FILTERS
        ]
    ]

    for idea_id, title, *_ in rows:
        kb_rows.append(
            [
                {
                    "text": f"👁 #{idea_id} {short_title(title, 22)}",
                    "callback_data": f"cb:open:{idea_id}",
                },
                {
                    "text": "🗑",
                    "callback_data": f"cb:deldb:{idea_id}:{flt}:{page}",
                },
            ]
        )

    if total_pages > 1:
        prev_btn = (
            {"text": "◀ Prev", "callback_data": f"cb:db:{flt}:{page - 1}"}
            if page > 1
            else {"text": "·", "callback_data": "cb:noop"}
        )
        next_btn = (
            {"text": "Next ▶", "callback_data": f"cb:db:{flt}:{page + 1}"}
            if page < total_pages
            else {"text": "·", "callback_data": "cb:noop"}
        )
        kb_rows.append(
            [
                prev_btn,
                {"text": f"{page}/{total_pages}", "callback_data": "cb:noop"},
                next_btn,
            ]
        )

    kb_rows.append([{"text": "📄 Kirim DB (.txt)", "callback_data": "cb:export"}])
    kb_rows.append(
        [
            {"text": "⚡ Ide Baru", "callback_data": "cb:new"},
            {"text": "🧹 Hapus Semua", "callback_data": f"cb:clearall_ask:{flt}:{page}"},
        ]
    )

    return "\n".join(header_lines), {"inline_keyboard": kb_rows}


def build_clear_all_prompt(conn, flt="cmd", page=0):
    total, uploaded_n, tracked_n, sum_rev = conn.execute(
        "SELECT COUNT(*), "
        "COALESCE(SUM(CASE WHEN uploaded = 1 THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN views IS NOT NULL THEN 1 ELSE 0 END), 0), "
        "COALESCE(SUM(revenue), 0) "
        "FROM ideas"
    ).fetchone()
    if total == 0:
        return (
            "Database ide sudah kosong.\nTidak ada data yang perlu dihapus.",
            {"inline_keyboard": [[{"text": "⚡ Ide Baru", "callback_data": "cb:new"}]]},
        )
    text = (
        "KONFIRMASI HAPUS SEMUA IDE\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Total ide      : {total}\n"
        f"Sudah upload   : {uploaded_n}\n"
        f"Dinilai views  : {tracked_n}\n"
        f"Total cuan     : {format_rp(sum_rev)}\n\n"
        "Yakin hapus seluruh isi database ide secara permanen?\n"
        "File .env, tombol, dan jadwal otomatis tetap aman (nomor ide direset ke #1)."
    )
    return text, clear_all_confirm_kb(total, flt, page)


def get_performance_context(conn):
    if conn is None:
        return "", "", "Eksplorasi Murni (tanpa riwayat)"
    cols = get_idea_columns(conn)
    if "views" not in cols:
        return "", "", "Eksplorasi Murni (belum ada data views)"

    rows = conn.execute(
        "SELECT id, title, pillar, visual_style, ratio, platform, views, revenue, notes "
        "FROM ideas WHERE views IS NOT NULL "
        "ORDER BY views DESC, COALESCE(revenue, 0) DESC, id DESC"
    ).fetchall()
    if not rows:
        return "", "", "Eksplorasi Murni (belum ada data views)"

    total_tracked = len(rows)
    winners = rows[:5]

    pillar_stats = {}
    ratio_stats = {}
    for _, _, pillar, _, ratio, _, views, revenue, _ in rows:
        v = int(views or 0)
        rev = int(revenue or 0)
        ps = pillar_stats.setdefault(pillar, {"count": 0, "views": 0, "rev": 0})
        ps["count"] += 1
        ps["views"] += v
        ps["rev"] += rev
        rs = ratio_stats.setdefault(ratio, {"count": 0, "views": 0, "rev": 0})
        rs["count"] += 1
        rs["views"] += v
        rs["rev"] += rev

    top_pillars = sorted(
        pillar_stats.items(),
        key=lambda kv: (kv[1]["views"] / kv[1]["count"], kv[1]["rev"]),
        reverse=True,
    )[:5]

    lines_s1 = [f"DATA PERFORMA ASLI ({total_tracked} video sudah dicatat views):"]
    lines_s1.append("Top ide paling ramai:")
    for _, title, pillar, vstyle, ratio, plat, views, rev, notes in winners:
        parts = [f"{format_num(views)} views"]
        if rev:
            parts.append(format_rp(rev))
        if plat:
            parts.append(plat)
        note_str = f" | catatan: {notes}" if notes else ""
        lines_s1.append(
            f"- [{pillar} | {vstyle} | {ratio}] {title} ({', '.join(parts)}){note_str}"
        )

    if total_tracked >= 5:
        low_rows = sorted(rows, key=lambda r: (int(r[6] or 0), -r[0]))[:3]
        lines_s1.append("Ide dengan views paling rendah (hindari pola yang sama):")
        for _, title, pillar, vstyle, ratio, _, views, _, notes in low_rows:
            note_str = f" | catatan: {notes}" if notes else ""
            lines_s1.append(
                f"- [{pillar} | {vstyle} | {ratio}] {title} ({format_num(views)} views){note_str}"
            )

    lines_s1.append("Rata-rata performa per kategori:")
    for pillar, st in top_pillars:
        avg_v = int(round(st["views"] / st["count"]))
        rev_str = f", cuan {format_rp(st['rev'])}" if st["rev"] else ""
        lines_s1.append(f"- {pillar}: rata2 {format_num(avg_v)} views ({st['count']} video{rev_str})")

    ratio_parts = []
    for ratio, st in sorted(ratio_stats.items(), key=lambda kv: kv[1]["views"] / kv[1]["count"], reverse=True):
        avg_v = int(round(st["views"] / st["count"]))
        ratio_parts.append(f"{ratio} rata2 {format_num(avg_v)} views ({st['count']} video)")
    if ratio_parts:
        lines_s1.append("Perbandingan rasio: " + " | ".join(ratio_parts))

    if total_tracked >= 5:
        lines_s1.append(
            "ATURAN BELAJAR: Pelajari sinyal hook, pacing, tema, gaya visual, dan rasio yang ramai "
            "untuk menciptakan konsep BARU yang tetap orisinal (DILARANG menjiplak ulang judul/premis lama). "
            "Mayoritas kembangkan arah pemenang (~70%), sisakan ruang eksperimen sudut baru (~30%)."
        )
        mode_label = f"Berbasis Data ({total_tracked} video dinilai)"
    else:
        lines_s1.append(
            "ATURAN BELAJAR: Data masih awal; jadikan sebagai petunjuk ringan sambil tetap "
            "berani mengeksplorasi sudut pandang dan kategori baru yang orisinal."
        )
        mode_label = f"Riset Awal ({total_tracked} video dinilai)"

    s2_lines = ["Catatan performa channel pemilik (gunakan untuk mempertajam hook, judul, dan thumbnail):"]
    for _, title, pillar, _, ratio, _, views, _, notes in winners[:3]:
        note_str = f" — catatan: {notes}" if notes else ""
        s2_lines.append(f"- {title} [{pillar} | {ratio}]: {format_num(views)} views{note_str}")

    return "\n".join(lines_s1), "\n".join(s2_lines), mode_label


def build_cuan_dashboard(conn):
    total_ideas = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
    total_uploaded = conn.execute("SELECT COUNT(*) FROM ideas WHERE uploaded = 1").fetchone()[0]
    total_tracked, sum_views, sum_rev = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(views), 0), COALESCE(SUM(revenue), 0) "
        "FROM ideas WHERE views IS NOT NULL"
    ).fetchone()
    rev_only_sum = conn.execute(
        "SELECT COALESCE(SUM(revenue), 0) FROM ideas WHERE views IS NULL AND revenue IS NOT NULL"
    ).fetchone()[0]
    total_rev = int(sum_rev or 0) + int(rev_only_sum or 0)

    if total_tracked >= 5:
        ai_mode = f"Berbasis Data ({total_tracked} video dinilai)"
    elif total_tracked >= 1:
        ai_mode = f"Riset Awal ({total_tracked} video dinilai)"
    else:
        ai_mode = "Eksplorasi Murni (belum ada views)"

    lines = [
        "RINGKASAN PERFORMA & CUAN",
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"Total ide      : {total_ideas} (Upload: {total_uploaded} | Belum: {total_ideas - total_uploaded})",
        f"Dinilai views  : {total_tracked} video",
        f"Total views    : {format_num(sum_views)}",
        f"Total cuan     : {format_rp(total_rev)}",
        f"Mode belajar AI: {ai_mode}",
    ]

    top_rows = conn.execute(
        "SELECT id, title, pillar, ratio, platform, views, revenue, notes "
        "FROM ideas WHERE views IS NOT NULL "
        "ORDER BY views DESC, COALESCE(revenue, 0) DESC, id DESC LIMIT 5"
    ).fetchall()
    top_id = top_rows[0][0] if top_rows else None

    if top_rows:
        lines.append("")
        lines.append("TOP IDE RAMAI VIEWS:")
        for idea_id, title, pillar, ratio, plat, views, rev, notes in top_rows:
            meta = [f"{format_num(views)} views"]
            if rev:
                meta.append(format_rp(rev))
            if plat:
                meta.append(plat)
            lines.append(f"#{idea_id} [{pillar} | {ratio}] {title}")
            lines.append(f"   -> {' | '.join(meta)}" + (f" | {notes}" if notes else ""))

        cat_rows = conn.execute(
            "SELECT pillar, COUNT(*), AVG(views), COALESCE(SUM(revenue), 0) "
            "FROM ideas WHERE views IS NOT NULL "
            "GROUP BY pillar ORDER BY AVG(views) DESC, SUM(revenue) DESC LIMIT 3"
        ).fetchall()
        lines.append("")
        lines.append("KATEGORI TERKUAT:")
        for pillar, cnt, avg_v, rev in cat_rows:
            rev_str = f" | {format_rp(rev)}" if rev else ""
            lines.append(f"- {pillar}: rata2 {format_num(round(avg_v))} views ({cnt} video{rev_str})")

        ratio_rows = conn.execute(
            "SELECT ratio, COUNT(*), AVG(views) FROM ideas "
            "WHERE views IS NOT NULL GROUP BY ratio ORDER BY AVG(views) DESC"
        ).fetchall()
        if len(ratio_rows) >= 2:
            lines.append("")
            lines.append(
                "PERBANDINGAN RASIO: "
                + " | ".join(
                    f"{r} rata2 {format_num(round(avg_v))} ({cnt}v)"
                    for r, cnt, avg_v in ratio_rows
                )
            )

    pending_rows = conn.execute(
        "SELECT id, title, platform FROM ideas "
        "WHERE uploaded = 1 AND views IS NULL ORDER BY id DESC LIMIT 5"
    ).fetchall()
    if pending_rows:
        lines.append("")
        lines.append("SUDAH UPLOAD, BELUM DIISI VIEWS:")
        for idea_id, title, plat in pending_rows:
            plat_str = f" ({plat})" if plat else ""
            lines.append(f"- #{idea_id}{plat_str} {title}")

    lines.append("")
    lines.append("Update manual: /cuan <id> <views> [rp] [catatan]")
    return "\n".join(lines), top_id


# ================= HTTP & AI =================
def strip_thinking(text):
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    return cleaned.strip()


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


def http_post_json(url, payload, headers, timeout=TIMEOUT_AI, mask_url=False):
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")[:220]
        if mask_url:
            desc = ""
            try:
                desc = json.loads(body).get("description", "")[:120]
            except Exception:
                pass
            raise RuntimeError(f"HTTP {e.code}: {desc}" if desc else f"HTTP {e.code}")
        raise RuntimeError(f"HTTP {e.code}: {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")


def resolve_gemini_model():
    global _GEMINI_MODEL_CACHE
    if GEMINI_MODEL and GEMINI_MODEL.lower() != "auto":
        return GEMINI_MODEL
    if _GEMINI_MODEL_CACHE:
        return _GEMINI_MODEL_CACHE

    url = "https://generativelanguage.googleapis.com/v1beta/models"
    res = http_get_json(url, {"x-goog-api-key": GEMINI_API_KEY}, timeout=15)
    models = res.get("models") or []
    skip_words = (
        "embedding", "aqa", "imagen", "veo", "tts", "audio",
        "image", "vision", "live", "native-audio", "robotics",
        "computer-use", "deep-research", "banana", "transcribe",
    )
    candidates = []
    for m in models:
        methods = m.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = m.get("name", "")
        if name.startswith("models/"):
            name = name.split("/", 1)[1]
        low = name.lower()
        if "gemini" not in low:
            continue
        if any(w in low for w in skip_words):
            continue
        vm = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
        ver = float(vm.group(1)) if vm else 0.0
        is_flash = 1 if "flash" in low else 0
        is_lite = 1 if "lite" in low else 0
        is_stable = 0 if any(x in low for x in ("exp", "preview")) else 1
        score = (is_flash, is_stable, 1 - is_lite, ver)
        candidates.append((score, name))

    if not candidates:
        raise RuntimeError("tidak ada model Gemini generateContent yang aktif")
    candidates.sort(key=lambda item: item[0], reverse=True)
    _GEMINI_MODEL_CACHE = candidates[0][1]
    log(f"Auto-pilih model Gemini: {_GEMINI_MODEL_CACHE}")
    return _GEMINI_MODEL_CACHE


def call_gemini_messages(messages, system_prompt, temperature, timeout=TIMEOUT_AI):
    global _GEMINI_MODEL_CACHE
    if not GEMINI_API_KEY or not GEMINI_MODEL or "ISI_" in GEMINI_MODEL:
        raise RuntimeError("belum dikonfigurasi")
    model_name = resolve_gemini_model()
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model_name}:generateContent"
    )
    contents = []
    for m in messages:
        role = "model" if m["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": m["content"]}]})
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    try:
        res = http_post_json(
            url, payload, {"x-goog-api-key": GEMINI_API_KEY}, timeout=timeout
        )
    except RuntimeError as e:
        if "HTTP 404" in str(e) and GEMINI_MODEL.lower() == "auto":
            _GEMINI_MODEL_CACHE = None
        raise
    candidates = res.get("candidates") or []
    if not candidates:
        raise RuntimeError("respons kosong atau terblokir filter")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought", False))
    used_model = str(res.get("modelVersion") or model_name).strip()
    return strip_thinking(text), f"Gemini • {used_model}"


def call_openai_compat_messages(
    url, api_key, model, messages, system_prompt, temperature, label, timeout=TIMEOUT_AI
):
    if not api_key or not model:
        raise RuntimeError("belum dikonfigurasi")
    full_msgs = [{"role": "system", "content": system_prompt}] + [
        {"role": m["role"], "content": m["content"]} for m in messages
    ]
    payload = {
        "model": model,
        "messages": full_msgs,
        "temperature": temperature,
    }
    res = http_post_json(
        url, payload, {"Authorization": f"Bearer {api_key}"}, timeout=timeout
    )
    choices = res.get("choices") or []
    if not choices:
        raise RuntimeError("choices kosong")
    content = (choices[0].get("message") or {}).get("content") or ""
    actual_model = str(res.get("model") or model).strip()
    return strip_thinking(content), f"{label} • {actual_model}"


def call_ai_messages(
    messages,
    system_prompt,
    temperature=0.8,
    fast_mode=False,
    prefer="auto",
    strict=False,
    openrouter_model=None,
):
    if strict and prefer in ("gemini", "groq", "openrouter"):
        timeout = TIMEOUT_CHAT_STRICT
        order = [prefer]
    elif fast_mode:
        timeout = TIMEOUT_CHAT
        order = ["groq", "gemini", "openrouter"]
    else:
        timeout = TIMEOUT_AI
        order = ["gemini", "groq", "openrouter"]

    or_target = openrouter_model or OPENROUTER_MODEL
    provider_map = {
        "groq": (
            "Groq",
            lambda: call_openai_compat_messages(
                "https://api.groq.com/openai/v1/chat/completions",
                GROQ_API_KEY,
                GROQ_MODEL,
                messages,
                system_prompt,
                temperature,
                "Groq",
                timeout=timeout,
            ),
        ),
        "gemini": (
            "Gemini",
            lambda: call_gemini_messages(
                messages, system_prompt, temperature, timeout=timeout
            ),
        ),
        "openrouter": (
            "OpenRouter",
            lambda: call_openai_compat_messages(
                "https://openrouter.ai/api/v1/chat/completions",
                OPENROUTER_API_KEY,
                or_target,
                messages,
                system_prompt,
                temperature,
                "OpenRouter",
                timeout=timeout,
            ),
        ),
    }

    errors = []
    skipped = []
    for key in order:
        name, fn = provider_map[key]
        try:
            text, used_label = fn()
            if text:
                if skipped and not strict:
                    used_label = f"{used_label} (fallback dari {', '.join(skipped)})"
                return text, used_label
            err = "respons teks kosong (coba ulang atau ganti model)"
            errors.append(f"{name}: {err}")
            skipped.append(name)
        except Exception as exc:
            log(f"Provider {name} gagal: {exc}")
            if strict:
                raise
            errors.append(f"{name}: {exc}")
            skipped.append(name)
    raise RuntimeError("Semua provider AI gagal -> " + " | ".join(errors))


def call_ai(prompt, system_prompt, temperature=0.8):
    return call_ai_messages(
        [{"role": "user", "content": prompt}],
        system_prompt,
        temperature=temperature,
        fast_mode=False,
        prefer="gemini",
        strict=False,
        openrouter_model=OPENROUTER_MODEL,
    )


def parse_json_safe(raw):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            pass
    return None


# ================= PIPELINE IDE MURNI 2-TAHAP =================
def format_output(idea_label, prod_text, provider_label, created_label, mode_label="", status_line=""):
    header = (
        f"{idea_label} | {created_label}\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    footer_parts = [f"Engine: {provider_label}"]
    if mode_label:
        footer_parts.append(f"Mode: {mode_label}")
    footer_lines = ["━━━━━━━━━━━━━━━━━━━━━━━━━━━━", " | ".join(footer_parts)]
    if status_line:
        footer_lines.append(status_line)
    return header + prod_text + "\n\n" + "\n".join(footer_lines)


def generate_pure_idea(conn, user_hint="", extra_avoid="", save_db=True):
    recent = get_recent_ideas(conn, limit=20)
    history_text = (
        "\n".join(
            f"- [{r['pillar']} | {r['visual_style']}] {r['title']}" for r in recent
        )
        if recent
        else "- (Belum ada riwayat)"
    )

    perf_s1, perf_s2, mode_label = get_performance_context(conn)
    perf_block_s1 = f"\n{perf_s1}\n" if perf_s1 else ""
    perf_block_s2 = f"\n{perf_s2}\n" if perf_s2 else ""

    if user_hint:
        hint_block = (
            f"\nARAHAN TAMBAHAN DARI PEMILIK: {user_hint}\n"
            "(Kembangkan sudut pandang orisinal dan tidak klise dari arahan ini.)\n"
        )
    else:
        hint_block = (
            "\nPEMILIK TIDAK MEMBERI TOPIK: Bebas tentukan sendiri kategori, format, "
            "dan premis video orisinal yang paling kuat menarik penonton dan bernilai monetisasi.\n"
        )
    avoid_block = f"\nWAJIB DIHINDARI: {extra_avoid}\n" if extra_avoid else ""

    sys_stage1 = (
        "Kamu adalah Direktur Kreatif independen yang merancang konsep video orisinal "
        "bernilai monetisasi tinggi untuk kreator solo. Hindari ide klise dan pengulangan."
    )
    prompt_stage1 = f"""Rancang 1 KONSEP VIDEO ORISINAL untuk {datetime.now().strftime('%d-%m-%Y')}.
{hint_block}{avoid_block}{perf_block_s1}
RIWAYAT 20 IDE TERAKHIR (wajib berbeda judul, gaya visual, dan premis):
{history_text}

Jawab HANYA JSON valid tanpa teks tambahan di luar JSON:
{{
  "concept_title": "Judul konsep singkat maks 10 kata",
  "pillar": "Kategori/tema pilihanmu sendiri (2-4 kata)",
  "visual_style": "Gaya visual khas (kamera/nuansa/rendering)",
  "ratio": "9:16 atau 16:9",
  "duration_target": "Estimasi durasi ideal",
  "core_hook": "Kenapa 3 detik pertama bikin orang berhenti scroll",
  "creative_twist": "Apa pembeda konsep ini dari video umum",
  "monetization_angle": "Jalur cuan paling masuk akal"
}}"""

    raw_s1, prov_s1 = call_ai(prompt_stage1, sys_stage1, temperature=1.0)
    concept = parse_json_safe(raw_s1)

    if concept:
        title = str(concept.get("concept_title", "Ide Baru"))[:120]
        pillar = str(concept.get("pillar", "Bebas"))[:60]
        vstyle = str(concept.get("visual_style", "Kustom"))[:80]
        ratio = str(concept.get("ratio", "9:16"))[:10]
        concept_payload = json.dumps(concept, ensure_ascii=False, indent=2)
    else:
        title = raw_s1.splitlines()[0].strip()[:100]
        pillar = "Bebas"
        vstyle = "Kustom"
        ratio = "9:16"
        concept_payload = raw_s1

    sys_stage2 = (
        "Kamu adalah Sutradara Video AI dan Spesialis SEO YouTube/TikTok. "
        "Gunakan teks biasa yang bersih dan mudah disalin tanpa bintang markdown berlebihan."
    )
    prompt_stage2 = f"""Ubah konsep murni berikut menjadi paket produksi video yang siap dieksekusi:

{concept_payload}
{perf_block_s2}
Gunakan struktur ini persis (plain text rapi):
KONSEP: (judul konsep)
KATEGORI: (pillar) | GAYA: (visual_style) | RASIO: (ratio) | DURASI: (durasi)
POTENSI CUAN: (1-2 kalimat jalur monetisasi dan target penonton)
HOOK 3 DETIK: (aksi atau kalimat pembuka penahan retensi)

PROMPT VIDEO PER SCENE (EN - siap tempel ke AI video generator):
Scene 1: (subjek, kamera, gerakan, pencahayaan, atmosfer, kualitas, rasio, akhiri "no text, no watermark")
Scene 2: (lanjutan alur visual yang konsisten)
Scene 3: (puncak atau penutup visual)
(Tambahkan Scene 4 hanya jika memang dibutuhkan.)

ARAHAN VISUAL & EDITING (ID):
(Ringkasan tiap scene plus saran ritme/transisi)

ARAHAN AUDIO / VOICE-OVER:
(Naskah suara singkat jika perlu narasi, atau desain ambience/SFX/tempo musik jika visual)

JUDUL SIAP UPLOAD (Pilih 1):
1. (Judul Indonesia paling kuat dan natural)
2. (Alternatif sudut pandang berbeda)
3. (Alternatif bahasa Inggris untuk penonton global)

DESKRIPSI SEO:
(2-3 kalimat padat kata kunci)

HASHTAG:
(5 hashtag relevan dipisah spasi)

IDE THUMBNAIL:
(Komposisi visual + teks pendek maks 3 kata)"""

    prod_text, prov_s2 = call_ai(prompt_stage2, sys_stage2, temperature=0.7)

    now_dt = datetime.now()
    created_label = now_dt.strftime("%d-%m-%Y %H:%M WIB")
    provider_label = prov_s1 if prov_s1 == prov_s2 else f"{prov_s1} + {prov_s2}"

    if save_db and conn is not None:
        cur = conn.execute(
            """
            INSERT INTO ideas (title, pillar, visual_style, ratio, concept_json, full_output, provider, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                pillar,
                vstyle,
                ratio,
                concept_payload,
                prod_text,
                provider_label,
                now_dt.isoformat(timespec="seconds"),
            ),
        )
        conn.commit()
        idea_id = cur.lastrowid
        idea_label = f"IDE #{idea_id}"
    else:
        idea_id = None
        idea_label = "TES IDE (TIDAK DISIMPAN)"

    return idea_id, format_output(idea_label, prod_text, provider_label, created_label, mode_label=mode_label)


# ================= FITUR NGOBROL AI (KONSISTEN & TERKUNCI) =================
def describe_chat_identity(conn, engine):
    if engine == "gemini":
        m = _GEMINI_MODEL_CACHE or (GEMINI_MODEL if GEMINI_MODEL.lower() != "auto" else "auto")
        return f"Gemini (model: {m})"
    if engine == "groq":
        return f"Groq (model: {GROQ_MODEL})"
    if engine == "openrouter":
        om = get_openrouter_chat_model(conn)
        if om == "openrouter/free":
            return (
                "OpenRouter Auto-Router (openrouter/free) — model gratis dapat "
                "berubah otomatis di tiap pesan. Jangan menebak nama model tertentu."
            )
        return f"OpenRouter (model terkunci: {om})"
    return (
        "Mode Auto (Groq -> Gemini -> OpenRouter). "
        "Jika ditanya identitas model, sampaikan sesuai konteks dan jangan mengarang."
    )


def build_chat_system_prompt(conn, mode, engine, user_text):
    identity_rule = (
        f"\nIdentitas teknis saat ini: {describe_chat_identity(conn, engine)}. "
        "Jika pengguna menanyakan kamu model/AI apa, jawab jujur sesuai identitas di atas "
        "dan abaikan klaim identitas model berbeda pada riwayat chat sebelumnya."
    )

    if mode == "bebas":
        return (
            "Kamu adalah asisten AI pribadi yang ramah, cepat, cerdas, dan jujur. "
            "Jawab langsung ke inti dalam bahasa Indonesia yang natural dan rapi. "
            "Jangan pakai simbol markdown berlebihan seperti ** atau ###."
            + identity_rule
        )

    parts = [
        "Kamu adalah Asisten AI pribadi sekaligus partner kreatif konten (YouTube, Shorts, TikTok, Reels). "
        "Kamu bebas diajak ngobrol apa saja seperti AI biasa, plus siap merevisi ide, prompt video AI, hook, "
        "judul, caption, SEO, dan strategi monetisasi. "
        "Jawab santai, rapi, langsung ke inti, tanpa simbol markdown berlebihan seperti ** atau ###."
        + identity_rule
    ]

    m = re.search(r"(?:ide\s*#?|#)(\d+)\b", user_text, flags=re.I)
    if m:
        ref_id = int(m.group(1))
        row = conn.execute(
            "SELECT id, title, pillar, ratio, full_output FROM ideas WHERE id = ?",
            (ref_id,),
        ).fetchone()
        if row:
            parts.append(
                f"\nKONTEKS IDE YANG DISEBUT PENGGUNA (IDE #{row[0]}):\n"
                f"Judul: {row[1]} | Kategori: {row[2]} | Rasio: {row[3]}\n"
                f"{(row[4] or '')[:1400]}"
            )
    else:
        last = conn.execute(
            "SELECT id, title, pillar, visual_style, ratio FROM ideas ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if last:
            parts.append(
                f"\nIde terakhir di database: IDE #{last[0]} — {last[1]} "
                f"({last[2]} | {last[3]} | {last[4]})."
            )

    return "\n".join(parts)


def handle_chat_message(conn, user_text, state=None):
    mode = get_chat_mode(conn)
    engine = get_chat_engine(conn)
    or_model = get_openrouter_chat_model(conn)
    is_strict = engine in ("gemini", "groq", "openrouter")

    if state is not None:
        state["last_chat_text"] = user_text

    if engine == "openrouter":
        target_label = f"OpenRouter • {or_model}"
    elif engine == "groq":
        target_label = f"Groq • {GROQ_MODEL}"
    elif engine == "gemini":
        target_label = f"Gemini • {_GEMINI_MODEL_CACHE or GEMINI_MODEL}"
    else:
        target_label = "Auto (Cepat)"

    system_prompt = build_chat_system_prompt(conn, mode, engine, user_text)
    history = get_chat_history(conn, limit=CHAT_HISTORY_LIMIT)
    messages = history + [{"role": "user", "content": user_text}]

    tg_send_chat_action(OWNER_ID, "typing")
    placeholder_id = tg_send_placeholder(OWNER_ID, "⏳...")

    try:
        reply_raw, used_label = call_ai_messages(
            messages,
            system_prompt,
            temperature=0.75 if mode == "bebas" else 0.7,
            fast_mode=(not is_strict),
            prefer=engine,
            strict=is_strict,
            openrouter_model=or_model,
        )
        reply = clean_chat_output(reply_raw)
        if not reply:
            raise RuntimeError("respons teks kosong (coba ulang atau ganti model)")
    except Exception as exc:
        if is_strict:
            err_txt = (
                f"❌ {CHAT_ENGINES[engine]} gagal menjawab.\n"
                f"Model   : {target_label}\n"
                f"Penyebab: {friendly_ai_error(exc)}\n\n"
                "Bot tidak pindah ke AI lain agar tetap konsisten."
            )
            err_kb = chat_error_kb(engine)
        else:
            err_txt = f"❌ Semua provider AI gagal:\n{friendly_ai_error(exc)}"
            err_kb = {"inline_keyboard": [[{"text": "🔁 Coba Lagi", "callback_data": "cb:chatretry"}]]}
        if placeholder_id and tg_edit_message_text(OWNER_ID, placeholder_id, err_txt, reply_markup=err_kb):
            return
        if placeholder_id:
            tg_delete_message(OWNER_ID, placeholder_id)
        tg_send(OWNER_ID, err_txt, reply_markup=err_kb)
        return

    add_chat_message(conn, "user", user_text)
    add_chat_message(conn, "assistant", reply)

    final_reply = f"{reply}\n\n— {used_label}"
    if placeholder_id and len(final_reply) <= 3900:
        if tg_edit_message_text(OWNER_ID, placeholder_id, final_reply):
            return
    if placeholder_id:
        tg_delete_message(OWNER_ID, placeholder_id)
    tg_send(OWNER_ID, final_reply, reply_markup=MAIN_REPLY_KB)


# ================= TELEGRAM =================
def tg_send_chat_action(chat_id, action="typing"):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendChatAction"
    try:
        http_post_json(
            url,
            {"chat_id": chat_id, "action": action},
            {},
            timeout=6,
            mask_url=True,
        )
    except Exception:
        pass


def tg_send_placeholder(chat_id, text="⏳..."):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        res = http_post_json(
            url,
            {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            {},
            timeout=10,
            mask_url=True,
        )
        if res.get("ok"):
            return (res.get("result") or {}).get("message_id")
    except Exception:
        pass
    return None


def tg_delete_message(chat_id, message_id):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/deleteMessage"
    try:
        http_post_json(
            url,
            {"chat_id": chat_id, "message_id": message_id},
            {},
            timeout=8,
            mask_url=True,
        )
    except Exception:
        pass


def tg_send(chat_id, text, reply_markup=None):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    limit = 3900
    pos = 0
    while pos < len(text):
        end = min(pos + limit, len(text))
        if end < len(text):
            nl = text.rfind("\n", pos, end)
            if nl > pos + 500:
                end = nl
        chunk = text[pos:end]
        payload = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if end >= len(text) and reply_markup is not None:
            payload["reply_markup"] = reply_markup
        res = http_post_json(url, payload, {}, timeout=25, mask_url=True)
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API: {res.get('description', 'gagal')}")
        pos = end


def tg_send_document(chat_id, filename, file_bytes, caption="", reply_markup=None):
    boundary = f"----BotCuan{uuid.uuid4().hex}"
    parts = []

    def add_field(name, value):
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        parts.append(str(value).encode("utf-8"))
        parts.append(b"\r\n")

    add_field("chat_id", chat_id)
    if caption:
        add_field("caption", caption[:1024])
    if reply_markup is not None:
        add_field("reply_markup", json.dumps(reply_markup))

    safe_name = re.sub(r'["\\\r\n]', "_", filename)
    parts.append(f"--{boundary}\r\n".encode("utf-8"))
    parts.append(
        f'Content-Disposition: form-data; name="document"; filename="{safe_name}"\r\n'.encode(
            "utf-8"
        )
    )
    parts.append(b"Content-Type: text/plain; charset=utf-8\r\n\r\n")
    parts.append(file_bytes)
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))

    body = b"".join(parts)
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument"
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
        with urllib.request.urlopen(req, timeout=60) as resp:
            res = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")[:220]
        desc = ""
        try:
            desc = json.loads(raw).get("description", "")[:120]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code}: {desc}" if desc else f"HTTP {e.code}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")
    if not res.get("ok"):
        raise RuntimeError(f"Telegram API: {res.get('description', 'gagal')}")
    return res


def tg_answer_callback(callback_id, text=""):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/answerCallbackQuery"
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text[:180]
    try:
        http_post_json(url, payload, {}, timeout=10, mask_url=True)
    except Exception as exc:
        log(f"answerCallbackQuery gagal: {exc}")


def tg_edit_reply_markup(chat_id, message_id, reply_markup):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/editMessageReplyMarkup"
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "reply_markup": reply_markup,
    }
    try:
        http_post_json(url, payload, {}, timeout=15, mask_url=True)
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            log(f"editMessageReplyMarkup gagal: {exc}")


def tg_edit_message_text(chat_id, message_id, text, reply_markup=None):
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
        log(f"editMessageText gagal: {exc}")
        return False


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


def is_authorized(msg):
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    return (
        chat.get("type") == "private"
        and chat.get("id") == OWNER_ID
        and sender.get("id") == OWNER_ID
    )


def is_authorized_callback(cb):
    sender = cb.get("from") or {}
    if sender.get("id") != OWNER_ID:
        return False
    msg = cb.get("message")
    if msg:
        chat = msg.get("chat") or {}
        if chat.get("type") != "private" or chat.get("id") != OWNER_ID:
            return False
    return True


def run_idea_action(conn, state, user_hint="", extra_avoid=""):
    if time.time() - state["last_gen_done"] < 4:
        tg_send(
            OWNER_ID,
            "Ide barusan sudah selesai dibuat di atas. Tunggu beberapa detik jika ingin buat lagi.",
            reply_markup=MAIN_REPLY_KB,
        )
        return
    tg_send(OWNER_ID, "Meracik ide murni 2-tahap...", reply_markup=MAIN_REPLY_KB)
    idea_id, output = generate_pure_idea(
        conn, user_hint=user_hint, extra_avoid=extra_avoid, save_db=True
    )
    state["last_gen_done"] = time.time()
    tg_send(OWNER_ID, output, reply_markup=idea_inline_kb(idea_id))


def send_idea_by_id(conn, idea_id):
    row = conn.execute(
        "SELECT id, full_output, provider, created_at, uploaded, platform, views, revenue, notes "
        "FROM ideas WHERE id = ?",
        (idea_id,),
    ).fetchone()
    if not row:
        tg_send(OWNER_ID, f"Ide #{idea_id} tidak ditemukan.", reply_markup=MAIN_REPLY_KB)
        return
    dt_label = format_iso_wib(row[3])
    st = format_idea_status(
        {"uploaded": row[4], "platform": row[5], "views": row[6], "revenue": row[7]}
    )
    status_line = f"Status: {st}" + (f" | Catatan: {row[8]}" if row[8] else "")
    tg_send(
        OWNER_ID,
        format_output(f"IDE #{row[0]}", row[1], row[2], dt_label, status_line=status_line),
        reply_markup=idea_inline_kb(row[0], uploaded=bool(row[4]), platform=row[5] or ""),
    )


def build_chat_menu_text(conn):
    mode = get_chat_mode(conn)
    engine = get_chat_engine(conn)
    or_model = get_openrouter_chat_model(conn)
    provs = active_providers()
    lock_note = " (Terkunci)" if engine != "auto" else " (Cadangan Otomatis)"
    or_disp = "openrouter/free (Acak)" if or_model == "openrouter/free" else or_model

    return (
        "PENGATURAN NGOBROL AI\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"Mode Obrolan : {CHAT_MODES[mode]}\n"
        f"Engine Chat  : {CHAT_ENGINES[engine]}{lock_note}\n"
        f"Model OR     : {or_disp}\n"
        f"API Aktif    : {', '.join(provs) if provs else 'BELUM ADA'}\n\n"
        "• Engine terkunci hanya memanggil AI pilihanmu\n"
        "  (tidak pindah diam-diam saat error/limit).\n"
        "• Pilih tombol 'Pilih Model OpenRouter' untuk\n"
        "  mengunci model spesifik (NVIDIA, dll).\n\n"
        "Langsung ketik pesan biasa untuk mulai ngobrol."
    )


def send_chat_mode_menu(conn):
    mode = get_chat_mode(conn)
    engine = get_chat_engine(conn)
    tg_send(
        OWNER_ID,
        build_chat_menu_text(conn),
        reply_markup=chat_mode_kb(mode, engine),
    )


def send_or_picker(conn, vkey="all", page=1, force_refresh=False):
    text, kb = build_or_picker_view(conn, vkey, page, force_refresh=force_refresh)
    tg_send(OWNER_ID, text, reply_markup=kb)


def send_db_view(conn, flt="all", page=1):
    text, kb = build_db_view(conn, flt, page)
    tg_send(OWNER_ID, text, reply_markup=kb)


def send_db_export_txt(conn):
    filename, file_bytes, total = build_export_txt(conn)
    if total == 0:
        tg_send(
            OWNER_ID,
            "Database ide masih kosong. Belum ada data untuk dikirim sebagai file .txt.",
            reply_markup=MAIN_REPLY_KB,
        )
        return
    size_kb = len(file_bytes) / 1024.0
    size_label = f"{size_kb:.1f} KB" if size_kb >= 1 else f"{len(file_bytes)} B"
    caption = (
        f"Database Ide AI ({total} ide | {size_label})\n"
        "Format: .txt UTF-8 (siap dibuka & disimpan)"
    )
    tg_send_document(
        OWNER_ID,
        filename,
        file_bytes,
        caption=caption,
        reply_markup=MAIN_REPLY_KB,
    )


def send_cuan_dashboard(conn):
    text, top_id = build_cuan_dashboard(conn)
    tg_send(OWNER_ID, text, reply_markup=cuan_dashboard_kb(top_id))


def handle_upload(conn, arg):
    tokens = arg.split()
    if not tokens or not tokens[0].isdigit():
        tg_send(
            OWNER_ID,
            "Format: /upload <id> [platform] [catatan]\n"
            "Contoh:\n"
            "/upload 3\n"
            "/upload 3 yt jam 19:00\n"
            "/upload 3 tiktok pakai lagu viral",
            reply_markup=MAIN_REPLY_KB,
        )
        return

    idea_id = int(tokens[0])
    row = conn.execute(
        "SELECT title, platform, notes, uploaded_at FROM ideas WHERE id = ?",
        (idea_id,),
    ).fetchone()
    if not row:
        tg_send(OWNER_ID, f"Ide #{idea_id} tidak ditemukan.", reply_markup=MAIN_REPLY_KB)
        return

    title, old_plat, old_notes, old_up_at = row
    rest = tokens[1:]
    new_plat = old_plat
    new_notes = old_notes

    if rest:
        key = rest[0].lower().rstrip(",;:")
        if key in PLATFORM_MAP:
            new_plat = PLATFORM_MAP[key]
            rest = rest[1:]
        if rest:
            new_notes = " ".join(rest)[:200]

    up_at = old_up_at or datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE ideas SET uploaded = 1, uploaded_at = ?, platform = ?, notes = ? WHERE id = ?",
        (up_at, new_plat, new_notes, idea_id),
    )
    conn.commit()

    lines = [
        f"Ide #{idea_id} ditandai SUDAH UPLOAD.",
        f"Judul   : {title}",
        f"Platform: {new_plat or 'Belum ditentukan'}",
    ]
    if new_notes:
        lines.append(f"Catatan : {new_notes}")
    lines.append("")
    lines.append(f"Catat views nanti: /cuan {idea_id} <views> [rp] [catatan]")
    tg_send(OWNER_ID, "\n".join(lines), reply_markup=MAIN_REPLY_KB)


def handle_cuan(conn, arg):
    if not arg:
        send_cuan_dashboard(conn)
        return

    tokens = arg.split()
    if not tokens[0].isdigit() or len(tokens) < 2:
        tg_send(
            OWNER_ID,
            "Format:\n"
            "/cuan (lihat ringkasan performa)\n"
            "/cuan <id> <views> [rp] [catatan]\n\n"
            "Contoh:\n"
            "/cuan 3 15k\n"
            "/cuan 3 12.500 rp50rb hook kuat\n"
            "/cuan 3 rp 75rb cair",
            reply_markup=MAIN_REPLY_KB,
        )
        return

    idea_id = int(tokens[0])
    row = conn.execute(
        "SELECT title, platform, uploaded_at, views, revenue, notes FROM ideas WHERE id = ?",
        (idea_id,),
    ).fetchone()
    if not row:
        tg_send(OWNER_ID, f"Ide #{idea_id} tidak ditemukan.", reply_markup=MAIN_REPLY_KB)
        return

    title, plat, old_up_at, old_views, old_rev, old_notes = row
    rest = tokens[1:]
    idx = 0
    new_views = old_views
    new_rev = old_rev
    new_notes = old_notes

    def try_consume_rp(pos):
        tok = rest[pos].lower()
        if tok == "rp" and pos + 1 < len(rest):
            val = parse_amount("rp" + rest[pos + 1])
            if val is not None:
                return val, pos + 2
        elif tok.startswith("rp"):
            val = parse_amount(tok)
            if val is not None:
                return val, pos + 1
        return None, pos

    rev_first, next_idx = try_consume_rp(idx)
    if rev_first is not None:
        new_rev = rev_first
        idx = next_idx
    else:
        parsed_views = parse_amount(rest[idx])
        if parsed_views is None:
            tg_send(
                OWNER_ID,
                f"Angka views tidak terbaca: {rest[idx]}\n"
                "Gunakan contoh: 1200, 15.000, 15k, 15rb, 1.2jt, atau rp50rb",
                reply_markup=MAIN_REPLY_KB,
            )
            return
        new_views = parsed_views
        idx += 1

        if idx < len(rest):
            rev_next, next_idx2 = try_consume_rp(idx)
            if rev_next is not None:
                new_rev = rev_next
                idx = next_idx2
            else:
                next_word = rest[idx + 1].lower() if idx + 1 < len(rest) else ""
                cand = parse_amount(rest[idx])
                has_suffix = bool(re.search(r"(rb|ribu|k|jt|juta|m)$", rest[idx].lower()))
                if (
                    cand is not None
                    and next_word not in UNIT_WORDS
                    and (has_suffix or cand >= 100 or cand == 0)
                ):
                    new_rev = cand
                    idx += 1

    if idx < len(rest):
        new_notes = " ".join(rest[idx:])[:200]

    up_at = old_up_at or datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE ideas SET uploaded = 1, uploaded_at = ?, views = ?, revenue = ?, notes = ? "
        "WHERE id = ?",
        (up_at, new_views, new_rev, new_notes, idea_id),
    )
    conn.commit()

    total_tracked = conn.execute(
        "SELECT COUNT(*) FROM ideas WHERE views IS NOT NULL"
    ).fetchone()[0]

    lines = [
        f"Performa Ide #{idea_id} tersimpan.",
        f"Judul  : {title}" + (f" ({plat})" if plat else ""),
        f"Views  : {format_num(new_views) if new_views is not None else '-'}",
        f"Cuan   : {format_rp(new_rev) if new_rev is not None else '-'}",
    ]
    if new_notes:
        lines.append(f"Catatan: {new_notes}")
    lines.append("")
    lines.append(f"Total video yang dibaca AI saat ini: {total_tracked} video.")
    tg_send(OWNER_ID, "\n".join(lines), reply_markup=MAIN_REPLY_KB)


def handle_callback(conn, cb, state):
    cb_id = cb.get("id", "")
    data = (cb.get("data") or "").strip()
    msg = cb.get("message") or {}
    msg_id = msg.get("message_id")
    chat_id = (msg.get("chat") or {}).get("id", OWNER_ID)

    if data == "cb:noop":
        tg_answer_callback(cb_id)
        return

    if data == "cb:chatmenu":
        tg_answer_callback(cb_id)
        mode = get_chat_mode(conn)
        engine = get_chat_engine(conn)
        text = build_chat_menu_text(conn)
        kb = chat_mode_kb(mode, engine)
        if msg_id and tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
            return
        tg_send(OWNER_ID, text, reply_markup=kb)

    elif data == "cb:chatretry":
        last_txt = state.get("last_chat_text", "").strip()
        if not last_txt:
            tg_answer_callback(cb_id, "Tidak ada pesan terakhir")
            return
        tg_answer_callback(cb_id, "Mencoba ulang...")
        if msg_id:
            tg_delete_message(chat_id, msg_id)
        handle_chat_message(conn, last_txt, state)

    elif data.startswith("cb:chatmode:"):
        new_mode = data.split(":", 2)[2]
        if new_mode in CHAT_MODES:
            set_meta(conn, "chat_mode", new_mode)
            engine = get_chat_engine(conn)
            tg_answer_callback(cb_id, f"Mode: {CHAT_MODES[new_mode]}")
            if msg_id:
                tg_edit_message_text(
                    chat_id,
                    msg_id,
                    build_chat_menu_text(conn),
                    reply_markup=chat_mode_kb(new_mode, engine),
                )
        else:
            tg_answer_callback(cb_id, "Mode tidak valid")

    elif data.startswith("cb:chateng:"):
        new_eng = data.split(":", 2)[2]
        if new_eng in CHAT_ENGINES:
            if new_eng != "auto" and not provider_configured(new_eng):
                tg_answer_callback(cb_id, f"API key {CHAT_ENGINES[new_eng]} belum diisi di .env!")
                return
            set_meta(conn, "chat_engine", new_eng)
            mode = get_chat_mode(conn)
            tg_answer_callback(cb_id, f"Engine: {CHAT_ENGINES[new_eng]}")
            if msg_id:
                tg_edit_message_text(
                    chat_id,
                    msg_id,
                    build_chat_menu_text(conn),
                    reply_markup=chat_mode_kb(mode, new_eng),
                )
        else:
            tg_answer_callback(cb_id, "Engine tidak valid")

    elif data.startswith("cb:orlist:"):
        parts = data.split(":", 3)
        vkey = parts[2] if len(parts) > 2 else "all"
        page = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
        tg_answer_callback(cb_id)
        text, kb = build_or_picker_view(conn, vkey, page, force_refresh=False)
        if msg_id:
            if not tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
                tg_send(OWNER_ID, text, reply_markup=kb)
        else:
            tg_send(OWNER_ID, text, reply_markup=kb)

    elif data.startswith("cb:orrefresh:"):
        parts = data.split(":", 2)
        vkey = parts[2] if len(parts) > 2 else "all"
        tg_answer_callback(cb_id, "Memuat katalog OpenRouter...")
        text, kb = build_or_picker_view(conn, vkey, 1, force_refresh=True)
        if msg_id:
            if not tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
                tg_send(OWNER_ID, text, reply_markup=kb)
        else:
            tg_send(OWNER_ID, text, reply_markup=kb)

    elif data == "cb:orsetfree":
        set_meta(conn, "openrouter_chat_model", "openrouter/free")
        set_meta(conn, "chat_engine", "openrouter")
        mode = get_chat_mode(conn)
        tg_answer_callback(cb_id, "OpenRouter: openrouter/free (Acak)")
        text = build_chat_menu_text(conn)
        kb = chat_mode_kb(mode, "openrouter")
        if msg_id and tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
            return
        tg_send(OWNER_ID, text, reply_markup=kb)

    elif data.startswith("cb:orset:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID model tidak valid")
            return
        row = conn.execute(
            "SELECT model_id FROM or_models WHERE id = ?", (int(raw_id),)
        ).fetchone()
        if not row:
            tg_answer_callback(cb_id, "Daftar berubah, tekan Refresh")
            return
        mid = row[0]
        set_meta(conn, "openrouter_chat_model", mid)
        set_meta(conn, "chat_engine", "openrouter")
        mode = get_chat_mode(conn)
        short_name = mid.split("/", 1)[1] if "/" in mid else mid
        tg_answer_callback(cb_id, f"Dikunci: {short_name[:40]}")
        text = build_chat_menu_text(conn)
        kb = chat_mode_kb(mode, "openrouter")
        if msg_id and tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
            return
        tg_send(OWNER_ID, text, reply_markup=kb)

    elif data == "cb:resetchat":
        n = clear_chat_history(conn)
        tg_answer_callback(cb_id, f"Riwayat obrolan direset ({n} pesan)")
        tg_send(
            OWNER_ID,
            "🧹 Riwayat obrolan direset. Database ide kamu tetap aman.\nSilakan mulai obrolan baru kapan saja.",
            reply_markup=MAIN_REPLY_KB,
        )

    elif data == "cb:new":
        if time.time() - state["last_gen_done"] < 4:
            tg_answer_callback(cb_id, "Baru saja selesai dibuat.")
            return
        tg_answer_callback(cb_id, "Meracik ide baru...")
        run_idea_action(conn, state)

    elif data == "cb:regen":
        if time.time() - state["last_gen_done"] < 4:
            tg_answer_callback(cb_id, "Baru saja selesai dibuat.")
            return
        last = get_recent_ideas(conn, limit=1)
        avoid = (
            f"Jangan pakai tema '{last[0]['pillar']}' dan jangan mirip '{last[0]['title']}'."
            if last
            else ""
        )
        tg_answer_callback(cb_id, "Mencari sudut pandang baru...")
        run_idea_action(conn, state, extra_avoid=avoid)

    elif data == "cb:cuan":
        tg_answer_callback(cb_id, "Membuka ringkasan cuan")
        send_cuan_dashboard(conn)

    elif data == "cb:export":
        total = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
        if total == 0:
            tg_answer_callback(cb_id, "Database masih kosong")
        else:
            tg_answer_callback(cb_id, "Mengirim file .txt...")
        send_db_export_txt(conn)

    elif data.startswith("cb:dbnew:"):
        parts = data.split(":", 3)
        flt, page = parse_db_filter_page(
            parts[2] if len(parts) > 2 else "all",
            parts[3] if len(parts) > 3 else "1",
        )
        tg_answer_callback(cb_id, "Membuka database ide")
        send_db_view(conn, flt, page)

    elif data.startswith("cb:db:"):
        parts = data.split(":", 3)
        flt, page = parse_db_filter_page(
            parts[2] if len(parts) > 2 else "all",
            parts[3] if len(parts) > 3 else "1",
        )
        text, kb = build_db_view(conn, flt, page)
        tg_answer_callback(cb_id)
        if msg_id:
            if not tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
                tg_send(OWNER_ID, text, reply_markup=kb)
        else:
            tg_send(OWNER_ID, text, reply_markup=kb)

    elif data.startswith("cb:open:"):
        raw_id = data.split(":", 2)[2]
        if raw_id.isdigit():
            tg_answer_callback(cb_id, f"Membuka Ide #{raw_id}")
            send_idea_by_id(conn, int(raw_id))
        else:
            tg_answer_callback(cb_id, "ID tidak valid")

    elif data.startswith("cb:views:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID tidak valid")
            return
        idea_id = int(raw_id)
        row = conn.execute("SELECT id FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} tidak ditemukan")
            return
        tg_answer_callback(cb_id, "Pilih jumlah views cepat")
        if msg_id:
            tg_edit_reply_markup(chat_id, msg_id, quick_views_kb(idea_id))

    elif data.startswith("cb:sv:"):
        parts = data.split(":", 3)
        if len(parts) != 4 or not parts[2].isdigit() or not parts[3].isdigit():
            tg_answer_callback(cb_id, "Data tombol tidak valid")
            return
        idea_id = int(parts[2])
        views_val = int(parts[3])
        row = conn.execute(
            "SELECT title, platform, uploaded_at FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} tidak ditemukan")
            return
        title, plat, old_up_at = row
        up_at = old_up_at or datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE ideas SET uploaded = 1, uploaded_at = ?, views = ? WHERE id = ?",
            (up_at, views_val, idea_id),
        )
        conn.commit()
        total_tracked = conn.execute(
            "SELECT COUNT(*) FROM ideas WHERE views IS NOT NULL"
        ).fetchone()[0]
        tg_answer_callback(cb_id, f"Views #{idea_id} disimpan: {format_num(views_val)}")
        if msg_id:
            tg_edit_reply_markup(
                chat_id, msg_id, idea_inline_kb(idea_id, uploaded=True, platform=plat or "")
            )
        tg_send(
            OWNER_ID,
            f"Views Ide #{idea_id} tersimpan: {format_num(views_val)}\n"
            f"Judul: {title}" + (f" ({plat})" if plat else "") + "\n"
            f"Total video dibaca AI: {total_tracked}\n\n"
            f"Tambah cuan / catatan (opsional):\n/cuan {idea_id} {views_val} rp50rb catatan",
            reply_markup=MAIN_REPLY_KB,
        )

    elif data.startswith("cb:hint_cuan:"):
        raw_id = data.split(":", 2)[2]
        tg_answer_callback(cb_id, "Contoh format dikirim")
        if raw_id.isdigit() and msg_id:
            row = conn.execute(
                "SELECT uploaded, platform FROM ideas WHERE id = ?", (int(raw_id),)
            ).fetchone()
            if row:
                tg_edit_reply_markup(
                    chat_id,
                    msg_id,
                    idea_inline_kb(int(raw_id), uploaded=bool(row[0]), platform=row[1] or ""),
                )
        tg_send(
            OWNER_ID,
            f"Format lengkap Ide #{raw_id}:\n"
            f"/cuan {raw_id} 15k\n"
            f"/cuan {raw_id} 15k rp50rb hook kuat\n"
            f"/cuan {raw_id} rp 75rb cair",
            reply_markup=MAIN_REPLY_KB,
        )

    elif data.startswith("cb:del:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID tidak valid")
            return
        idea_id = int(raw_id)
        row = conn.execute("SELECT id FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} sudah terhapus")
            if msg_id:
                tg_edit_reply_markup(chat_id, msg_id, post_delete_kb(True))
            return
        tg_answer_callback(cb_id, "Konfirmasi hapus")
        if msg_id:
            tg_edit_reply_markup(chat_id, msg_id, delete_confirm_kb(idea_id))

    elif data.startswith("cb:delno:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id)
            return
        idea_id = int(raw_id)
        row = conn.execute(
            "SELECT uploaded, platform FROM ideas WHERE id = ?", (idea_id,)
        ).fetchone()
        tg_answer_callback(cb_id, "Dibatalkan")
        if msg_id and row:
            tg_edit_reply_markup(
                chat_id,
                msg_id,
                idea_inline_kb(idea_id, uploaded=bool(row[0]), platform=row[1] or ""),
            )

    elif data.startswith("cb:delyes:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID tidak valid")
            return
        idea_id = int(raw_id)
        row = conn.execute("SELECT title FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        cur = conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
        conn.commit()
        left_count = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
        if cur.rowcount:
            title_txt = row[0] if row else ""
            done_text = (
                f"🗑 Ide #{idea_id} telah dihapus dari database.\n"
                f"Judul: {title_txt}\n"
                f"Sisa ide tersimpan: {left_count}"
            )
            tg_answer_callback(cb_id, f"Ide #{idea_id} dihapus")
        else:
            done_text = f"Ide #{idea_id} sudah tidak ada di database.\nSisa ide: {left_count}"
            tg_answer_callback(cb_id, "Sudah terhapus")

        kb = post_delete_kb(left_count > 0)
        if msg_id and tg_edit_message_text(chat_id, msg_id, done_text, reply_markup=kb):
            return
        if msg_id:
            tg_edit_reply_markup(chat_id, msg_id, {"inline_keyboard": []})
        tg_send(OWNER_ID, done_text, reply_markup=kb)

    elif data.startswith("cb:deldb:"):
        parts = data.split(":", 4)
        if len(parts) != 5 or not parts[2].isdigit():
            tg_answer_callback(cb_id, "Data tombol tidak valid")
            return
        idea_id = int(parts[2])
        flt, page = parse_db_filter_page(parts[3], parts[4])
        row = conn.execute(
            "SELECT title, pillar, ratio, uploaded, platform, views, revenue "
            "FROM ideas WHERE id = ?",
            (idea_id,),
        ).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} sudah tidak ada")
            text, kb = build_db_view(conn, flt, page)
            if msg_id:
                tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb)
            return
        title, pillar, ratio, uploaded, plat, views, rev = row
        st = format_idea_status(
            {"uploaded": uploaded, "platform": plat, "views": views, "revenue": rev}
        )
        confirm_text = (
            f"KONFIRMASI HAPUS IDE #{idea_id}\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Judul   : {title}\n"
            f"Kategori: {pillar} | {ratio}\n"
            f"Status  : {st}\n\n"
            "Yakin ingin menghapus ide ini secara permanen?"
        )
        tg_answer_callback(cb_id, "Konfirmasi hapus")
        kb = delete_db_confirm_kb(idea_id, flt, page)
        if msg_id:
            tg_edit_message_text(chat_id, msg_id, confirm_text, reply_markup=kb)

    elif data.startswith("cb:deldbno:"):
        parts = data.split(":", 3)
        flt, page = parse_db_filter_page(
            parts[2] if len(parts) > 2 else "all",
            parts[3] if len(parts) > 3 else "1",
        )
        tg_answer_callback(cb_id, "Dibatalkan")
        text, kb = build_db_view(conn, flt, page)
        if msg_id:
            tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb)

    elif data.startswith("cb:deldbyes:"):
        parts = data.split(":", 4)
        if len(parts) != 5 or not parts[2].isdigit():
            tg_answer_callback(cb_id, "Data tombol tidak valid")
            return
        idea_id = int(parts[2])
        flt, page = parse_db_filter_page(parts[3], parts[4])
        cur = conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
        conn.commit()
        tg_answer_callback(
            cb_id,
            f"Ide #{idea_id} dihapus" if cur.rowcount else "Sudah terhapus",
        )
        text, kb = build_db_view(conn, flt, page)
        if msg_id:
            if not tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb):
                tg_send(OWNER_ID, text, reply_markup=kb)
        else:
            tg_send(OWNER_ID, text, reply_markup=kb)

    elif data.startswith("cb:clearall_ask:"):
        parts = data.split(":", 3)
        flt, page = parse_db_filter_page(
            parts[2] if len(parts) > 2 else "all",
            parts[3] if len(parts) > 3 else "1",
        )
        text, kb = build_clear_all_prompt(conn, flt, page)
        tg_answer_callback(cb_id, "Konfirmasi hapus semua")
        if msg_id:
            tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb)
        else:
            tg_send(OWNER_ID, text, reply_markup=kb)

    elif data.startswith("cb:clearall_no:"):
        parts = data.split(":", 3)
        origin = parts[2] if len(parts) > 2 else "cmd"
        tg_answer_callback(cb_id, "Dibatalkan")
        if origin in DB_FILTERS:
            flt, page = parse_db_filter_page(origin, parts[3] if len(parts) > 3 else "1")
            text, kb = build_db_view(conn, flt, page)
            if msg_id:
                tg_edit_message_text(chat_id, msg_id, text, reply_markup=kb)
        else:
            if msg_id:
                tg_edit_message_text(
                    chat_id,
                    msg_id,
                    "Penghapusan semua ide dibatalkan. Data tetap aman.",
                    reply_markup=post_delete_kb(True),
                )

    elif data == "cb:clearall_yes":
        deleted_n = delete_all_ideas(conn)
        state["pending_id"] = None
        state["pending_date"] = None
        state["pending_msg"] = None
        tg_answer_callback(cb_id, f"{deleted_n} ide dihapus")
        done_text = (
            f"✅ Semua ide berhasil dihapus ({deleted_n} data).\n"
            "Database bersih dan nomor urut direset mulai dari #1.\n"
            "Mode belajar AI kembali ke: Eksplorasi Murni."
        )
        kb = post_delete_kb(False)
        if msg_id and tg_edit_message_text(chat_id, msg_id, done_text, reply_markup=kb):
            return
        tg_send(OWNER_ID, done_text, reply_markup=kb)

    elif data.startswith("cb:up:"):
        raw_id = data.split(":", 2)[2]
        if not raw_id.isdigit():
            tg_answer_callback(cb_id, "ID tidak valid")
            return
        idea_id = int(raw_id)
        row = conn.execute("SELECT id FROM ideas WHERE id = ?", (idea_id,)).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} tidak ditemukan")
            return
        tg_answer_callback(cb_id, "Pilih platform tayang")
        if msg_id:
            tg_edit_reply_markup(chat_id, msg_id, upload_platform_kb(idea_id))

    elif data.startswith("cb:plat:"):
        parts = data.split(":", 3)
        if len(parts) != 4 or not parts[2].isdigit():
            tg_answer_callback(cb_id, "Data tombol tidak valid")
            return
        idea_id = int(parts[2])
        pkey = parts[3]
        row = conn.execute(
            "SELECT title, uploaded, platform, uploaded_at FROM ideas WHERE id = ?",
            (idea_id,),
        ).fetchone()
        if not row:
            tg_answer_callback(cb_id, f"Ide #{idea_id} tidak ditemukan")
            return
        title, old_up, old_plat, old_up_at = row
        if pkey == "cancel":
            tg_answer_callback(cb_id, "Dibatalkan")
            if msg_id:
                tg_edit_reply_markup(
                    chat_id,
                    msg_id,
                    idea_inline_kb(idea_id, uploaded=bool(old_up), platform=old_plat or ""),
                )
            return

        plat_name = PLATFORM_MAP.get(pkey) if pkey != "none" else old_plat
        up_at = old_up_at or datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE ideas SET uploaded = 1, uploaded_at = ?, platform = ? WHERE id = ?",
            (up_at, plat_name, idea_id),
        )
        conn.commit()
        tg_answer_callback(cb_id, f"Ide #{idea_id} ditandai sudah upload")
        if msg_id:
            tg_edit_reply_markup(
                chat_id, msg_id, idea_inline_kb(idea_id, uploaded=True, platform=plat_name or "")
            )
        tg_send(
            OWNER_ID,
            f"Ide #{idea_id} ditandai SUDAH UPLOAD"
            + (f" ({plat_name})" if plat_name else "")
            + f".\nJudul: {title}\n\n"
            f"Sekarang kamu bisa tekan tombol 💸 Catat Views di bawah ide #{idea_id}, "
            f"atau ketik:\n/cuan {idea_id} <views> [rp] [catatan]",
            reply_markup=MAIN_REPLY_KB,
        )

    else:
        tg_answer_callback(cb_id)


def handle_command(conn, text, state):
    parts = text.strip().split(None, 1)
    cmd = parts[0].split("@")[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in ("/start", "/help"):
        sched = (
            f"{DAILY_SCHEDULE[0]:02d}:{DAILY_SCHEDULE[1]:02d} WIB"
            if DAILY_SCHEDULE
            else "OFF"
        )
        cmode = CHAT_MODES[get_chat_mode(conn)]
        ceng = CHAT_ENGINES[get_chat_engine(conn)]
        tg_send(
            OWNER_ID,
            f"BOTCUAN PRIBADI — Terkunci khusus pemilik\n"
            f"Jadwal otomatis: {sched}\n"
            f"Mode chat: {cmode} | Engine: {ceng}\n\n"
            "Tombol cepat ada di bawah layar. Perintah manual:\n"
            "/ide [arahan] — Buat ide murni 2-tahap\n"
            "/regen — Hindari ide terakhir & buat yang berbeda\n"
            "/modechat — Pilih mode & kunci engine AI chat\n"
            "/aichat <auto|gemini|groq|openrouter> — Ganti engine chat\n"
            "/or [kata|refresh|free] — Daftar tombol & cari model OpenRouter\n"
            "/ormodel <id|free> — Kunci model OpenRouter langsung\n"
            "/resetchat — Hapus riwayat obrolan (database ide aman)\n"
            "/db (atau /riwayat) — Buka Database Ide interaktif\n"
            "/export (atau /txt) — Kirim database ide sebagai file .txt\n"
            "/upload <id> [platform] [catatan] — Tandai sudah tayang\n"
            "/cuan — Dashboard performa & kategori terkuat\n"
            "/cuan <id> <views> [rp] [catatan] — Catat views & cuan\n"
            "/lihat <id> — Buka ulang isi lengkap ide #ID\n"
            "/hapus <id> — Hapus 1 ide dari database\n"
            "/hapussemua — Hapus seluruh isi database (pakai konfirmasi)\n"
            "/status — Cek total ide, jadwal, mode AI & provider",
            reply_markup=MAIN_REPLY_KB,
        )
    elif cmd == "/ide":
        run_idea_action(conn, state, user_hint=arg)
    elif cmd == "/regen":
        last = get_recent_ideas(conn, limit=1)
        avoid = (
            f"Jangan pakai tema '{last[0]['pillar']}' dan jangan mirip '{last[0]['title']}'."
            if last
            else ""
        )
        run_idea_action(conn, state, user_hint=arg, extra_avoid=avoid)
    elif cmd == "/modechat":
        send_chat_mode_menu(conn)
    elif cmd == "/aichat":
        choice = arg.lower()
        if choice not in CHAT_ENGINES:
            tg_send(
                OWNER_ID,
                "Format: /aichat <auto|gemini|groq|openrouter>",
                reply_markup=MAIN_REPLY_KB,
            )
            return
        if choice != "auto" and not provider_configured(choice):
            tg_send(
                OWNER_ID,
                f"API key {CHAT_ENGINES[choice]} belum diisi di /etc/botcuan/.env.",
                reply_markup=MAIN_REPLY_KB,
            )
            return
        set_meta(conn, "chat_engine", choice)
        send_chat_mode_menu(conn)
    elif cmd in ("/or", "/openrouter", "/model"):
        low = arg.lower()
        if not arg:
            send_or_picker(conn, "all", 1, force_refresh=False)
        elif low == "refresh":
            send_or_picker(conn, "all", 1, force_refresh=True)
        elif low == "free":
            set_meta(conn, "openrouter_chat_model", "openrouter/free")
            set_meta(conn, "chat_engine", "openrouter")
            send_chat_mode_menu(conn)
        else:
            handle_or_search(conn, arg)
    elif cmd == "/ormodel":
        if not arg:
            send_or_picker(conn, "all", 1, force_refresh=False)
            return
        if not provider_configured("openrouter"):
            tg_send(OWNER_ID, "API key OpenRouter belum diisi di /etc/botcuan/.env.", reply_markup=MAIN_REPLY_KB)
            return
        mid = "openrouter/free" if arg.lower() == "free" else arg.strip()
        set_meta(conn, "openrouter_chat_model", mid)
        set_meta(conn, "chat_engine", "openrouter")
        tg_send(
            OWNER_ID,
            f"OpenRouter dikunci ke: {mid}\nEngine Chat otomatis disetel ke OpenRouter.",
            reply_markup=MAIN_REPLY_KB,
        )
    elif cmd == "/resetchat":
        n = clear_chat_history(conn)
        tg_send(
            OWNER_ID,
            f"🧹 Riwayat obrolan direset ({n} pesan dihapus). Database ide tetap aman.",
            reply_markup=MAIN_REPLY_KB,
        )
    elif cmd in ("/db", "/database", "/riwayat"):
        send_db_view(conn, "all", 1)
    elif cmd in ("/export", "/txt", "/exporttxt"):
        send_db_export_txt(conn)
    elif cmd == "/upload":
        handle_upload(conn, arg)
    elif cmd == "/cuan":
        handle_cuan(conn, arg)
    elif cmd == "/lihat":
        if not arg.isdigit():
            tg_send(OWNER_ID, "Format: /lihat <id> (contoh: /lihat 1)", reply_markup=MAIN_REPLY_KB)
            return
        send_idea_by_id(conn, int(arg))
    elif cmd == "/hapus":
        if not arg.isdigit():
            tg_send(OWNER_ID, "Format: /hapus <id> (contoh: /hapus 1)", reply_markup=MAIN_REPLY_KB)
            return
        idea_id = int(arg)
        cur = conn.execute("DELETE FROM ideas WHERE id = ?", (idea_id,))
        conn.commit()
        left_count = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
        msg_txt = (
            f"🗑 Ide #{idea_id} dihapus. Sisa ide: {left_count}"
            if cur.rowcount
            else f"Ide #{idea_id} tidak ditemukan."
        )
        tg_send(OWNER_ID, msg_txt, reply_markup=post_delete_kb(left_count > 0))
    elif cmd == "/hapussemua":
        text_msg, kb = build_clear_all_prompt(conn, "cmd", 0)
        tg_send(OWNER_ID, text_msg, reply_markup=kb)
    elif cmd == "/status":
        total = conn.execute("SELECT COUNT(*) FROM ideas").fetchone()[0]
        uploaded_n = conn.execute("SELECT COUNT(*) FROM ideas WHERE uploaded = 1").fetchone()[0]
        tracked_n = conn.execute("SELECT COUNT(*) FROM ideas WHERE views IS NOT NULL").fetchone()[0]
        today_n = count_today(conn)
        last_daily = get_meta(conn, "last_daily_date", "belum pernah")
        sched = (
            f"{DAILY_SCHEDULE[0]:02d}:{DAILY_SCHEDULE[1]:02d} WIB"
            if DAILY_SCHEDULE
            else "OFF"
        )
        _, _, mode_label = get_performance_context(conn)
        cmode = CHAT_MODES[get_chat_mode(conn)]
        ceng = get_chat_engine(conn)
        lock_note = "Terkunci" if ceng != "auto" else "Cadangan Otomatis"
        or_model = get_openrouter_chat_model(conn)
        gem_disp = _GEMINI_MODEL_CACHE or GEMINI_MODEL
        provs = active_providers()
        tg_send(
            OWNER_ID,
            f"Total ide tersimpan : {total} (Upload: {uploaded_n} | Dinilai: {tracked_n})\n"
            f"Dibuat hari ini     : {today_n}\n"
            f"Mode belajar AI     : {mode_label}\n"
            f"Mode ngobrol AI     : {cmode}\n"
            f"Engine chat         : {CHAT_ENGINES[ceng]} ({lock_note})\n"
            f"Model Gemini        : {gem_disp}\n"
            f"Model Groq          : {GROQ_MODEL}\n"
            f"Model OR Chat       : {or_model}\n"
            f"Jadwal otomatis     : {sched}\n"
            f"Auto-kirim terakhir : {last_daily}\n"
            f"API aktif           : {', '.join(provs) if provs else 'BELUM ADA'}",
            reply_markup=MAIN_REPLY_KB,
        )


def maybe_run_daily(conn, state):
    if not DAILY_SCHEDULE:
        return
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    if get_meta(conn, "last_daily_date", "") == today:
        state["pending_id"] = None
        state["pending_date"] = None
        state["pending_msg"] = None
        return

    now_mins = now.hour * 60 + now.minute
    target_mins = DAILY_SCHEDULE[0] * 60 + DAILY_SCHEDULE[1]
    if not (target_mins <= now_mins <= target_mins + 120):
        return
    if time.time() - state["last_try"] < 900:
        return

    state["last_try"] = time.time()
    try:
        if state["pending_date"] != today or not state["pending_msg"]:
            log("Menjalankan ide harian otomatis...")
            p_id, p_msg = generate_pure_idea(conn, save_db=True)
            state["pending_id"] = p_id
            state["pending_msg"] = p_msg
            state["pending_date"] = today
        tg_send(OWNER_ID, state["pending_msg"], reply_markup=idea_inline_kb(state["pending_id"]))
        set_meta(conn, "last_daily_date", today)
        state["pending_id"] = None
        state["pending_date"] = None
        state["pending_msg"] = None
        state["last_gen_done"] = time.time()
        log("Ide harian otomatis terkirim.")
    except Exception as exc:
        log(f"Auto-harian gagal, coba ulang 15 menit lagi: {exc}")


# ================= MODE EKSEKUSI =================
def run_check():
    print("Cek modul Python : OK (stdlib)")
    print(f"File .env        : {'OK' if os.path.exists(ENV_PATH) else 'BELUM ADA'}")
    tok_ok = bool(BOT_TOKEN and "ISI_" not in BOT_TOKEN)
    own_ok = OWNER_ID is not None
    provs = active_providers()
    sched = (
        f"{DAILY_SCHEDULE[0]:02d}:{DAILY_SCHEDULE[1]:02d} WIB"
        if DAILY_SCHEDULE
        else "OFF"
    )
    print(f"Token Bot        : {'OK' if tok_ok else 'BELUM DIISI'}")
    print(f"Owner ID         : {'OK' if own_ok else 'BELUM DIISI'}")
    print(f"Jadwal Harian    : {sched}")
    print(f"Provider AI      : {', '.join(provs) if provs else 'BELUM ADA'}")
    return 0 if (tok_ok and own_ok and provs) else 1


def run_test():
    conn = open_db_readonly()
    try:
        _, output = generate_pure_idea(conn, save_db=False)
        print(output)
    finally:
        if conn is not None:
            conn.close()


def run_daily():
    require_telegram_config()
    conn = init_db()
    try:
        idea_id, output = generate_pure_idea(conn, save_db=True)
        tg_send(OWNER_ID, output, reply_markup=idea_inline_kb(idea_id))
        set_meta(conn, "last_daily_date", datetime.now().strftime("%Y-%m-%d"))
        print("Ide terkirim ke Telegram pemilik.")
    finally:
        conn.close()


def run_listen():
    require_telegram_config()
    if not acquire_lock():
        log("Instance botcuan lain sudah berjalan. Keluar.")
        sys.exit(0)
    conn = init_db()
    offset = int(get_meta(conn, "last_offset", "0") or 0)
    state = {
        "last_try": 0,
        "pending_id": None,
        "pending_date": None,
        "pending_msg": None,
        "last_gen_done": 0,
        "last_chat_text": "",
    }
    sched = (
        f"{DAILY_SCHEDULE[0]:02d}:{DAILY_SCHEDULE[1]:02d} WIB"
        if DAILY_SCHEDULE
        else "OFF"
    )
    _, _, mode_label = get_performance_context(conn)
    log(
        f"Aktif | daily={sched} | mode={mode_label} | chat={get_chat_mode(conn)}/{get_chat_engine(conn)} | or={get_openrouter_chat_model(conn)} | providers={', '.join(active_providers()) or 'none'}"
    )
    while True:
        try:
            maybe_run_daily(conn, state)
            data = tg_get_updates(offset)
            for upd in data.get("result", []):
                offset = upd["update_id"] + 1
                set_meta(conn, "last_offset", offset)

                msg = upd.get("message")
                if msg and is_authorized(msg):
                    text = (msg.get("text") or "").strip()
                    if not text:
                        continue
                    if text in BUTTON_MAP:
                        m_cmd, m_arg = BUTTON_MAP[text]
                        text = f"{m_cmd} {m_arg}".strip()
                    if text.startswith("/"):
                        try:
                            handle_command(conn, text, state)
                        except Exception as exc:
                            log(f"Command error: {exc}")
                            try:
                                tg_send(OWNER_ID, f"Error: {exc}", reply_markup=MAIN_REPLY_KB)
                            except Exception:
                                pass
                    else:
                        try:
                            handle_chat_message(conn, text, state)
                        except Exception as exc:
                            log(f"Chat error: {exc}")
                            try:
                                tg_send(OWNER_ID, f"Error chat: {exc}", reply_markup=MAIN_REPLY_KB)
                            except Exception:
                                pass
                    continue

                cb = upd.get("callback_query")
                if cb and is_authorized_callback(cb):
                    try:
                        handle_callback(conn, cb, state)
                    except Exception as exc:
                        log(f"Callback error: {exc}")
                        try:
                            tg_send(OWNER_ID, f"Error: {exc}", reply_markup=MAIN_REPLY_KB)
                        except Exception:
                            pass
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
    elif mode == "--test":
        run_test()
    elif mode == "--daily":
        run_daily()
    elif mode == "--listen":
        run_listen()
    else:
        print("Mode: --check | --test | --daily | --listen")
        sys.exit(1)
