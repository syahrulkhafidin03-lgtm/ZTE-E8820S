#!/usr/bin/env python3
import os, sys, re, ssl, json, time, shutil, socket, secrets, queue, sqlite3, threading, subprocess, http.client, urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

DB_PATH = "/etc/VOUCHER/data/voucher.db"
DB_BAK_PATH = "/etc/VOUCHER/data/voucher.db.bak"
CLOCK_FILE = "/etc/VOUCHER/data/last_clock.txt"
WEB_DIR = "/etc/VOUCHER/web"
BOT_TOKEN = ""
ADMIN_CHAT_ID = "0"
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"

_NDS_LOCK = threading.Lock()
_NDS_CACHE = {"ts": 0.0, "clients": {}}
_IMG_LOCK = threading.Lock()
_IMG_CACHE = {}

def get_cached_file(fpath):
    try:
        st = os.stat(fpath)
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    with _IMG_LOCK:
        ent = _IMG_CACHE.get(fpath)
        if ent and ent[0] == sig:
            return ent[1]
    with open(fpath, "rb") as fp:
        data = fp.read()
    with _IMG_LOCK:
        _IMG_CACHE[fpath] = (sig, data)
    return data
_NET_LOCK = threading.Lock()
_NET_CACHE = {"ts": 0.0, "mac_to_ip": {}, "ip_to_mac": {}}
_RATE_LOCK = threading.Lock()
_RATE_LOG = {}
_TG_QUEUE = queue.Queue(maxsize=64)
_MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")

def norm_mac(mac):
    m = (mac or "").strip().lower()
    if _MAC_RE.match(m) and m != "00:00:00:00:00:00":
        return m
    return ""

def check_rate_limit(bucket, key, max_hits, window_sec):
    if not key:
        return True
    now = time.monotonic()
    full_key = f"{bucket}:{key}"
    with _RATE_LOCK:
        if len(_RATE_LOG) > 512:
            for k in list(_RATE_LOG.keys()):
                _RATE_LOG[k] = [t for t in _RATE_LOG[k] if (now - t) < 600]
                if not _RATE_LOG[k]:
                    _RATE_LOG.pop(k, None)
        arr = [t for t in _RATE_LOG.get(full_key, []) if (now - t) < window_sec]
        if len(arr) >= max_hits:
            _RATE_LOG[full_key] = arr
            return False
        arr.append(now)
        _RATE_LOG[full_key] = arr
        return True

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

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=20.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=FULL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn

def db_commit_safe(conn):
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

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(WEB_DIR, exist_ok=True)
    conn = get_db()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fullname TEXT NOT NULL,
        phone TEXT NOT NULL,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        balance INTEGER DEFAULT 0,
        active_until INTEGER DEFAULT 0,
        speed_mbps INTEGER DEFAULT 0,
        last_mac TEXT DEFAULT '',
        session_token TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    cols = [r[1] for r in c.execute("PRAGMA table_info(users)").fetchall()]
    if "session_token" not in cols:
        c.execute("ALTER TABLE users ADD COLUMN session_token TEXT DEFAULT ''")
    c.execute("""CREATE TABLE IF NOT EXISTS trials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mac TEXT UNIQUE NOT NULL,
        ip TEXT DEFAULT '',
        started_at INTEGER NOT NULL,
        expires_at INTEGER NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS packages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        price INTEGER NOT NULL,
        speed_mbps INTEGER NOT NULL,
        duration_hours INTEGER NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS topups (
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
    c.execute("""CREATE TABLE IF NOT EXISTS transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        title TEXT NOT NULL,
        amount INTEGER NOT NULL,
        status TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('theme', 'classic')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_text', 'Selamat datang di WIFI CLOUD High-Speed Internet 1:1 Simetris! Nikmati koneksi cepat & stabil tanpa batas.')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_img_ver', '0')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_ver', '0')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_mode', 'horizontal')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_w', '100%')")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('promo_video_h', '210px')")
    if c.execute("SELECT COUNT(*) FROM packages").fetchone()[0] == 0:
        c.executemany(
            "INSERT INTO packages (name, price, speed_mbps, duration_hours) VALUES (?, ?, ?, ?)",
            [("Paket Hemat 3K", 3000, 5, 6), ("Paket Reguler 10K", 10000, 10, 24), ("Paket Sultan 20K", 20000, 40, 72)]
        )
    db_commit_safe(conn)
    conn.close()

def get_setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default

def is_clock_synced():
    now = int(time.time())
    last_known = 0
    if os.path.exists(CLOCK_FILE):
        try:
            with open(CLOCK_FILE, "r") as f:
                last_known = int(f.read().strip() or "0")
        except Exception:
            last_known = 0
    if now < 1735689600 or (last_known > 0 and now < (last_known - 60)):
        return False
    return True

def save_clock_heartbeat():
    now = int(time.time())
    if now >= 1735689600:
        try:
            tmp = CLOCK_FILE + ".tmp"
            with open(tmp, "w") as f:
                f.write(str(now))
            os.replace(tmp, CLOCK_FILE)
        except Exception:
            pass

def tg_sender_worker():
    conn = None
    ssl_ctx = make_ssl_ctx()
    while True:
        text, reply_markup = _TG_QUEUE.get()
        payload = {"chat_id": ADMIN_CHAT_ID, "text": text, "parse_mode": "HTML"}
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        body = urllib.parse.urlencode(payload).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded", "Connection": "keep-alive"}
        for _ in range(2):
            try:
                if conn is None:
                    conn = IPv4HTTPSConnection("api.telegram.org", timeout=10, context=ssl_ctx)
                conn.request("POST", f"/bot{BOT_TOKEN}/sendMessage", body=body, headers=headers)
                resp = conn.getresponse()
                resp.read()
                break
            except Exception:
                try:
                    if conn: conn.close()
                except Exception:
                    pass
                conn = None
                time.sleep(0.3)

def send_telegram(text, reply_markup=None):
    try:
        _TG_QUEUE.put_nowait((text, reply_markup))
    except Exception:
        pass

def get_mac_ip_maps(force=False):
    now = time.monotonic()
    with _NET_LOCK:
        if not force and (now - _NET_CACHE["ts"]) < 1.2 and _NET_CACHE["mac_to_ip"]:
            return _NET_CACHE["mac_to_ip"], _NET_CACHE["ip_to_mac"]

    mac_to_ip, ip_to_mac = {}, {}
    if os.path.exists("/tmp/dhcp.leases"):
        try:
            with open("/tmp/dhcp.leases", "r") as f:
                for line in f:
                    p = line.split()
                    if len(p) >= 3:
                        m, ip = norm_mac(p[1]), p[2]
                        if m:
                            mac_to_ip[m] = ip
                            ip_to_mac[ip] = m
        except Exception:
            pass
    if os.path.exists("/proc/net/arp"):
        try:
            with open("/proc/net/arp", "r") as f:
                for line in f.readlines()[1:]:
                    p = line.split()
                    if len(p) >= 4 and p[2] != "0x0":
                        ip, m = p[0], norm_mac(p[3])
                        if m:
                            mac_to_ip[m] = ip
                            ip_to_mac[ip] = m
        except Exception:
            pass
    with _NDS_LOCK:
        nds_snap = dict(_NDS_CACHE["clients"])
    for _, info in nds_snap.items():
        m = norm_mac(info.get("mac"))
        ip = info.get("ip") or ""
        if m and ip:
            mac_to_ip[m] = ip
            ip_to_mac[ip] = m

    with _NET_LOCK:
        _NET_CACHE["ts"] = time.monotonic()
        _NET_CACHE["mac_to_ip"] = mac_to_ip
        _NET_CACHE["ip_to_mac"] = ip_to_mac
    return mac_to_ip, ip_to_mac

def get_nds_all(force=False):
    now = time.monotonic()
    with _NDS_LOCK:
        if not force and (now - _NDS_CACHE["ts"]) < 1.2:
            return _NDS_CACHE["clients"]
    try:
        raw = subprocess.check_output(["ndsctl", "json"], stderr=subprocess.DEVNULL, timeout=2.5).decode("utf-8")
        clients = json.loads(raw).get("clients", {})
    except Exception:
        clients = {}
    with _NDS_LOCK:
        _NDS_CACHE["ts"] = time.monotonic()
        _NDS_CACHE["clients"] = clients
    return clients

def get_nds_client(ip):
    clients = get_nds_all()
    for _, info in clients.items():
        if info.get("ip") == ip:
            return info
    return {}

def flush_conntrack_ip(ip):
    if ip and ip.startswith("10.50.0."):
        for flag in ("-s", "-d"):
            try:
                subprocess.run(["conntrack", "-D", flag, ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.5)
            except Exception:
                pass

def deauth_mac(mac, ip_hint=""):
    m = norm_mac(mac)
    target_ip = ip_hint
    if m and not target_ip:
        mac_to_ip, _ = get_mac_ip_maps()
        target_ip = mac_to_ip.get(m, "")
    if m:
        try:
            subprocess.run(["ndsctl", "deauth", m], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.5)
        except Exception:
            pass
        with _NDS_LOCK:
            _NDS_CACHE["ts"] = 0.0
    if target_ip:
        flush_conntrack_ip(target_ip)

def deauth_mac_async(mac, ip_hint=""):
    threading.Thread(target=deauth_mac, args=(mac, ip_hint), daemon=True).start()

def reload_limiter():
    try:
        subprocess.Popen(["/bin/sh", "/etc/VOUCHER/limiter.sh"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

def expiry_watcher_loop():
    last_maintenance = 0
    ntp_retry = 0
    while True:
        try:
            time.sleep(3)
            if not is_clock_synced():
                ntp_retry += 1
                if ntp_retry % 10 == 1:
                    subprocess.Popen(["ntpd", "-n", "-q", "-p", "pool.ntp.org"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                continue

            now = int(time.time())
            conn = get_db()
            need_reload = False

            exp_users = conn.execute("SELECT id, last_mac FROM users WHERE active_until > 0 AND active_until <= ?", (now,)).fetchall()
            for u in exp_users:
                mac = norm_mac(u["last_mac"])
                if mac:
                    deauth_mac(mac)
                conn.execute("UPDATE users SET active_until = 0, speed_mbps = 0 WHERE id = ?", (u["id"],))
                need_reload = True

            exp_trials = conn.execute("SELECT id, mac, ip FROM trials WHERE expires_at > 0 AND expires_at <= ?", (now,)).fetchall()
            for t in exp_trials:
                mac = norm_mac(t["mac"])
                if mac:
                    deauth_mac(mac, t["ip"] or "")
                conn.execute("UPDATE trials SET expires_at = 0 WHERE id = ?", (t["id"],))
                need_reload = True

            nds_clients = get_nds_all(force=False)
            for _, info in nds_clients.items():
                if info.get("state") == "Authenticated":
                    cmac = norm_mac(info.get("mac"))
                    cip = info.get("ip") or ""
                    if not cmac:
                        continue
                    u_ok = conn.execute("SELECT id FROM users WHERE last_mac = ? AND active_until > ?", (cmac, now)).fetchone()
                    t_ok = conn.execute("SELECT id FROM trials WHERE mac = ? AND expires_at > ?", (cmac, now)).fetchone()
                    if not u_ok and not t_ok:
                        deauth_mac(cmac, cip)
                        need_reload = True

            if need_reload:
                db_commit_safe(conn)
                reload_limiter()

            if (now - last_maintenance) >= 3600:
                last_maintenance = now
                save_clock_heartbeat()
                try:
                    conn.execute("DELETE FROM transactions WHERE id NOT IN (SELECT id FROM transactions ORDER BY id DESC LIMIT 500)")
                    db_commit_safe(conn)
                except Exception:
                    pass
                try:
                    if os.path.exists(DB_PATH):
                        shutil.copy2(DB_PATH, DB_BAK_PATH + ".tmp")
                        os.replace(DB_BAK_PATH + ".tmp", DB_BAK_PATH)
                except Exception:
                    pass

            conn.close()
        except Exception:
            pass

def get_active_limits_cli():
    init_db()
    conn = get_db()
    now = int(time.time())
    u_rows = conn.execute("SELECT last_mac, speed_mbps FROM users WHERE active_until > ? AND speed_mbps > 0 AND last_mac != ''", (now,)).fetchall()
    t_rows = conn.execute("SELECT mac FROM trials WHERE expires_at > ? AND mac != ''", (now,)).fetchall()
    conn.close()

    mac_ip, _ = get_mac_ip_maps(force=True)
    out = []
    seen_ip = set()
    for r in u_rows:
        ip = mac_ip.get(norm_mac(r["last_mac"]), "")
        if ip.startswith("10.50.0.") and ip not in seen_ip:
            seen_ip.add(ip)
            out.append(f"{ip}|{int(r['speed_mbps'])}")
    for t in t_rows:
        ip = mac_ip.get(norm_mac(t["mac"]), "")
        if ip.startswith("10.50.0.") and ip not in seen_ip:
            seen_ip.add(ip)
            out.append(f"{ip}|100")
    print(" ".join(out))

def run_binauth(mac, username):
    init_db()
    conn = get_db()
    now = int(time.time())
    u_clean = urllib.parse.unquote(username or "").strip().lower()
    m_clean = norm_mac(mac)

    if u_clean.startswith("trial_") and m_clean:
        tr = conn.execute("SELECT * FROM trials WHERE mac = ? AND expires_at > ?", (m_clean, now)).fetchone()
        conn.close()
        if tr:
            rem = int(tr["expires_at"]) - now
            if rem > 2:
                reload_limiter()
                return f"{rem} 102400 102400"
        return ""

    if not u_clean or not m_clean:
        conn.close()
        return ""

    row = conn.execute("SELECT * FROM users WHERE username = ?", (u_clean,)).fetchone()
    if not row:
        conn.close()
        return ""
    rem = int(row["active_until"]) - now
    if rem <= 2:
        conn.close()
        return ""
    locked_mac = norm_mac(row["last_mac"])
    if locked_mac and locked_mac != m_clean:
        conn.close()
        return ""
    if not locked_mac:
        conn.execute("UPDATE users SET last_mac = ? WHERE id = ?", (m_clean, row["id"]))
        db_commit_safe(conn)
    kbps = max(512, int(row["speed_mbps"]) * 1024)
    conn.close()
    reload_limiter()
    return f"{rem} {kbps} {kbps}"

class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

class PortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *args): pass

    def setup(self):
        super().setup()
        self.request.settimeout(15.0)
        try:
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass

    def _get_session_cookie(self):
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            kv = part.strip().split("=", 1)
            if len(kv) == 2 and kv[0].strip() == "wc_sid":
                return kv[1].strip()
        return ""

    def _verify_user_access(self, user_row, detected_mac):
        if not user_row:
            return False, False
        locked = norm_mac(user_row["last_mac"])
        db_tok = (user_row["session_token"] or "").strip()
        req_tok = self._get_session_cookie()
        if locked:
            if not detected_mac or locked != detected_mac:
                return False, False
            # Jika MAC cocok namun browser lama belum punya cookie sesi, terbitkan cookie secara mulus
            need_cookie = (not db_tok) or (req_tok != db_tok)
            return True, need_cookie
        # Jika kunci MAC kosong (misal habis Pindah HP), wajib punya cookie sesi yang sah
        if db_tok and req_tok and secrets.compare_digest(db_tok, req_tok):
            return True, False
        return False, False

    def _want_keepalive(self):
        conn_hdr = (self.headers.get("Connection") or "").lower()
        if "close" in conn_hdr:
            return False
        return True

    def _send_bytes(self, status, ctype, body, extra_headers=None, cache_ctrl="no-store"):
        ka = self._want_keepalive()
        self.close_connection = not ka
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache_ctrl)
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for hk, hv in extra_headers:
                    self.send_header(hk, hv)
            if ka:
                self.send_header("Connection", "keep-alive")
                self.send_header("Keep-Alive", "timeout=20, max=100")
            else:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True

    def _json(self, obj, extra_headers=None):
        self._send_bytes(200, "application/json; charset=utf-8", json.dumps(obj).encode("utf-8"), extra_headers=extra_headers)

    def _resolve_client_mac(self, ip, nds, fallback_mac=""):
        nds_m = norm_mac(nds.get("mac"))
        if nds_m:
            return nds_m
        _, ip_to_mac = get_mac_ip_maps()
        sys_m = norm_mac(ip_to_mac.get(ip))
        if sys_m:
            return sys_m
        if not ip.startswith("10.50.0."):
            return norm_mac(fallback_mac)
        return ""

    def _stream_video(self):
        vpath = os.path.join(WEB_DIR, "promo.mp4")
        if not os.path.exists(vpath):
            return self._send_bytes(404, "text/plain", b"Not Found")
        file_size = os.path.getsize(vpath)
        if file_size <= 0:
            return self._send_bytes(404, "text/plain", b"Empty")
        try:
            self.request.settimeout(60.0)
        except Exception:
            pass
        range_hdr = self.headers.get("Range", "")
        start, end = 0, file_size - 1
        status = 200
        if range_hdr.startswith("bytes="):
            parts = range_hdr.replace("bytes=", "", 1).split("-", 1)
            try:
                if parts[0]:
                    start = int(parts[0])
                if len(parts) > 1 and parts[1]:
                    end = int(parts[1])
                start = max(0, min(start, file_size - 1))
                end = max(start, min(end, file_size - 1))
                status = 206
            except ValueError:
                start, end, status = 0, file_size - 1, 200
        length = (end - start) + 1
        ka = self._want_keepalive()
        self.close_connection = not ka
        try:
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", "public, max-age=3600")
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            if ka:
                self.send_header("Connection", "keep-alive")
                self.send_header("Keep-Alive", "timeout=20, max=100")
            else:
                self.send_header("Connection", "close")
            self.end_headers()
            with open(vpath, "rb") as f:
                f.seek(start)
                rem = length
                while rem > 0:
                    chunk = f.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path in ("/", "/index.html"):
            idx_path = os.path.join(WEB_DIR, "index.html")
            if not os.path.exists(idx_path):
                return self._send_bytes(404, "text/plain", b"index.html not found")
            with open(idx_path, "rb") as f:
                self._send_bytes(200, "text/html; charset=utf-8", f.read())
        elif parsed.path == "/api/qris":
            jpg, svg = os.path.join(WEB_DIR, "qris.jpg"), os.path.join(WEB_DIR, "qris.svg")
            p, ctype = (jpg, "image/jpeg") if os.path.exists(jpg) else (svg, "image/svg+xml")
            raw = get_cached_file(p)
            if raw is None:
                return self._send_bytes(404, "text/plain", b"Not Found")
            cc = "public, max-age=3600" if ("v" in qs) else "no-cache"
            self._send_bytes(200, ctype, raw, cache_ctrl=cc)
        elif parsed.path == "/api/promo_img":
            p_jpg = os.path.join(WEB_DIR, "promo.jpg")
            p_png = os.path.join(WEB_DIR, "promo.png")
            target, ctype = (p_jpg, "image/jpeg") if os.path.exists(p_jpg) else ((p_png, "image/png") if os.path.exists(p_png) else ("", ""))
            raw = get_cached_file(target) if target else None
            if raw is None:
                return self._send_bytes(404, "text/plain", b"Not Found")
            cc = "public, max-age=3600" if ("v" in qs) else "no-cache"
            self._send_bytes(200, ctype, raw, cache_ctrl=cc)
        elif parsed.path == "/api/promo_video":
            self._stream_video()
        elif parsed.path == "/api/state":
            ip = self.client_address[0].replace("::ffff:", "")
            nds = get_nds_client(ip)
            mac = self._resolve_client_mac(ip, nds, qs.get("mac", [""])[0])
            tok = nds.get("token") or qs.get("tok", [""])[0]
            state = nds.get("state") or "Preauthenticated"
            uname = qs.get("username", [""])[0].strip().lower()
            conn = get_db()
            now = int(time.time())
            theme = get_setting(conn, "theme", "classic")
            promo_text = get_setting(conn, "promo_text", "")
            promo_img_ver = get_setting(conn, "promo_img_ver", "0")
            if promo_img_ver != "0" and not (os.path.exists(os.path.join(WEB_DIR, "promo.jpg")) or os.path.exists(os.path.join(WEB_DIR, "promo.png"))):
                promo_img_ver = "0"

            promo_video_ver = get_setting(conn, "promo_video_ver", "0")
            if promo_video_ver != "0" and not os.path.exists(os.path.join(WEB_DIR, "promo.mp4")):
                promo_video_ver = "0"
            promo_video_mode = get_setting(conn, "promo_video_mode", "horizontal")
            promo_video_w = get_setting(conn, "promo_video_w", "100%")
            promo_video_h = get_setting(conn, "promo_video_h", "210px")

            u_obj = None
            extra_hdrs = []
            if uname:
                cand = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
                ok_access, issue_cookie = self._verify_user_access(cand, mac)
                if cand and ok_access:
                    rem_c = max(0, int(cand["active_until"]) - now)
                    if issue_cookie and mac:
                        new_sid = secrets.token_hex(24)
                        conn.execute("UPDATE users SET session_token = ? WHERE id = ?", (new_sid, cand["id"]))
                        db_commit_safe(conn)
                        extra_hdrs.append(("Set-Cookie", f"wc_sid={new_sid}; Path=/; HttpOnly; SameSite=Lax"))
                    u_obj = {
                        "id": cand["id"], "fullname": cand["fullname"], "phone": cand["phone"], "username": cand["username"],
                        "balance": cand["balance"], "speed_mbps": cand["speed_mbps"] if rem_c > 0 else 0, "remaining_seconds": rem_c
                    }
            trial_obj = None
            if mac:
                tr = conn.execute("SELECT * FROM trials WHERE mac = ?", (mac,)).fetchone()
                if tr:
                    t_rem = max(0, int(tr["expires_at"]) - now)
                    trial_obj = {"used": True, "active": t_rem > 0, "remaining_seconds": t_rem}
            pkgs = [dict(r) for r in conn.execute("SELECT * FROM packages ORDER BY price ASC").fetchall()]
            conn.close()
            qris_ver = "0"
            for qfn in ("qris.jpg", "qris.svg"):
                qfp = os.path.join(WEB_DIR, qfn)
                if os.path.exists(qfp):
                    try:
                        qris_ver = str(int(os.path.getmtime(qfp)))
                        break
                    except OSError:
                        pass
            self._json({
                "ctx": {"ip": ip, "mac": mac, "tok": tok, "nds_state": state},
                "theme": theme,
                "qris_ver": qris_ver,
                "promo_text": promo_text,
                "promo_img_ver": promo_img_ver,
                "promo_video_ver": promo_video_ver,
                "promo_video_mode": promo_video_mode,
                "promo_video_w": promo_video_w,
                "promo_video_h": promo_video_h,
                "user": u_obj,
                "trial": trial_obj,
                "packages": pkgs
            }, extra_headers=extra_hdrs)
        elif parsed.path == "/api/history":
            ip = self.client_address[0].replace("::ffff:", "")
            nds = get_nds_client(ip)
            mac = self._resolve_client_mac(ip, nds, qs.get("mac", [""])[0])
            uname = qs.get("username", [""])[0].strip().lower()
            conn = get_db()
            cand = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone() if uname else None
            ok_access, _ = self._verify_user_access(cand, mac)
            if not ok_access:
                conn.close()
                return self._json({"items": []})
            rows = [dict(r) for r in conn.execute("SELECT title, amount, status, created_at FROM transactions WHERE username = ? ORDER BY id DESC LIMIT 25", (uname,)).fetchall()]
            conn.close()
            self._json({"items": rows})
        else:
            self._send_bytes(404, "text/plain", b"Not Found")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0))
        if length > 32768:
            return self._json({"ok": False, "error": "Payload terlalu besar."})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
        except Exception:
            data = {}
        ip = self.client_address[0].replace("::ffff:", "")
        nds = get_nds_client(ip)
        detected_mac = self._resolve_client_mac(ip, nds, str(data.get("mac", "")))
        rl_key = detected_mac or ip

        if path == "/api/trial":
            if not detected_mac:
                return self._json({"ok": False, "error": "MAC perangkat tidak terdeteksi. Muat ulang halaman portal."})
            if not check_rate_limit("trial", rl_key, 4, 300):
                return self._json({"ok": False, "error": "Terlalu banyak percobaan. Silakan tunggu beberapa menit."})
            conn = get_db()
            now = int(time.time())
            tr = conn.execute("SELECT * FROM trials WHERE mac = ?", (detected_mac,)).fetchone()
            if tr:
                rem = max(0, int(tr["expires_at"]) - now)
                conn.close()
                if rem > 0:
                    reload_limiter()
                    return self._json({"ok": True, "remaining_seconds": rem, "mac": detected_mac})
                return self._json({"ok": False, "error": "Kuota Uji Coba Gratis 10 Menit untuk perangkat ini sudah digunakan. Silakan Daftar Akun & Beli Paket mulai Rp 3.000."})
            exp = now + 600
            conn.execute("INSERT INTO trials (mac, ip, started_at, expires_at) VALUES (?, ?, ?, ?)", (detected_mac, ip, now, exp))
            db_commit_safe(conn)
            conn.close()
            reload_limiter()
            send_telegram(f"⚡ <b>UJI COBA GRATIS 10 MENIT AKTIF</b>\nMAC HP: <code>{detected_mac}</code>\nIP: <code>{ip}</code>\nSpeed: <b>Full Speed (10 Menit)</b>")
            return self._json({"ok": True, "remaining_seconds": 600, "mac": detected_mac})

        elif path == "/api/logout":
            un = str(data.get("username", "")).strip().lower()
            conn = get_db()
            locked_to_kick = ""
            if un:
                u = conn.execute("SELECT * FROM users WHERE username = ?", (un,)).fetchone()
                ok_access, _ = self._verify_user_access(u, detected_mac)
                if u:
                    if not ok_access:
                        conn.close()
                        return self._json({"ok": False, "error": "Tidak diizinkan melepas kunci HP lain."})
                    locked_to_kick = norm_mac(u["last_mac"])
                    conn.execute("UPDATE users SET last_mac = '', session_token = '' WHERE id = ?", (u["id"],))
                    db_commit_safe(conn)
            conn.close()
            if locked_to_kick:
                deauth_mac_async(locked_to_kick, ip)
            elif detected_mac:
                deauth_mac_async(detected_mac, ip)
            reload_limiter()
            return self._json({"ok": True}, extra_headers=[("Set-Cookie", "wc_sid=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")])

        elif path == "/api/register":
            if not check_rate_limit("reg", rl_key, 3, 600):
                return self._json({"ok": False, "error": "Batas pendaftaran tercapai. Coba lagi 10 menit lagi."})
            fn, ph = str(data.get("fullname", "")).strip(), str(data.get("phone", "")).strip()
            un = str(data.get("username", "")).strip().lower().replace(" ", "")
            pw = str(data.get("password", "")).strip()
            if not (fn and ph and un and pw):
                return self._json({"ok": False, "error": "Semua data wajib diisi."})
            if len(un) < 3 or len(pw) < 3:
                return self._json({"ok": False, "error": "Username dan Password minimal 3 karakter."})
            if not detected_mac:
                return self._json({"ok": False, "error": "Perangkat belum terdeteksi di jaringan Wi-Fi. Pastikan terhubung ke WIFI CLOUD lalu coba lagi."})
            new_sid = secrets.token_hex(24)
            conn = get_db()
            try:
                conn.execute("INSERT INTO users (fullname, phone, username, password, last_mac, session_token) VALUES (?, ?, ?, ?, ?, ?)", (fn, ph, un, pw, detected_mac, new_sid))
                db_commit_safe(conn)
                u = conn.execute("SELECT * FROM users WHERE username = ?", (un,)).fetchone()
                send_telegram(f"🆕 <b>PENDAFTARAN AKUN BARU (1 HP TERKUNCI)</b>\nNama: {fn}\nUser: <code>{un}</code>\nWA: {ph}\nMAC HP: <code>{detected_mac}</code>")
                self._json(
                    {"ok": True, "user": {"id": u["id"], "fullname": fn, "phone": ph, "username": un, "balance": 0, "speed_mbps": 0, "remaining_seconds": 0}},
                    extra_headers=[("Set-Cookie", f"wc_sid={new_sid}; Path=/; HttpOnly; SameSite=Lax")]
                )
            except sqlite3.IntegrityError:
                self._json({"ok": False, "error": "Username sudah terpakai, gunakan username lain."})
            finally:
                conn.close()

        elif path == "/api/login":
            if not check_rate_limit("login", rl_key, 8, 60):
                return self._json({"ok": False, "error": "Terlalu banyak percobaan login. Tunggu 1 menit lalu coba lagi."})
            un, pw = str(data.get("username", "")).strip().lower(), str(data.get("password", "")).strip()
            if not detected_mac:
                return self._json({"ok": False, "error": "MAC perangkat tidak terdeteksi. Pastikan HP terhubung ke Wi-Fi WIFI CLOUD lalu muat ulang halaman."})
            conn = get_db()
            u = conn.execute("SELECT * FROM users WHERE username = ? AND password = ?", (un, pw)).fetchone()
            now = int(time.time())
            if not u:
                conn.close()
                return self._json({"ok": False, "error": "Username atau Password salah."})
            rem = max(0, int(u["active_until"]) - now)
            locked_mac = norm_mac(u["last_mac"])
            if locked_mac and locked_mac != detected_mac:
                conn.close()
                return self._json({"ok": False, "error": "AKUN TERKUNCI (1 Akun = 1 HP): Akun ini sudah terikat di HP lain (" + locked_mac + "). Tekan 'Keluar Akun (Pindah HP)' di HP lama atau minta Admin Reset Kunci HP."})
            new_sid = secrets.token_hex(24)
            conn.execute("UPDATE users SET last_mac = ?, session_token = ? WHERE id = ?", (detected_mac, new_sid, u["id"]))
            db_commit_safe(conn)
            conn.close()
            if rem > 0:
                reload_limiter()
            self._json(
                {"ok": True, "user": {"id": u["id"], "fullname": u["fullname"], "phone": u["phone"], "username": u["username"],
                 "balance": u["balance"], "speed_mbps": u["speed_mbps"] if rem > 0 else 0, "remaining_seconds": rem}},
                extra_headers=[("Set-Cookie", f"wc_sid={new_sid}; Path=/; HttpOnly; SameSite=Lax")]
            )

        elif path == "/api/topup":
            un = str(data.get("username", "")).strip().lower()
            note = str(data.get("note", "")).strip()[:80]
            try:
                amt = int(data.get("amount", 0))
            except (ValueError, TypeError):
                amt = 0
            if amt < 1000 or amt > 1000000:
                return self._json({"ok": False, "error": "Nominal top up minimal Rp 1.000 dan maksimal Rp 1.000.000"})
            conn = get_db()
            u = conn.execute("SELECT * FROM users WHERE username = ?", (un,)).fetchone()
            ok_access, _ = self._verify_user_access(u, detected_mac)
            if not u or not ok_access:
                conn.close(); return self._json({"ok": False, "error": "Sesi akun tidak valid. Silakan login ulang."})
            pend_cnt = conn.execute("SELECT COUNT(*) FROM topups WHERE user_id = ? AND status = 'PENDING'", (u["id"],)).fetchone()[0]
            if pend_cnt >= 2:
                conn.close(); return self._json({"ok": False, "error": "Masih ada permintaan Top Up yang menunggu ACC Admin."})
            cur = conn.cursor()
            cur.execute("INSERT INTO topups (user_id, username, fullname, phone, amount, note, status) VALUES (?, ?, ?, ?, ?, ?, 'PENDING')",
                        (u["id"], u["username"], u["fullname"], u["phone"], amt, note))
            tid = cur.lastrowid
            cur.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, ?, 'PENDING')", (u["username"], f"Top Up QRIS (#{tid})", amt))
            db_commit_safe(conn); conn.close()
            kb = {"inline_keyboard": [[{"text": f"✅ ACC (+Rp {amt:,})", "callback_data": f"acc_topup:{tid}"}, {"text": "❌ Tolak", "callback_data": f"rej_topup:{tid}"}], [{"text": "⬅️ Menu Utama", "callback_data": "m:menu"}]]}
            send_telegram(f"💰 <b>PERMINTAAN TOP UP #{tid}</b>\nNama: {u['fullname']} (<code>{u['username']}</code>)\nWA: {u['phone']}\nNominal: <b>Rp {amt:,}</b>\nCatatan: {note or '-'}", kb)
            self._json({"ok": True, "topup_id": tid})

        elif path == "/api/buy":
            un = str(data.get("username", "")).strip().lower()
            try:
                pid = int(data.get("package_id", 0))
            except (ValueError, TypeError):
                pid = 0
            conn = get_db()
            u = conn.execute("SELECT * FROM users WHERE username = ?", (un,)).fetchone()
            p = conn.execute("SELECT * FROM packages WHERE id = ?", (pid,)).fetchone()
            if not u or not p:
                conn.close(); return self._json({"ok": False, "error": "Paket tidak valid."})
            ok_access, _ = self._verify_user_access(u, detected_mac)
            if not ok_access:
                conn.close()
                return self._json({"ok": False, "error": "AKUN TERKUNCI (1 Akun = 1 HP): Silakan login ulang di perangkat ini."})
            now = int(time.time())
            locked_mac = norm_mac(u["last_mac"])
            if not locked_mac and not detected_mac:
                conn.close()
                return self._json({"ok": False, "error": "MAC perangkat tidak terdeteksi. Muat ulang halaman portal."})
            price = int(p["price"])
            dur_h = int(p["duration_hours"])
            if price < 0 or dur_h <= 0:
                conn.close(); return self._json({"ok": False, "error": "Konfigurasi paket tidak valid."})
            if int(u["balance"]) < price:
                conn.close(); return self._json({"ok": False, "error": "Saldo kurang. Silakan Top Up QRIS dahulu."})
            new_until = max(now, int(u["active_until"])) + (dur_h * 3600)
            bind_mac = locked_mac if locked_mac else detected_mac
            cur = conn.execute(
                "UPDATE users SET balance = balance - ?, active_until = ?, speed_mbps = ?, last_mac = ? WHERE id = ? AND balance >= ?",
                (price, new_until, p["speed_mbps"], bind_mac, u["id"], price)
            )
            if cur.rowcount == 0:
                conn.close(); return self._json({"ok": False, "error": "Saldo tidak mencukupi atau transaksi sedang diproses."})
            u_after = conn.execute("SELECT balance FROM users WHERE id = ?", (u["id"],)).fetchone()
            new_bal = int(u_after["balance"]) if u_after else 0
            conn.execute("INSERT INTO transactions (username, title, amount, status) VALUES (?, ?, ?, 'SUCCESS')",
                         (u["username"], f"Beli {p['name']} ({p['speed_mbps']} Mbps)", price))
            db_commit_safe(conn); conn.close()
            reload_limiter()
            send_telegram(f"🎟️ <b>VOUCHER AKTIF (1 HP TERKUNCI)</b>\nClient: {u['fullname']} (<code>{u['username']}</code>)\nPaket: <b>{p['name']}</b> ({p['speed_mbps']} Mbps / {dur_h} Jam)\nMAC HP: <code>{bind_mac}</code>\nSisa Saldo: Rp {new_bal:,}")
            self._json({"ok": True, "user": {"id": u["id"], "fullname": u["fullname"], "phone": u["phone"], "username": u["username"],
                        "balance": new_bal, "speed_mbps": p["speed_mbps"], "remaining_seconds": new_until - now}})

        elif path == "/api/forgot":
            if not check_rate_limit("forgot", rl_key, 2, 300):
                return self._json({"ok": True})
            q = str(data.get("query", "")).strip()[:64]
            if not q:
                return self._json({"ok": False, "error": "Masukkan data pencarian."})
            conn = get_db()
            rows = conn.execute("SELECT fullname, phone, username, password, balance FROM users WHERE phone LIKE ? OR fullname LIKE ? OR username LIKE ? LIMIT 5",
                                (f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()
            conn.close()
            detail = "\n".join([f"• <b>{m['fullname']}</b> | User: <code>{m['username']}</code> | Pass: <code>{m['password']}</code> | WA: {m['phone']}" for m in rows]) or "<i>Tidak ditemukan.</i>"
            send_telegram(f"🆘 <b>LUPA AKUN</b>\nPencarian: <code>{q}</code>\n{detail}")
            self._json({"ok": True})

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--binauth":
        out = run_binauth(sys.argv[2] if len(sys.argv) > 2 else "", sys.argv[3] if len(sys.argv) > 3 else "")
        if out: print(out); sys.exit(0)
        sys.exit(1)
    if len(sys.argv) >= 2 and sys.argv[1] == "--get-limits":
        get_active_limits_cli()
        sys.exit(0)
    init_db()
    save_clock_heartbeat()
    reload_limiter()
    threading.Thread(target=tg_sender_worker, daemon=True).start()
    threading.Thread(target=expiry_watcher_loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8088), PortalHandler).serve_forever()
