#!/usr/bin/env python3
import os, sys, re, ssl, json, time, fcntl, socket, sqlite3, subprocess, threading, http.client, urllib.request, urllib.parse

DB_PATH = "/etc/VOUCHER/data/voucher.db"
WEB_DIR = "/etc/VOUCHER/web"
LOCK_PATH = "/tmp/voucher_bot.lock"
BOT_TOKEN = ""
ADMIN_CHAT_ID = "0"
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
MAX_VIDEO_BYTES = 20 * 1024 * 1024

USER_STATE = {}
_TG_LOCK = threading.Lock()
_TG_CONN = None
_POLL_LOCK = threading.Lock()
_POLL_CONN = None
_CB_SEEN = {}
_CB_LAST_ACTION = {}
_LOCK_FD = None
_MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

def norm_mac(mac):
    m = (mac or "").strip().lower()
    if _MAC_RE.match(m) and m != "00:00:00:00:00:00":
        return m
    return ""

def make_ssl_ctx():
    if os.path.exists(CA_BUNDLE):
        return ssl.create_default_context(cafile=CA_BUNDLE)
    return ssl.create_default_context()

class IPv4HTTPSConnection(http.client.HTTPSConnection):
    def connect(self):
        infos = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        last_err = None
        for af, socktype, proto, _, sa in infos:
            sock = None
            try:
                sock = socket.socket(af, socktype, proto)
                if self.timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                    sock.settimeout(self.timeout)
                sock.connect(sa)
                try:
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except Exception:
                    pass
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
                return
            except Exception as e:
                last_err = e
                if sock:
                    try: sock.close()
                    except Exception: pass
        if last_err:
            raise last_err

class IPv4HTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, context=None):
        super().__init__(context=context)
        self._ctx = context or make_ssl_ctx()
    def https_open(self, req):
        return self.do_open(lambda host, **kw: IPv4HTTPSConnection(host, context=self._ctx, **kw), req)

_URL_OPENER = urllib.request.build_opener(IPv4HTTPSHandler(make_ssl_ctx()))

THEME_LABELS = {
    "classic": "🔴 Merah Klasik (Default)",
    "dark": "🌑 Tema Gelap (Midnight Dark)",
    "neon": "⚡ Neon Dark (Cyber Glow)",
    "glass": "💎 Tema Glass (Glassmorphism)",
    "aurora": "🌌 Aurora Emerald (Modern Wave)"
}

VIDEO_MODE_LABELS = {
    "horizontal": "📺 Horizontal (16:9 Landscape)",
    "vertical": "📱 Vertikal (9:16 Portrait)",
    "custom": "📐 Custom Size (Bebas)"
}

def db_clean_commit(conn):
    for i in range(6):
        try:
            conn.commit()
            try:
                conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            except Exception:
                pass
            return
        except sqlite3.OperationalError:
            if i == 5:
                raise
            time.sleep(0.1 * (i + 1))

def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(WEB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=FULL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fullname TEXT NOT NULL,
        phone TEXT NOT NULL,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        balance INTEGER DEFAULT 0,
        active_until INTEGER DEFAULT 0,
        speed_mbps INTEGER DEFAULT 0,
        last_mac TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS trials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mac TEXT UNIQUE NOT NULL,
        ip TEXT DEFAULT '',
        started_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS packages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        price INTEGER NOT NULL,
        speed_mbps INTEGER NOT NULL,
        duration_hours INTEGER NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS topups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        username TEXT NOT NULL,
        fullname TEXT NOT NULL,
        phone TEXT NOT NULL,
        amount INTEGER NOT NULL,
        note TEXT DEFAULT '',
        status TEXT DEFAULT 'PENDING',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        title TEXT NOT NULL,
        amount INTEGER NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme', 'classic')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_text', 'Selamat datang di WIFI CLOUD High-Speed Internet 1:1 Simetris! Nikmati koneksi cepat & stabil tanpa batas.')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_img_ver', '0')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_ver', '0')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_mode', 'horizontal')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_w', '100%')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_h', '210px')")
    db_clean_commit(conn)
    return conn

def clean_old_promo_files():
    for fn in ("promo.jpg", "promo.png", "promo.webp", "promo_tmp"):
        fp = os.path.join(WEB_DIR, fn)
        if os.path.exists(fp):
            try: os.remove(fp)
            except Exception: pass

def clean_old_video_files():
    for fn in ("promo.mp4", "promo.webm", "promo.mov", "promo_vid_tmp"):
        fp = os.path.join(WEB_DIR, fn)
        if os.path.exists(fp):
            try: os.remove(fp)
            except Exception: pass

def tg_api(method, payload=None, timeout=10, allow_retry=True):
    global _TG_CONN
    body = urllib.parse.urlencode(payload).encode("utf-8") if payload else None
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Connection": "keep-alive"} if body else {"Connection": "keep-alive"}
    ssl_ctx = make_ssl_ctx()
    attempts = 3 if allow_retry else 1
    with _TG_LOCK:
        for _ in range(attempts):
            try:
                if _TG_CONN is None or _TG_CONN.timeout != timeout:
                    if _TG_CONN:
                        try: _TG_CONN.close()
                        except Exception: pass
                    _TG_CONN = IPv4HTTPSConnection("api.telegram.org", timeout=timeout, context=ssl_ctx)
                _TG_CONN.request("POST" if body else "GET", f"/bot{BOT_TOKEN}/{method}", body=body, headers=headers)
                resp = _TG_CONN.getresponse()
                raw = resp.read().decode("utf-8")
                return json.loads(raw)
            except Exception:
                if _TG_CONN:
                    try: _TG_CONN.close()
                    except Exception: pass
                _TG_CONN = None
                if allow_retry:
                    time.sleep(0.2)
    return {}

def tg_poll(offset):
    global _POLL_CONN
    path = f"/bot{BOT_TOKEN}/getUpdates?timeout=20&offset={offset}"
    ssl_ctx = make_ssl_ctx()
    with _POLL_LOCK:
        try:
            if _POLL_CONN is None:
                _POLL_CONN = IPv4HTTPSConnection("api.telegram.org", timeout=25, context=ssl_ctx)
            _POLL_CONN.request("GET", path, headers={"Connection": "keep-alive"})
            resp = _POLL_CONN.getresponse()
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
        except Exception:
            if _POLL_CONN:
                try: _POLL_CONN.close()
                except Exception: pass
            _POLL_CONN = None
            return {}

def download_tg_file(file_id, dest_path, timeout=90):
    info = tg_api("getFile", {"file_id": file_id}, timeout=20, allow_retry=True)
    if not info.get("ok"):
        return False, str(info.get("description", "Gagal mengambil info file dari Telegram"))
    fpath = info.get("result", {}).get("file_path", "")
    if not fpath:
        return False, "File path kosong"
    dl_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{fpath}"
    try:
        with _URL_OPENER.open(dl_url, timeout=timeout) as r, open(dest_path, "wb") as out:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        ok = os.path.exists(dest_path) and os.path.getsize(dest_path) > 0
        return ok, "" if ok else "File kosong"
    except Exception as e:
        return False, str(e)

def send_msg(chat_id, text, reply_markup=None):
    payload = {"chat_id": str(chat_id), "text": text, "parse_mode": "HTML"}
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)
    return tg_api("sendMessage", payload, timeout=10, allow_retry=False)

def edit_or_send(chat_id, msg_id, text, reply_markup=None):
    if msg_id:
        payload = {
            "chat_id": str(chat_id),
            "message_id": str(msg_id),
            "text": text,
            "parse_mode": "HTML"
        }
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        res = tg_api("editMessageText", payload, timeout=8, allow_retry=True)
        if res.get("ok"):
            return res
        desc = str(res.get("description", "")).lower()
        if "message is not modified" in desc:
            return {"ok": True}
    return send_msg(chat_id, text, reply_markup)

def answer_cb(cb_id, text="", show_alert=False):
    if not cb_id:
        return
    payload = {
        "callback_query_id": cb_id,
        "text": text,
        "show_alert": "true" if show_alert else "false"
    }
    tg_api("answerCallbackQuery", payload, timeout=5, allow_retry=False)

def answer_cb_async(cb_id, text="", show_alert=False):
    if cb_id:
        threading.Thread(target=answer_cb, args=(cb_id, text, show_alert), daemon=True).start()

def main_menu_kb():
    return {
        "inline_keyboard": [
            [{"text": "📊 Statistik & Aktif", "callback_data": "m:stats"}, {"text": "⏳ Top Up Pending", "callback_data": "m:pending"}],
            [{"text": "👥 Cek Akun Client", "callback_data": "m:clients"}, {"text": "🔍 Kelola Client", "callback_data": "m:manage"}],
            [{"text": "🔄 Reset Koneksi", "callback_data": "m:reset_all"}, {"text": "🖼️ Update QRIS", "callback_data": "m:qris"}],
            [{"text": "📦 Paket Harga", "callback_data": "m:pkgs"}, {"text": "🎁 Reset Uji Coba", "callback_data": "m:rst_trial"}],
            [{"text": "📢 Running Text Iklan", "callback_data": "m:promo_text"}, {"text": "🖼️ Poster Iklan Foto", "callback_data": "m:promo_img"}],
            [{"text": "🎬 Video Iklan", "callback_data": "m:promo_video"}, {"text": "🎨 Tema Portal", "callback_data": "m:theme"}],
            [{"text": "⚙️ Status Router", "callback_data": "m:router"}]
        ]
    }

def dur_str(sec):
    if sec <= 0:
        return "Habis"
    d = sec // 86400
    h = (sec % 86400) // 3600
    m = (sec % 3600) // 60
    if d > 0:
        return f"{d}h {h}j {m}m"
    if h > 0:
        return f"{h}j {m}m"
    return f"{m}m {sec%60}d"

def get_nds_clients():
    try:
        raw = subprocess.check_output(["ndsctl", "json"], stderr=subprocess.DEVNULL, timeout=2.5).decode("utf-8")
        return json.loads(raw).get("clients", {})
    except Exception:
        return {}

def resolve_ip_for_mac(mac):
    m = norm_mac(mac)
    if not m:
        return ""
    if os.path.exists("/tmp/dhcp.leases"):
        try:
            with open("/tmp/dhcp.leases", "r") as f:
                for line in f:
                    p = line.split()
                    if len(p) >= 3 and norm_mac(p[1]) == m:
                        return p[2]
        except Exception:
            pass
    if os.path.exists("/proc/net/arp"):
        try:
            with open("/proc/net/arp", "r") as f:
                for line in f.readlines()[1:]:
                    p = line.split()
                    if len(p) >= 4 and p[2] != "0x0" and norm_mac(p[3]) == m:
                        return p[0]
        except Exception:
            pass
    return ""

def _deauth_worker(mac_list, do_reload):
    for raw_m in mac_list:
        m = norm_mac(raw_m)
        if not m:
            continue
        target_ip = resolve_ip_for_mac(m)
        try:
            subprocess.run(["ndsctl", "deauth", m], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.5)
        except Exception:
            pass
        if target_ip and target_ip.startswith("10.50.0."):
            for flag in ("-s", "-d"):
                try:
                    subprocess.run(["conntrack", "-D", flag, target_ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
                except Exception:
                    pass
    if do_reload:
        try:
            subprocess.Popen(["/bin/sh", "/etc/VOUCHER/limiter.sh"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

def deauth_async(macs, do_reload=True):
    lst = [macs] if isinstance(macs, str) else list(macs)
    if lst or do_reload:
        threading.Thread(target=_deauth_worker, args=(lst, do_reload), daemon=True).start()

def reload_limiter():
    try:
        subprocess.Popen(["/bin/sh", "/etc/VOUCHER/limiter.sh"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def set_user_state(chat_id, st_dict):
    st_dict["_ts"] = time.monotonic()
    USER_STATE[chat_id] = st_dict

def get_user_state(chat_id):
    st = USER_STATE.get(chat_id)
    if st and (time.monotonic() - st.get("_ts", 0)) > 900:
        USER_STATE.pop(chat_id, None)
        return None
    return st

def parse_rupiah_delta(raw_text):
    s = (raw_text or "").strip().lower().replace("rp", "").replace(" ", "").replace(".", "").replace(",", "")
    if not s:
        return None, 0
    if s[0] in ("+", "-"):
        sign = 1 if s[0] == "+" else -1
        digits = s[1:]
        if not digits.isdigit():
            return None, 0
        return ("add" if sign > 0 else "sub"), int(digits)
    if s.isdigit():
        return "set", int(s)
    return None, 0

def show_user_detail(chat_id, uid, msg_id=None, banner=""):
    conn = get_db()
    try:
        u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    finally:
        conn.close()
    if not u:
        return edit_or_send(chat_id, msg_id, "❌ Akun tidak ditemukan.", main_menu_kb())
    now = int(time.time())
    rem = max(0, int(u["active_until"]) - now)
    status_pkt = f"Aktif ({u['speed_mbps']} Mbps | Sisa {dur_str(rem)})" if rem > 0 else "Tidak Aktif"
    mac_txt = u["last_mac"] if u["last_mac"] else "Belum terkunci (Bebas Login)"
    head = f"{banner}\n\n" if banner else ""
    txt = (
        f"{head}👤 <b>DETAIL AKUN CLIENT</b>\n\n"
        f"Nama: <b>{u['fullname']}</b>\n"
        f"Username: <code>{u['username']}</code>\n"
        f"Password: <code>{u['password']}</code>\n"
        f"No. WA: <code>{u['phone']}</code>\n"
        f"Saldo: <b>Rp {int(u['balance']):,}</b>\n"
        f"Paket: <b>{status_pkt}</b>\n"
        f"MAC HP: <code>{mac_txt}</code>"
    )
    kb = {
        "inline_keyboard": [
            [{"text": "📱 Pindah HP (MAC)", "callback_data": f"u_rstmac:{uid}"}, {"text": "🔌 Kick Wi-Fi", "callback_data": f"u_kick:{uid}"}],
            [{"text": "💰 +Rp 3.000", "callback_data": f"u_bal:{uid}:3000"}, {"text": "💰 +Rp 10.000", "callback_data": f"u_bal:{uid}:10000"}],
            [{"text": "💰 +Rp 20.000", "callback_data": f"u_bal:{uid}:20000"}, {"text": "✏️ Custom Saldo", "callback_data": f"u_cbal:{uid}"}],
            [{"text": "⏱️ +6 Jam Paket", "callback_data": f"u_hr:{uid}:6"}, {"text": "⏳ Custom Durasi", "callback_data": f"u_chr:{uid}"}],
            [{"text": "⛔ Stop Paket", "callback_data": f"u_stop:{uid}"}, {"text": "💸 Reset Saldo 0", "callback_data": f"u_zbal:{uid}"}],
            [{"text": "🗑️ Hapus Akun", "callback_data": f"u_del:{uid}"}, {"text": "🔄 Refresh Detail", "callback_data": f"sel_u:{uid}"}],
            [{"text": "⬅️ Kembali ke Daftar Client", "callback_data": "m:manage"}]
        ]
    }
    return edit_or_send(chat_id, msg_id, txt, kb)

def normalize_css_dim(val, is_width=True):
    v = val.strip().lower().replace(" ", "")
    if not v:
        return "100%" if is_width else "210px"
    if v.isdigit():
        return f"{v}px"
    if v.endswith("px") and v[:-2].isdigit():
        return v
    if v.endswith("%") and v[:-1].isdigit():
        num = max(20, min(100, int(v[:-1])))
        return f"{num}%"
    return ""

def is_duplicate_callback(cb_id, chat_id, data):
    now = time.monotonic()
    if len(_CB_SEEN) > 256:
        cutoff = now - 60.0
        for k in [k for k, v in _CB_SEEN.items() if v < cutoff]:
            _CB_SEEN.pop(k, None)
    if cb_id in _CB_SEEN:
        return True
    _CB_SEEN[cb_id] = now

    act_key = (chat_id, data)
    last_t = _CB_LAST_ACTION.get(act_key, 0.0)
    if (now - last_t) < 1.2:
        return True
    _CB_LAST_ACTION[act_key] = now
    return False

def handle_callback(cq):
    cb_id = cq.get("id", "")
    msg_obj = cq.get("message", {})
    chat_id = str(msg_obj.get("chat", {}).get("id", ""))
    msg_id = msg_obj.get("message_id")
    data = cq.get("data", "")

    if chat_id != str(ADMIN_CHAT_ID):
        return answer_cb(cb_id, "Akses ditolak.", True)

    if is_duplicate_callback(cb_id, chat_id, data):
        return answer_cb_async(cb_id)

    USER_STATE.pop(chat_id, None)

    has_custom_alert = (
        data in ("m:reset_all", "m:rst_trial")
        or data.startswith(("vid_size:", "off_", "del_", "set_theme:", "acc_topup:", "rej_topup:", "u_rstmac:", "u_kick:", "u_bal:", "u_zbal:", "u_hr:", "u_stop:", "u_del:"))
    )
    if not has_custom_alert:
        answer_cb_async(cb_id)

    conn = get_db()
    now = int(time.time())
    try:
        if data == "m:menu":
            edit_or_send(chat_id, msg_id, "🎛️ <b>PANEL ADMIN WIFI CLOUD</b>\nSilakan pilih menu pengelolaan di bawah:", main_menu_kb())

        elif data == "m:promo_video":
            ver = (conn.execute("SELECT value FROM settings WHERE key = 'promo_video_ver'").fetchone() or {"value": "0"})["value"]
            mode = (conn.execute("SELECT value FROM settings WHERE key = 'promo_video_mode'").fetchone() or {"value": "horizontal"})["value"]
            vw = (conn.execute("SELECT value FROM settings WHERE key = 'promo_video_w'").fetchone() or {"value": "100%"})["value"]
            vh = (conn.execute("SELECT value FROM settings WHERE key = 'promo_video_h'").fetchone() or {"value": "210px"})["value"]
            has_vid = os.path.exists(os.path.join(WEB_DIR, "promo.mp4"))
            st_lbl = "🟢 <b>Aktif (Autoplay + Suara + Loop)</b>" if (ver != "0" and has_vid) else "⚪ <b>Nonaktif (Kotak Video Tersembunyi)</b>"
            mode_lbl = VIDEO_MODE_LABELS.get(mode, mode)
            if mode == "custom":
                mode_lbl += f" ({vw} x {vh})"
            set_user_state(chat_id, {"mode": "wait_promo_video", "anchor_msg_id": msg_id})
            edit_or_send(
                chat_id, msg_id,
                f"🎬 <b>PENGATURAN VIDEO IKLAN (ATAS KARTU UTAMA)</b>\n\n"
                f"• Status: {st_lbl}\n"
                f"• Ukuran Kotak: <b>{mode_lbl}</b>\n"
                f"• Batas Ukuran File: <b>Maksimal 20 MB (MP4 H.264)</b>\n\n"
                f"📤 <b>Kirim / upload video iklan MP4</b> langsung ke chat ini, atau pilih ukuran kotak iklan di bawah:",
                {"inline_keyboard": [
                    [{"text": "📺 Horizontal (16:9)", "callback_data": "vid_size:horizontal"}, {"text": "📱 Vertikal (9:16)", "callback_data": "vid_size:vertical"}],
                    [{"text": "📐 Custom Size (Bebas Ukuran)", "callback_data": "vid_size:custom"}],
                    [{"text": "🚫 Nonaktifkan Iklan Video", "callback_data": "off_promo_video"}],
                    [{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}]
                ]}
            )

        elif data.startswith("vid_size:"):
            chosen_sz = data.split(":", 1)[1].strip()
            if chosen_sz in ("horizontal", "vertical"):
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_mode', ?)", (chosen_sz,))
                db_clean_commit(conn)
                set_user_state(chat_id, {"mode": "wait_promo_video", "anchor_msg_id": msg_id})
                lbl = VIDEO_MODE_LABELS[chosen_sz]
                answer_cb_async(cb_id, f"✅ Ukuran diubah ke {lbl}")
                edit_or_send(
                    chat_id, msg_id,
                    f"✅ <b>UKURAN KOTAK VIDEO DIPERBARUI!</b>\n\n"
                    f"Mode Ukuran Aktif: <b>{lbl}</b>\n\n"
                    f"📤 Silakan <b>kirim/upload video iklan (Max 20 MB)</b> sekarang jika ingin memperbarui video, atau tekan Menu Utama jika sudah selesai.",
                    {"inline_keyboard": [[{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}]]}
                )
            elif chosen_sz == "custom":
                set_user_state(chat_id, {"mode": "wait_promo_video_size", "anchor_msg_id": msg_id})
                answer_cb_async(cb_id)
                edit_or_send(
                    chat_id, msg_id,
                    "📐 <b>CUSTOM SIZE KOTAK VIDEO IKLAN</b>\n\n"
                    "Kirim ukuran bebas dengan format:\n<code>Lebar x Tinggi</code>\n\n"
                    "Contoh:\n"
                    "• <code>100% x 220px</code> (Lebar penuh, tinggi 220px)\n"
                    "• <code>320px x 180px</code> (Ukuran pixel bebas)\n"
                    "• <code>260px x 360px</code> (Kotak vertikal bebas)",
                    {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": "m:promo_video"}]]}
                )

        elif data == "off_promo_video":
            clean_old_video_files()
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_ver', '0')")
            db_clean_commit(conn)
            answer_cb_async(cb_id, "🚫 Video iklan dinonaktifkan!")
            edit_or_send(
                chat_id, msg_id,
                "🚫 <b>VIDEO IKLAN DINONAKTIFKAN!</b>\n\n"
                "File video lama telah dihapus bersih dan tata letak web voucher telah kembali seperti semula.",
                main_menu_kb()
            )

        elif data == "m:promo_text":
            row = conn.execute("SELECT value FROM settings WHERE key = 'promo_text'").fetchone()
            cur_txt = row["value"] if row else ""
            set_user_state(chat_id, {"mode": "wait_promo_text", "anchor_msg_id": msg_id})
            status_view = f"<code>{cur_txt}</code>" if cur_txt else "<i>(Saat ini Nonaktif / Kosong)</i>"
            edit_or_send(
                chat_id, msg_id,
                f"📢 <b>RUNNING TEXT IKLAN (TEKS BERJALAN)</b>\n\n"
                f"Teks Aktif Saat Ini:\n{status_view}\n\n"
                f"✍️ <b>Kirim teks iklan baru</b> langsung ke chat ini untuk memperbarui kotak running text di web portal.",
                {"inline_keyboard": [
                    [{"text": "🚫 Nonaktifkan Running Text", "callback_data": "off_promo_text"}],
                    [{"text": "❌ Batal / Menu Utama", "callback_data": "m:menu"}]
                ]}
            )

        elif data == "off_promo_text":
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_text', '')")
            db_clean_commit(conn)
            answer_cb_async(cb_id, "✅ Running Text Iklan dinonaktifkan!")
            edit_or_send(chat_id, msg_id, "🚫 <b>RUNNING TEXT IKLAN DINONAKTIFKAN</b>\nKotak teks berjalan di web portal telah disembunyikan.", main_menu_kb())

        elif data == "m:promo_img":
            row = conn.execute("SELECT value FROM settings WHERE key = 'promo_img_ver'").fetchone()
            ver = row["value"] if row else "0"
            has_file = os.path.exists(os.path.join(WEB_DIR, "promo.jpg")) or os.path.exists(os.path.join(WEB_DIR, "promo.png"))
            set_user_state(chat_id, {"mode": "wait_promo_img", "anchor_msg_id": msg_id})
            st_lbl = "🟢 <b>Aktif (Terpasang)</b>" if (ver != "0" and has_file) else "⚪ <b>Belum Ada Foto Poster</b>"
            edit_or_send(
                chat_id, msg_id,
                f"🖼️ <b>POSTER IKLAN FOTO (KOTAK VERTIKAL BESAR)</b>\n\n"
                f"Status Poster: {st_lbl}\n\n"
                f"📤 <b>Kirim / upload foto poster vertikal baru</b> langsung ke chat ini (foto lama otomatis terhapus bersih).",
                {"inline_keyboard": [
                    [{"text": "🗑️ Hapus Foto Poster", "callback_data": "del_promo_img"}],
                    [{"text": "❌ Batal / Menu Utama", "callback_data": "m:menu"}]
                ]}
            )

        elif data == "del_promo_img":
            clean_old_promo_files()
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_img_ver', '0')")
            db_clean_commit(conn)
            answer_cb_async(cb_id, "🗑️ Foto poster lama dihapus bersih!")
            edit_or_send(chat_id, msg_id, "🗑️ <b>FOTO POSTER IKLAN DIHAPUS!</b>\nFile gambar lama telah dihapus permanen dari penyimpanan router.", main_menu_kb())

        elif data == "m:theme":
            cur_th = conn.execute("SELECT value FROM settings WHERE key = 'theme'").fetchone()
            active_key = cur_th["value"] if cur_th else "classic"
            active_name = THEME_LABELS.get(active_key, active_key)
            btns = []
            for k, label in THEME_LABELS.items():
                mark = "✅ " if k == active_key else ""
                btns.append([{"text": f"{mark}{label}", "callback_data": f"set_theme:{k}"}])
            btns.append([{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}])
            edit_or_send(
                chat_id, msg_id,
                f"🎨 <b>TEMA PORTAL VOUCHER</b>\n\nTema Aktif Saat Ini:\n<b>{active_name}</b>\n\nPilih tema tampilan baru di bawah:",
                {"inline_keyboard": btns}
            )

        elif data.startswith("set_theme:"):
            chosen = data.split(":", 1)[1].strip()
            if chosen in THEME_LABELS:
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('theme', ?)", (chosen,))
                db_clean_commit(conn)
                lbl = THEME_LABELS[chosen]
                answer_cb_async(cb_id, f"✅ Tema diubah ke {lbl}")
                edit_or_send(chat_id, msg_id, f"✅ <b>TEMA PORTAL VOUCHER DIPERBARUI!</b>\n\nTampilan portal kini menggunakan:\n<b>{lbl}</b>", main_menu_kb())
            else:
                answer_cb_async(cb_id, "Tema tidak valid.", True)

        elif data == "m:stats":
            tot_u = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            tot_bal = conn.execute("SELECT COALESCE(SUM(balance),0) FROM users").fetchone()[0]
            tot_inc = conn.execute("SELECT COALESCE(SUM(amount),0) FROM topups WHERE status='APPROVED'").fetchone()[0]
            act_u = conn.execute("SELECT fullname, username, speed_mbps, active_until FROM users WHERE active_until > ? ORDER BY active_until ASC", (now,)).fetchall()
            act_tr = conn.execute("SELECT COUNT(*) FROM trials WHERE expires_at > ?", (now,)).fetchone()[0]
            nds = get_nds_clients()
            auth_cnt = sum(1 for _, c in nds.items() if c.get("state") == "Authenticated")

            lines = [
                "📊 <b>STATISTIK & PENGGUNA AKTIF</b>\n",
                f"• Total Akun Terdaftar: <b>{tot_u} akun</b>",
                f"• Total Saldo Akun: <b>Rp {int(tot_bal):,}</b>",
                f"• Total Top Up Masuk: <b>Rp {int(tot_inc):,}</b>",
                f"• Perangkat Online (NDS): <b>{auth_cnt} perangkat</b>",
                f"• Uji Coba 10 Menit Aktif: <b>{act_tr} perangkat</b>\n",
                "<b>🎟️ Voucher Aktif Saat Ini:</b>"
            ]
            if act_u:
                for r in act_u:
                    rem = max(0, int(r["active_until"]) - now)
                    lines.append(f"• <b>{r['fullname']}</b> (<code>{r['username']}</code>) — {r['speed_mbps']} Mbps | Sisa <b>{dur_str(rem)}</b>")
            else:
                lines.append("<i>Belum ada voucher aktif saat ini.</i>")
            edit_or_send(chat_id, msg_id, "\n".join(lines), main_menu_kb())

        elif data == "m:pending":
            rows = conn.execute("SELECT * FROM topups WHERE status = 'PENDING' ORDER BY id ASC").fetchall()
            if not rows:
                edit_or_send(chat_id, msg_id, "✅ Tidak ada permintaan Top Up QRIS yang pending.", main_menu_kb())
            else:
                for idx, r in enumerate(rows):
                    kb = {"inline_keyboard": [[{"text": f"✅ ACC (+Rp {int(r['amount']):,})", "callback_data": f"acc_topup:{r['id']}"}, {"text": "❌ Tolak", "callback_data": f"rej_topup:{r['id']}"}], [{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}]]}
                    body_txt = f"⏳ <b>TOP UP PENDING #{r['id']}</b>\nNama: {r['fullname']} (<code>{r['username']}</code>)\nWA: {r['phone']}\nNominal: <b>Rp {int(r['amount']):,}</b>\nCatatan: {r['note'] or '-'}\nWaktu: {r['created_at']}"
                    if idx == 0:
                        edit_or_send(chat_id, msg_id, body_txt, kb)
                    else:
                        send_msg(chat_id, body_txt, kb)

        elif data.startswith("acc_topup:"):
            tid = int(data.split(":")[1])
            t = conn.execute("SELECT * FROM topups WHERE id = ?", (tid,)).fetchone()
            if not t:
                answer_cb_async(cb_id, "Data tidak ditemukan.", True)
            elif t["status"] != "PENDING":
                answer_cb_async(cb_id, f"Sudah diproses ({t['status']}).", True)
            else:
                conn.execute("UPDATE topups SET status = 'APPROVED' WHERE id = ?", (tid,))
                conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (int(t["amount"]), t["user_id"]))
                conn.execute("UPDATE transactions SET status = 'SUCCESS' WHERE username = ? AND title LIKE ? AND status = 'PENDING'", (t["username"], f"%#{tid}%"))
                db_clean_commit(conn)
                u_new = conn.execute("SELECT balance FROM users WHERE id = ?", (t["user_id"],)).fetchone()
                new_b = int(u_new["balance"]) if u_new else 0
                answer_cb_async(cb_id, f"✅ Top Up #{tid} Berhasil di-ACC!")
                edit_or_send(chat_id, msg_id, f"✅ <b>TOP UP #{tid} DISETUJUI!</b>\nClient: <b>{t['fullname']}</b> (<code>{t['username']}</code>)\nNominal: <b>+Rp {int(t['amount']):,}</b>\nSaldo Sekarang: <b>Rp {new_b:,}</b>", main_menu_kb())

        elif data.startswith("rej_topup:"):
            tid = int(data.split(":")[1])
            t = conn.execute("SELECT * FROM topups WHERE id = ?", (tid,)).fetchone()
            if t and t["status"] == "PENDING":
                conn.execute("UPDATE topups SET status = 'REJECTED' WHERE id = ?", (tid,))
                conn.execute("UPDATE transactions SET status = 'REJECTED' WHERE username = ? AND title LIKE ? AND status = 'PENDING'", (t["username"], f"%#{tid}%"))
                db_clean_commit(conn)
                answer_cb_async(cb_id, f"❌ Top Up #{tid} ditolak.")
                edit_or_send(chat_id, msg_id, f"❌ <b>TOP UP #{tid} DITOLAK</b>\nClient: {t['fullname']} (<code>{t['username']}</code>) — Rp {int(t['amount']):,}", main_menu_kb())
            else:
                answer_cb_async(cb_id, "Sudah diproses sebelumnya.", True)

        elif data == "m:clients":
            rows = conn.execute("SELECT * FROM users ORDER BY id DESC LIMIT 30").fetchall()
            if not rows:
                edit_or_send(chat_id, msg_id, "Belum ada client terdaftar.", main_menu_kb())
            else:
                out = ["👥 <b>DAFTAR AKUN CLIENT TERDAFTAR</b>\n"]
                for idx, r in enumerate(rows, 1):
                    rem = max(0, int(r["active_until"]) - now)
                    st = f"🟢 {r['speed_mbps']}Mbps ({dur_str(rem)})" if rem > 0 else "⚪ Nonaktif"
                    out.append(f"{idx}. <b>{r['fullname']}</b> | User: <code>{r['username']}</code> | Pass: <code>{r['password']}</code>\n    Saldo: <b>Rp {int(r['balance']):,}</b> | {st}")
                edit_or_send(chat_id, msg_id, "\n".join(out), main_menu_kb())

        elif data == "m:manage":
            rows = conn.execute("SELECT id, fullname, username, active_until FROM users ORDER BY id DESC LIMIT 50").fetchall()
            if not rows:
                edit_or_send(chat_id, msg_id, "Belum ada client terdaftar.", main_menu_kb())
            else:
                btns = []
                for r in rows:
                    rem = max(0, int(r["active_until"]) - now)
                    badge = "🟢" if rem > 0 else "⚪"
                    btns.append([{"text": f"{badge} {r['fullname']} ({r['username']})", "callback_data": f"sel_u:{r['id']}"}])
                btns.append([{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}])
                edit_or_send(chat_id, msg_id, "🔍 <b>KELOLA CLIENT</b>\nPilih akun client di bawah untuk pindah HP, kick, atur saldo, atau paket:", {"inline_keyboard": btns})

        elif data.startswith("sel_u:"):
            uid = int(data.split(":")[1])
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_rstmac:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            if u:
                old_mac = u["last_mac"] or ""
                conn.execute("UPDATE users SET last_mac = '' WHERE id = ?", (uid,))
                db_clean_commit(conn)
                deauth_async(old_mac, do_reload=True)
                answer_cb_async(cb_id, "✅ Kunci HP direset! Akun siap login di HP baru.")
                return show_user_detail(chat_id, uid, msg_id, "✅ <i>Kunci HP direset (siap login di HP baru)</i>")
            answer_cb_async(cb_id, "Akun tidak ditemukan.", True)
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_kick:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            if u and u["last_mac"]:
                deauth_async(u["last_mac"], do_reload=False)
                answer_cb_async(cb_id, "🔌 Koneksi Wi-Fi client diputus.")
                return show_user_detail(chat_id, uid, msg_id, "🔌 <i>Koneksi Wi-Fi client diputus</i>")
            answer_cb_async(cb_id, "Client belum terhubung ke Wi-Fi.", True)
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_bal:"):
            _, uid_s, amt_s = data.split(":")
            uid, amt = int(uid_s), int(amt_s)
            u = conn.execute("SELECT username, balance FROM users WHERE id = ?", (uid,)).fetchone()
            if u:
                cur_b = int(u["balance"])
                new_b = max(0, cur_b + amt)
                diff = new_b - cur_b
                conn.execute("UPDATE users SET balance = ? WHERE id = ?", (new_b, uid))
                if diff != 0:
                    title = "Top Up Manual Admin" if diff > 0 else "Koreksi Saldo Admin"
                    conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, ?, 'SUCCESS')", (u["username"], title, diff))
                db_clean_commit(conn)
                sign_txt = f"+Rp {diff:,}" if diff >= 0 else f"-Rp {abs(diff):,}"
                answer_cb_async(cb_id, f"✅ Saldo {sign_txt} | Total: Rp {new_b:,}")
                return show_user_detail(chat_id, uid, msg_id, f"✅ <i>Saldo diperbarui ({sign_txt})</i>")
            answer_cb_async(cb_id, "Akun tidak ditemukan.", True)
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_cbal:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT fullname, username, balance FROM users WHERE id = ?", (uid,)).fetchone()
            if not u:
                return edit_or_send(chat_id, msg_id, "❌ Akun tidak ditemukan.", main_menu_kb())
            set_user_state(chat_id, {"mode": "custom_bal", "uid": uid, "anchor_msg_id": msg_id})
            edit_or_send(
                chat_id, msg_id,
                f"✏️ <b>ATUR SALDO CUSTOM</b>\n\n"
                f"Client: <b>{u['fullname']}</b> (<code>{u['username']}</code>)\n"
                f"Saldo Saat Ini: <b>Rp {int(u['balance']):,}</b>\n\n"
                f"Ketik nominal saldo di chat ini:\n"
                f"• <code>5000</code> → Set saldo pas menjadi <b>Rp 5.000</b>\n"
                f"• <code>+5000</code> → Tambah saldo <b>+Rp 5.000</b>\n"
                f"• <code>-2000</code> → Potong saldo <b>-Rp 2.000</b>\n\n"
                f"Atau gunakan tombol koreksi cepat di bawah:",
                {"inline_keyboard": [
                    [{"text": "➖ Rp 1.000", "callback_data": f"u_bal:{uid}:-1000"}, {"text": "➖ Rp 3.000", "callback_data": f"u_bal:{uid}:-3000"}],
                    [{"text": "➖ Rp 5.000", "callback_data": f"u_bal:{uid}:-5000"}, {"text": "➖ Rp 10.000", "callback_data": f"u_bal:{uid}:-10000"}],
                    [{"text": "❌ Batal", "callback_data": f"sel_u:{uid}"}]
                ]}
            )

        elif data.startswith("u_zbal:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT username, balance FROM users WHERE id = ?", (uid,)).fetchone()
            if u:
                old_b = int(u["balance"])
                conn.execute("UPDATE users SET balance = 0 WHERE id = ?", (uid,))
                if old_b > 0:
                    conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, ?, 'SUCCESS')", (u["username"], "Reset Saldo Admin", -old_b))
                db_clean_commit(conn)
                answer_cb_async(cb_id, "💸 Saldo direset menjadi Rp 0.")
                return show_user_detail(chat_id, uid, msg_id, "💸 <i>Saldo direset menjadi Rp 0</i>")
            answer_cb_async(cb_id, "Akun tidak ditemukan.", True)
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_hr:"):
            _, uid_s, hr_s = data.split(":")
            uid, hr = int(uid_s), int(hr_s)
            u = conn.execute("SELECT username, active_until, speed_mbps FROM users WHERE id = ?", (uid,)).fetchone()
            if u:
                base = max(now, int(u["active_until"]))
                spd = int(u["speed_mbps"]) if int(u["speed_mbps"]) > 0 else 10
                conn.execute("UPDATE users SET active_until = ?, speed_mbps = ? WHERE id = ?", (base + hr * 3600, spd, uid))
                conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, 0, 'SUCCESS')", (u["username"], f"Bonus +{hr} Jam Admin ({spd} Mbps)"))
                db_clean_commit(conn)
                reload_limiter()
                answer_cb_async(cb_id, f"⏱️ +{hr} Jam aktif ditambahkan ({spd} Mbps).")
                return show_user_detail(chat_id, uid, msg_id, f"⏱️ <i>+{hr} Jam aktif ditambahkan ({spd} Mbps)</i>")
            answer_cb_async(cb_id, "Akun tidak ditemukan.", True)
            return show_user_detail(chat_id, uid, msg_id)

        elif data.startswith("u_chr:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT fullname, username, active_until, speed_mbps FROM users WHERE id = ?", (uid,)).fetchone()
            if not u:
                return edit_or_send(chat_id, msg_id, "❌ Akun tidak ditemukan.", main_menu_kb())
            rem = max(0, int(u["active_until"]) - now)
            cur_st = f"{u['speed_mbps']} Mbps | Sisa {dur_str(rem)}" if rem > 0 else "Tidak Aktif"
            set_user_state(chat_id, {"mode": "custom_hr", "uid": uid, "anchor_msg_id": msg_id})
            edit_or_send(
                chat_id, msg_id,
                f"⏳ <b>CUSTOM DURASI PAKET</b>\n\n"
                f"Client: <b>{u['fullname']}</b> (<code>{u['username']}</code>)\n"
                f"Status Saat Ini: <b>{cur_st}</b>\n\n"
                f"Kirim penyesuaian jam di chat ini:\n"
                f"• <code>12</code> atau <code>+12</code> → Tambah <b>12 Jam</b>\n"
                f"• <code>-3</code> → Kurangi <b>3 Jam</b>\n"
                f"• <code>24 | 20</code> → Tambah <b>24 Jam</b> kecepatan <b>20 Mbps</b>",
                {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": f"sel_u:{uid}"}]]}
            )

        elif data.startswith("u_stop:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT username, last_mac FROM users WHERE id = ?", (uid,)).fetchone()
            old_mac = u["last_mac"] if u else ""
            conn.execute("UPDATE users SET active_until = 0, speed_mbps = 0 WHERE id = ?", (uid,))
            if u:
                conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, 'Paket Dihentikan Admin', 0, 'SUCCESS')", (u["username"],))
            db_clean_commit(conn)
            deauth_async(old_mac, do_reload=True)
            answer_cb_async(cb_id, "⛔ Paket aktif dihentikan & Wi-Fi diputus.")
            return show_user_detail(chat_id, uid, msg_id, "⛔ <i>Paket aktif dihentikan & Wi-Fi diputus</i>")

        elif data.startswith("u_del:"):
            uid = int(data.split(":")[1])
            u = conn.execute("SELECT fullname, last_mac FROM users WHERE id = ?", (uid,)).fetchone()
            if u:
                old_mac = u["last_mac"] or ""
                conn.execute("DELETE FROM users WHERE id = ?", (uid,))
                db_clean_commit(conn)
                deauth_async(old_mac, do_reload=True)
                answer_cb_async(cb_id, f"🗑️ Akun {u['fullname']} dihapus.")
            edit_or_send(chat_id, msg_id, "🗑️ Akun client telah dihapus permanen.", main_menu_kb())

        elif data == "m:reset_all":
            nds = get_nds_clients()
            macs = [info["mac"] for _, info in nds.items() if info.get("state") == "Authenticated" and info.get("mac")]
            cnt = len(macs)
            deauth_async(macs, do_reload=True)
            answer_cb_async(cb_id, f"✅ {cnt} koneksi berhasil direset!")
            edit_or_send(chat_id, msg_id, f"✅ <b>KONEKSI BERHASIL DIRESET!</b>\nSebanyak <b>{cnt} perangkat</b> telah diputus dan portal web voucher aktif kembali untuk semua client.", main_menu_kb())

        elif data == "m:qris":
            set_user_state(chat_id, {"mode": "wait_qris", "anchor_msg_id": msg_id})
            edit_or_send(chat_id, msg_id, "🖼️ <b>UPDATE GAMBAR QRIS</b>\nSilakan kirim/upload <b>foto gambar QRIS baru</b> langsung ke chat ini sekarang.", {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": "m:menu"}]]})

        elif data == "m:pkgs":
            pkgs = conn.execute("SELECT * FROM packages ORDER BY price ASC").fetchall()
            lines = ["📦 <b>DAFTAR PAKET HARGA VOUCHER</b>\n"]
            btns = []
            for p in pkgs:
                lines.append(f"• <b>{p['name']}</b> — Rp {int(p['price']):,} ({p['speed_mbps']} Mbps | {p['duration_hours']} Jam)")
                btns.append([{"text": f"✏️ Edit: {p['name']}", "callback_data": f"ed_pkg:{p['id']}"}])
            btns.append([{"text": "➕ Tambah Paket Baru", "callback_data": "add_pkg"}])
            btns.append([{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}])
            edit_or_send(chat_id, msg_id, "\n".join(lines), {"inline_keyboard": btns})

        elif data.startswith("ed_pkg:"):
            pid = int(data.split(":")[1])
            p = conn.execute("SELECT * FROM packages WHERE id = ?", (pid,)).fetchone()
            if p:
                set_user_state(chat_id, {"mode": "edit_pkg", "pkg_id": pid, "anchor_msg_id": msg_id})
                edit_or_send(chat_id, msg_id, f"✏️ <b>EDIT PAKET: {p['name']}</b>\nKirim format baru:\n<code>Nama Paket | Harga | SpeedMbps | DurasiJam</code>\n\nContoh:\n<code>{p['name']} | {p['price']} | {p['speed_mbps']} | {p['duration_hours']}</code>", {"inline_keyboard": [[{"text": "🗑️ Hapus Paket", "callback_data": f"del_pkg:{pid}"}, {"text": "❌ Batal", "callback_data": "m:pkgs"}]]})

        elif data.startswith("del_pkg:"):
            pid = int(data.split(":")[1])
            conn.execute("DELETE FROM packages WHERE id = ?", (pid,))
            db_clean_commit(conn)
            answer_cb_async(cb_id, "🗑️ Paket dihapus.")
            edit_or_send(chat_id, msg_id, "🗑️ Paket voucher berhasil dihapus.", main_menu_kb())

        elif data == "add_pkg":
            set_user_state(chat_id, {"mode": "add_pkg", "anchor_msg_id": msg_id})
            edit_or_send(chat_id, msg_id, "➕ <b>TAMBAH PAKET VOUCHER BARU</b>\nKirim format:\n<code>Nama Paket | Harga | SpeedMbps | DurasiJam</code>\n\nContoh:\n<code>Paket Harian 5K | 5000 | 10 | 12</code>", {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": "m:pkgs"}]]})

        elif data == "m:rst_trial":
            cnt_tr = conn.execute("SELECT COUNT(*) FROM trials").fetchone()[0]
            tr_rows = conn.execute("SELECT mac FROM trials WHERE expires_at > ?", (now,)).fetchall()
            tr_macs = [r["mac"] for r in tr_rows if r["mac"]]
            conn.execute("DELETE FROM trials")
            db_clean_commit(conn)
            deauth_async(tr_macs, do_reload=True)
            answer_cb_async(cb_id, f"✅ BERHASIL! {cnt_tr} kuota Uji Coba Gratis direset.")
            edit_or_send(chat_id, msg_id, f"✅ <b>RESET UJI COBA GRATIS BERHASIL!</b>\n\nTotal riwayat uji coba dibersihkan: <b>{cnt_tr} perangkat</b>.\nSemua HP kini dapat menggunakan tombol <b>Uji Coba Gratis 10 Menit</b> kembali.", main_menu_kb())

        elif data == "m:router":
            cur_th = conn.execute("SELECT value FROM settings WHERE key = 'theme'").fetchone()
            active_key = cur_th["value"] if cur_th else "classic"
            active_name = THEME_LABELS.get(active_key, active_key)
            try:
                up = subprocess.check_output(["uptime"], timeout=3).decode("utf-8").strip()
            except Exception:
                up = "-"
            try:
                mem_raw = subprocess.check_output(["free", "-m"], timeout=3).decode("utf-8").splitlines()
                mem_line = mem_raw[1].split() if len(mem_raw) > 1 else []
                mem_txt = f"{mem_line[2]}MB / {mem_line[1]}MB" if len(mem_line) >= 3 else "-"
            except Exception:
                mem_txt = "-"
            try:
                tc_cnt = subprocess.check_output("tc class show dev br-voucher 2>/dev/null | grep -E 'htb 1:[1-9][0-9]+' | grep -v '1:999' | wc -l", shell=True, timeout=3).decode("utf-8").strip()
            except Exception:
                tc_cnt = "0"
            edit_or_send(chat_id, msg_id, f"⚙️ <b>STATUS ROUTER & ENGINE VOUCHER</b>\n\n• Tema Web Aktif: <b>{active_name}</b>\n• Uptime: <code>{up}</code>\n• Penggunaan RAM: <b>{mem_txt}</b>\n• Rule Limit 1:1 Aktif: <b>{tc_cnt} perangkat</b>\n• Database: <code>/etc/VOUCHER/data/voucher.db</code> (Aman)", main_menu_kb())
    finally:
        conn.close()

def handle_message(msg):
    chat_id = str(msg.get("chat", {}).get("id", ""))
    if chat_id != str(ADMIN_CHAT_ID):
        return

    st = get_user_state(chat_id)
    anchor_id = st.get("anchor_msg_id") if st else None

    if st and st.get("mode") == "wait_promo_video":
        file_id, file_size = "", 0
        if "video" in msg:
            file_id = msg["video"]["file_id"]
            file_size = int(msg["video"].get("file_size", 0))
        elif "document" in msg and str(msg["document"].get("mime_type", "")).startswith("video/"):
            file_id = msg["document"]["file_id"]
            file_size = int(msg["document"].get("file_size", 0))
        if file_id:
            if file_size > MAX_VIDEO_BYTES:
                mb = round(file_size / (1024 * 1024), 1)
                return send_msg(chat_id, f"⚠️ <b>UKURAN VIDEO TERLALU BESAR ({mb} MB)</b>\nBatas maksimal unggahan langsung via Bot Telegram adalah <b>20 MB</b>.")
            edit_or_send(chat_id, anchor_id, "⏳ <b>PROSES UPLOAD VIDEO IKLAN...</b>\nSedang mengunduh dan menyimpan video ke penyimpanan router...")
            os.makedirs(WEB_DIR, exist_ok=True)
            tmp_vid = os.path.join(WEB_DIR, "promo_vid_tmp")
            if os.path.exists(tmp_vid):
                try: os.remove(tmp_vid)
                except Exception: pass
            ok, err = download_tg_file(file_id, tmp_vid, timeout=90)
            if ok:
                for old_fn in ("promo.webm", "promo.mov"):
                    old_fp = os.path.join(WEB_DIR, old_fn)
                    if os.path.exists(old_fp):
                        try: os.remove(old_fp)
                        except Exception: pass
                final_vid = os.path.join(WEB_DIR, "promo.mp4")
                os.replace(tmp_vid, final_vid)
                sz_mb = round(os.path.getsize(final_vid) / (1024 * 1024), 2)
                ver = str(int(time.time()))
                conn = get_db()
                try:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_ver', ?)", (ver,))
                    db_clean_commit(conn)
                finally:
                    conn.close()
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, f"✅ <b>VIDEO IKLAN SUKSES DI-UPLOAD!</b>\n• Ukuran File: <b>{sz_mb} MB</b>\n• Status: <b>Langsung Aktif (Suara Otomatis + Loop)</b>", main_menu_kb())
            if os.path.exists(tmp_vid):
                try: os.remove(tmp_vid)
                except Exception: pass
            return send_msg(chat_id, f"❌ <b>GAGAL UPLOAD VIDEO</b>\nKeterangan: <code>{err}</code>")

    if st and st.get("mode") == "wait_qris":
        file_id = ""
        if "photo" in msg:
            file_id = msg["photo"][-1]["file_id"]
        elif "document" in msg and str(msg["document"].get("mime_type", "")).startswith("image/"):
            file_id = msg["document"]["file_id"]
        if file_id:
            os.makedirs(WEB_DIR, exist_ok=True)
            tmp_qris = os.path.join(WEB_DIR, "qris_tmp.jpg")
            qris_dst = os.path.join(WEB_DIR, "qris.jpg")
            ok, _ = download_tg_file(file_id, tmp_qris, timeout=30)
            if ok:
                os.replace(tmp_qris, qris_dst)
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, "✅ <b>GAMBAR QRIS BERHASIL DIPERBARUI!</b>", main_menu_kb())
            return send_msg(chat_id, "❌ Gagal mengunduh gambar QRIS, silakan coba kirim ulang.")

    if st and st.get("mode") == "wait_promo_img":
        file_id = ""
        if "photo" in msg:
            file_id = msg["photo"][-1]["file_id"]
        elif "document" in msg and str(msg["document"].get("mime_type", "")).startswith("image/"):
            file_id = msg["document"]["file_id"]
        if file_id:
            os.makedirs(WEB_DIR, exist_ok=True)
            tmp_img = os.path.join(WEB_DIR, "promo_tmp.jpg")
            ok, _ = download_tg_file(file_id, tmp_img, timeout=30)
            if ok:
                for fn in ("promo.png", "promo.webp"):
                    fp = os.path.join(WEB_DIR, fn)
                    if os.path.exists(fp):
                        try: os.remove(fp)
                        except Exception: pass
                promo_dst = os.path.join(WEB_DIR, "promo.jpg")
                os.replace(tmp_img, promo_dst)
                ver = str(int(time.time()))
                conn = get_db()
                try:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_img_ver', ?)", (ver,))
                    db_clean_commit(conn)
                finally:
                    conn.close()
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, "✅ <b>POSTER IKLAN FOTO BERHASIL DIPERBARUI!</b>", main_menu_kb())
            return send_msg(chat_id, "❌ Gagal mengunduh foto poster, silakan coba kirim ulang.")

    text = (msg.get("text") or "").strip()
    if not text:
        return

    if st and st.get("mode") == "custom_bal" and not text.startswith("/"):
        uid = int(st.get("uid", 0))
        op, val = parse_rupiah_delta(text)
        if op is None:
            return send_msg(chat_id, "❌ Format nominal tidak valid. Contoh: <code>5000</code>, <code>+5000</code>, atau <code>-2000</code>.", {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": f"sel_u:{uid}"}]]})
        conn = get_db()
        try:
            u = conn.execute("SELECT fullname, username, balance FROM users WHERE id = ?", (uid,)).fetchone()
            if not u:
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, "❌ Akun client tidak ditemukan.", main_menu_kb())
            old_b = int(u["balance"])
            new_b = max(0, val) if op == "set" else (old_b + val if op == "add" else max(0, old_b - val))
            diff = new_b - old_b
            conn.execute("UPDATE users SET balance = ? WHERE id = ?", (new_b, uid))
            if diff != 0:
                tx_title = "Top Up Manual Admin" if diff > 0 else "Koreksi Saldo Admin"
                conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, ?, 'SUCCESS')", (u["username"], tx_title, diff))
            db_clean_commit(conn)
        finally:
            conn.close()
        USER_STATE.pop(chat_id, None)
        diff_lbl = f"+Rp {diff:,}" if diff > 0 else (f"-Rp {abs(diff):,}" if diff < 0 else "Rp 0 (Tetap)")
        return show_user_detail(chat_id, uid, None, f"✅ <i>Saldo diperbarui ({diff_lbl} → Rp {new_b:,})</i>")

    if st and st.get("mode") == "custom_hr" and not text.startswith("/"):
        uid = int(st.get("uid", 0))
        parts = [p.strip() for p in text.split("|")]
        try:
            hr_delta = int(parts[0])
            custom_spd = int(parts[1]) if len(parts) >= 2 else 0
            if hr_delta == 0:
                raise ValueError("zero")
        except Exception:
            return send_msg(chat_id, "❌ Format durasi tidak valid. Contoh: <code>12</code>, <code>-3</code>, atau <code>24 | 20</code>.", {"inline_keyboard": [[{"text": "❌ Batal", "callback_data": f"sel_u:{uid}"}]]})
        conn = get_db()
        now = int(time.time())
        old_mac = ""
        try:
            u = conn.execute("SELECT fullname, username, active_until, speed_mbps, last_mac FROM users WHERE id = ?", (uid,)).fetchone()
            if not u:
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, "❌ Akun client tidak ditemukan.", main_menu_kb())
            cur_until = int(u["active_until"])
            spd = custom_spd if custom_spd > 0 else (int(u["speed_mbps"]) if int(u["speed_mbps"]) > 0 else 10)
            if hr_delta > 0:
                new_until = max(now, cur_until) + (hr_delta * 3600)
                conn.execute("UPDATE users SET active_until = ?, speed_mbps = ? WHERE id = ?", (new_until, spd, uid))
                conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, 0, 'SUCCESS')", (u["username"], f"Bonus +{hr_delta} Jam Admin ({spd} Mbps)"))
                info_txt = f"⏱️ <i>Durasi ditambah +{hr_delta} Jam ({spd} Mbps)</i>"
            else:
                new_until = cur_until + (hr_delta * 3600)
                if new_until <= now:
                    old_mac = u["last_mac"] or ""
                    conn.execute("UPDATE users SET active_until = 0, speed_mbps = 0 WHERE id = ?", (uid,))
                    conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, 'Durasi Paket Dihabiskan Admin', 0, 'SUCCESS')", (u["username"],))
                    info_txt = f"⛔ <i>Durasi dikurangi {abs(hr_delta)} Jam hingga habis & koneksi diputus</i>"
                else:
                    conn.execute("UPDATE users SET active_until = ?, speed_mbps = ? WHERE id = ?", (new_until, spd, uid))
                    conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, 0, 'SUCCESS')", (u["username"], f"Koreksi -{abs(hr_delta)} Jam Admin"))
                    info_txt = f"⏳ <i>Durasi dikurangi -{abs(hr_delta)} Jam ({spd} Mbps)</i>"
            db_clean_commit(conn)
        finally:
            conn.close()
        deauth_async(old_mac, do_reload=True)
        USER_STATE.pop(chat_id, None)
        return show_user_detail(chat_id, uid, None, info_txt)

    if st and st.get("mode") == "wait_promo_video_size" and not text.startswith("/"):
        raw_sz = text.lower().replace("*", "x")
        if "x" in raw_sz:
            parts = raw_sz.split("x", 1)
            w_css = normalize_css_dim(parts[0], True)
            h_css = normalize_css_dim(parts[1], False)
            if w_css and h_css:
                conn = get_db()
                try:
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_mode', 'custom')")
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_w', ?)", (w_css,))
                    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_video_h', ?)", (h_css,))
                    db_clean_commit(conn)
                finally:
                    conn.close()
                set_user_state(chat_id, {"mode": "wait_promo_video"})
                return send_msg(chat_id, f"✅ <b>CUSTOM SIZE VIDEO DISIMPAN ({w_css} x {h_css})!</b>\nSilakan kirim video iklan (Max 20 MB) atau tekan Menu Utama.", {"inline_keyboard": [[{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}]]})
        return send_msg(chat_id, "❌ Format ukuran tidak valid. Contoh: <code>100% x 220px</code>.")

    if st and st.get("mode") == "wait_promo_text" and not text.startswith("/"):
        clean_txt = " ".join(text.splitlines()).strip()
        conn = get_db()
        try:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('promo_text', ?)", (clean_txt,))
            db_clean_commit(conn)
        finally:
            conn.close()
        USER_STATE.pop(chat_id, None)
        return send_msg(chat_id, f"✅ <b>RUNNING TEXT IKLAN BERHASIL DIPERBARUI!</b>\n<code>{clean_txt}</code>", main_menu_kb())

    if st and st.get("mode") in ("edit_pkg", "add_pkg") and "|" in text:
        parts = [x.strip() for x in text.split("|")]
        if len(parts) == 4:
            try:
                nm, pr, sp, hr = parts[0], int(parts[1]), int(parts[2]), int(parts[3])
                conn = get_db()
                try:
                    if st["mode"] == "edit_pkg":
                        conn.execute("UPDATE packages SET name=?, price=?, speed_mbps=?, duration_hours=? WHERE id=?", (nm, pr, sp, hr, st["pkg_id"]))
                        res_txt = f"✅ Paket <b>{nm}</b> berhasil diperbarui (Rp {pr:,} | {sp} Mbps | {hr} Jam)."
                    else:
                        conn.execute("INSERT INTO packages (name, price, speed_mbps, duration_hours) VALUES (?, ?, ?, ?)", (nm, pr, sp, hr))
                        res_txt = f"✅ Paket baru <b>{nm}</b> berhasil ditambahkan (Rp {pr:,} | {sp} Mbps | {hr} Jam)."
                    db_clean_commit(conn)
                finally:
                    conn.close()
                USER_STATE.pop(chat_id, None)
                return send_msg(chat_id, res_txt, main_menu_kb())
            except Exception:
                return send_msg(chat_id, "❌ Format angka salah. Pastikan Harga, SpeedMbps, dan DurasiJam berupa angka.")

    USER_STATE.pop(chat_id, None)
    send_msg(chat_id, "🎛️ <b>PANEL ADMIN WIFI CLOUD</b>\nSilakan pilih menu pengelolaan di bawah:", main_menu_kb())

def acquire_single_instance():
    global _LOCK_FD
    _LOCK_FD = open(LOCK_PATH, "w")
    try:
        fcntl.flock(_LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _LOCK_FD.write(str(os.getpid()))
        _LOCK_FD.flush()
        return True
    except BlockingIOError:
        return False

def main():
    if not acquire_single_instance():
        os._exit(0)
    socket.setdefaulttimeout(20)
    get_db().close()
    for _ in range(5):
        res = tg_api("deleteWebhook", {"drop_pending_updates": "false"}, timeout=10, allow_retry=True)
        if res.get("ok"):
            break
        time.sleep(1.5)
    offset = 0
    init_upd = tg_api("getUpdates", {"offset": "-1", "timeout": "0"}, timeout=6, allow_retry=False)
    if init_upd.get("ok") and init_upd.get("result"):
        offset = init_upd["result"][-1]["update_id"] + 1
    while True:
        try:
            res = tg_poll(offset)
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                try:
                    if "callback_query" in upd:
                        handle_callback(upd["callback_query"])
                    elif "message" in upd:
                        handle_message(upd["message"])
                except Exception:
                    pass
        except Exception:
            time.sleep(0.5)

if __name__ == "__main__":
    main()
