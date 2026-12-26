#!/bin/sh
# tunnel-watchdog.sh - pastikan quick tunnel Cloudflare ke LuCI (:80) selalu aktif untuk kontrol jarak jauh.
# - Jika tunnel manual (voucher :8088) sedang aktif, tidak mengganggu.
# - Rotasi tunnel LuCI pada umur >=1500s (sebelum TTL 1800s di bot.sh berakhir).
# - Hormati stop manual: file /tmp/telebot/tunnel.disabled menonaktifkan supervisor
#   (dibuat bot.sh saat STOP TUNNEL, dihapus saat tun_luci/tun_voucher dimulai).
#   Flag di /tmp (volatile): setelah reboot router, tunnel selalu hidup lagi otomatis.
# - Log persisten di /etc/telebot/tunnel-watchdog.log, notifikasi Telegram memakai config.env telebot.
CFG=/etc/telebot/config.env
[ -r "$CFG" ] || exit 0
. "$CFG"
LOGF=/etc/telebot/tunnel-watchdog.log
DISABLED=/tmp/telebot/tunnel.disabled
MAX_AGE=1500

[ -f "$DISABLED" ] && exit 0
[ -x "$BIN" ] || exit 0
mkdir -p "$(dirname "$TUNNEL_STATE")" 2>/dev/null

log_tw() {
	printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOGF" 2>/dev/null
	_t="$LOGF.tmp.$$"
	tail -n 300 "$LOGF" > "$_t" 2>/dev/null && mv -f "$_t" "$LOGF"
}

tg_send() {
	_msg="$1"
	_tok=$(printf '%s' "${TOKEN:-}" | tr -d '"' | tr -d "'")
	_chat=$(printf '%s' "${CHAT_ID:-}" | tr -d '"' | tr -d "'" | tr -d ' ')
	case "$_tok" in
		''|*[!A-Za-z0-9_:-]*) return 0 ;;
	esac
	case "$_chat" in
		''|*[!0-9-]*) return 0 ;;
	esac
	_cfg="/tmp/.tunnel-wd-tg.$$"
	(umask 077; printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$_tok" > "$_cfg") 2>/dev/null || return 0
	curl -4 -s --connect-timeout 4 --max-time 10 -K "$_cfg" --data-urlencode "chat_id=${_chat}" --data-urlencode "text=${_msg}" >/dev/null 2>&1 || true
	rm -f "$_cfg"
}

_now=$(date +%s)
_oldpid=""

if [ -f "$TUNNEL_STATE" ]; then
	if grep -q '^ACTIVE|' "$TUNNEL_STATE" 2>/dev/null; then
		_ts=$(cut -d'|' -f2 "$TUNNEL_STATE")
		_oldpid=$(cut -d'|' -f3 "$TUNNEL_STATE")
		_port=$(cut -d'|' -f4 "$TUNNEL_STATE")
		case "$_ts" in
			''|*[!0-9]*) _ts=0 ;;
		esac
		if [ -n "$_oldpid" ] && kill -0 "$_oldpid" 2>/dev/null; then
			if [ "$_port" != "80" ] && [ $((_now - _ts)) -lt 1800 ]; then
				exit 0
			fi
			if [ "$_port" = "80" ] && [ $((_now - _ts)) -lt $MAX_AGE ]; then
				exit 0
			fi
		fi
	elif grep -q '^STARTING|' "$TUNNEL_STATE" 2>/dev/null; then
		_oldpid=$(cut -d'|' -f2 "$TUNNEL_STATE")
		if [ -n "$_oldpid" ] && kill -0 "$_oldpid" 2>/dev/null; then
			exit 0
		fi
		_oldpid=""
	fi
fi

log_tw "starting tunnel to LuCI :80"
HOME=/root "$BIN" tunnel --protocol http2 --no-autoupdate --url "http://127.0.0.1:80" > "$LOG" 2>&1 &
_newpid=$!
echo "STARTING|$_newpid|80|LuCI Admin (:80)|" > "$TUNNEL_STATE"
if [ -n "$_oldpid" ] && [ "$_oldpid" != "$_newpid" ]; then
	kill "$_oldpid" 2>/dev/null
fi

sleep 2
if ! kill -0 "$_newpid" 2>/dev/null; then
	: > "$LOG"
	HOME=/root "$BIN" tunnel --url "http://127.0.0.1:80" > "$LOG" 2>&1 &
	_newpid=$!
	echo "STARTING|$_newpid|80|LuCI Admin (:80)|" > "$TUNNEL_STATE"
fi

_link=""
_i=0
while [ "$_i" -lt 45 ]; do
	sleep 1
	if ! grep -q "^STARTING|$_newpid|" "$TUNNEL_STATE" 2>/dev/null; then
		exit 0
	fi
	kill -0 "$_newpid" 2>/dev/null || break
	_link=$(grep -o 'https://[-a-zA-Z0-9]*\.trycloudflare\.com' "$LOG" 2>/dev/null | head -n 1)
	[ -n "$_link" ] && break
	_i=$((_i + 1))
done

if [ -n "$_link" ] && kill -0 "$_newpid" 2>/dev/null; then
	echo "ACTIVE|$(date +%s)|$_newpid|80|LuCI Admin (:80)|$_link" > "$TUNNEL_STATE"
	log_tw "tunnel active: $_link"
	tg_send "[tunnel] Tunnel LuCI aktif: $_link (diperbarui otomatis, balas STOP TUNNEL untuk mematikan permanen)"
else
	log_tw "tunnel GAGAL start (url tidak ditemukan)"
	tg_send "[tunnel] GAGAL memulai tunnel LuCI, cek /etc/telebot/tunnel-watchdog.log"
fi
exit 0
