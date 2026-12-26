#!/bin/sh
# wifi-watchdog.sh v2 - self-heal radio bila down/phy hilang/driver wedged.
# Deteksi: ubus up + keberadaan phy + probe survey dump (masuk ke firmware, timeout = wedged).
# Recovery berjenjang: ubus up -> radio bounce -> restart wpad -> reload modul -> reboot otomatis (cooldown 6 jam).
# Log persisten di overlay /etc/wifi-watchdog.log agar bukti insiden selamat dari reboot.
LOG=/etc/wifi-watchdog.log
STATE=/tmp/.wifi-watchdog.state
FULLSTATE=/tmp/.wifi-watchdog.lastfull
REBOOTLOG=/etc/nettraffic/wifi-autoreboot.log

log_wd() {
	printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG" 2>/dev/null
	_t="$LOG.tmp.$$"
	tail -n 500 "$LOG" > "$_t" 2>/dev/null && mv -f "$_t" "$LOG"
}

panel_alert() {
	mkdir -p /etc/nettraffic 2>/dev/null
	printf '%s|%s|wifi|%s\n' "$(date +%s)" "$1" "$2" >> /etc/nettraffic/alerts.log 2>/dev/null
	_t="/etc/nettraffic/alerts.log.tmp.$$"
	tail -n 500 /etc/nettraffic/alerts.log > "$_t" 2>/dev/null && mv -f "$_t" /etc/nettraffic/alerts.log
}

tg_alert() {
	_msg="$1"
	[ -r /etc/telebot/config.env ] || return 0
	_sr="$RUN_DIR"
	. /etc/telebot/config.env
	_tok=$(printf '%s' "${TOKEN:-}" | tr -d '"' | tr -d "'")
	_chat=$(printf '%s' "${CHAT_ID:-}" | tr -d '"' | tr -d "'" | tr -d ' ')
	RUN_DIR="$_sr"
	case "$_tok" in
		''|*[!A-Za-z0-9_:-]*) return 0 ;;
	esac
	case "$_chat" in
		''|*[!0-9-]*) return 0 ;;
	esac
	_cfg="/tmp/.wifi-wd-tg.$$"
	(umask 077; printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$_tok" > "$_cfg") 2>/dev/null || return 0
	curl -4 -s --connect-timeout 4 --max-time 10 -K "$_cfg" --data-urlencode "chat_id=${_chat}" --data-urlencode "text=${_msg}" >/dev/null 2>&1 || true
	rm -f "$_cfg"
}

run_timeout() {
	_tsec="$1"
	shift
	"$@" &
	_tpid=$!
	_t=0
	while kill -0 "$_tpid" 2>/dev/null && [ "$_t" -lt "$_tsec" ]; do
		sleep 1
		_t=$((_t + 1))
	done
	if kill -0 "$_tpid" 2>/dev/null; then
		kill "$_tpid" 2>/dev/null
		wait "$_tpid" 2>/dev/null
		return 124
	fi
	wait "$_tpid"
}

set_state() {
	sed -i "/^$1=/d" "$STATE" 2>/dev/null
	echo "$1=$2" >> "$STATE"
}

get_state() {
	grep "^$1=" "$STATE" 2>/dev/null | cut -d= -f2
}

probe_radio() {
	# $1=radio $2=phy ; sets P_UP P_PHY P_DRV P_DISABLED P_HEALTH
	_r="$1"
	_dev="$2-ap0"
	_st=$(ubus call network.wireless status 2>/dev/null)
	P_UP=$(printf '%s' "$_st" | jq -r --arg r "$_r" '.[$r].up // false' 2>/dev/null)
	P_DISABLED=$(printf '%s' "$_st" | jq -r --arg r "$_r" '.[$r].disabled // false' 2>/dev/null)
	P_PHY=0
	iw dev "$_dev" info >/dev/null 2>&1 && P_PHY=1
	P_DRV=0
	if [ "$P_PHY" = 1 ]; then
		_pf="/tmp/.wifi-probe.$$"
		run_timeout 8 iw dev "$_dev" survey dump > "$_pf" 2>/dev/null
		_rc=$?
		if [ "$_rc" -eq 0 ] && grep -q '^Survey data' "$_pf" 2>/dev/null; then
			P_DRV=1
		fi
		rm -f "$_pf"
	fi
	P_HEALTH=0
	if [ "$P_UP" = "true" ] && [ "$P_PHY" = 1 ] && [ "$P_DRV" = 1 ]; then
		P_HEALTH=1
	fi
}

mark_recovered() {
	log_wd "$1 recovered via $2"
	panel_alert info "$1 recovered via $2"
	set_state "$1" up
}

check_radio() {
	_radio="$1"
	_phy="$2"
	_mod="$3"
	_state=$(get_state "$_radio")

	# Hormati reload WiFi manual via bot telebot (wifi_busy): jangan ganggu selama 120 detik sejak flag ditulis
	_busy=$(cat /tmp/telebot/wifi_busy 2>/dev/null)
	case "$_busy" in ''|*[!0-9]*) _busy=0 ;; esac
	_nowb=$(date +%s)
	if [ "$_busy" -gt 0 ] && [ "$_nowb" -ge "$_busy" ] && [ $((_nowb - _busy)) -lt 120 ]; then
		return 0
	fi

	probe_radio "$_radio" "$_phy"

	if [ "$P_DISABLED" = "true" ]; then
		if [ "$_state" = "down" ]; then
			sed -i "/^$_radio=/d" "$STATE" 2>/dev/null
		fi
		return 0
	fi

	if [ "$P_HEALTH" = 1 ]; then
		if [ "$_state" = "down" ]; then
			mark_recovered "$_radio" "probe berkala"
		fi
		return 0
	fi

	# tidak sehat: tentukan alasan
	_reason=""
	[ "$P_UP" != "true" ] && _reason="${_reason} ubus_down"
	[ "$P_PHY" != 1 ] && _reason="${_reason} phy_hilang"
	[ "$P_PHY" = 1 ] && [ "$P_DRV" != 1 ] && _reason="${_reason} driver_timeout"
	_reason=$(printf '%s' "$_reason" | sed 's/^ //')

	if [ "$_state" != "down" ]; then
		log_wd "$_radio DOWN ($_reason)"
		panel_alert error "$_radio down: $_reason"
		case "$_radio" in
			radio1) tg_alert "[wifi-watchdog] Radio 5GHz down/hilang ($_reason), recovery otomatis dimulai" ;;
			*) tg_alert "[wifi-watchdog] Radio 2.4GHz down ($_reason), recovery otomatis dimulai" ;;
		esac
	fi
	set_state "$_radio" down

	# L1: ubus up (phy ada, status down)
	if [ "$P_PHY" = 1 ] && [ "$P_UP" != "true" ]; then
		ubus call network.wireless up "{\"radio\":\"$_radio\"}" >/dev/null 2>&1 || true
		sleep 3
		probe_radio "$_radio" "$_phy"
		[ "$P_HEALTH" = 1 ] && { mark_recovered "$_radio" "L1 ubus up"; return 0; }
	fi

	# L2: radio bounce penuh
	log_wd "$_radio recovery L2: radio bounce"
	ubus call network.wireless down "{\"radio\":\"$_radio\"}" >/dev/null 2>&1 || true
	sleep 2
	ubus call network.wireless up "{\"radio\":\"$_radio\"}" >/dev/null 2>&1 || true
	sleep 4
	probe_radio "$_radio" "$_phy"
	[ "$P_HEALTH" = 1 ] && { mark_recovered "$_radio" "L2 radio bounce"; return 0; }

	# L3-L5 (berat, ganggu radio lain) hanya saat transisi down pertama atau tiap >=30 menit
	_nowf=$(date +%s)
	_lastfull=$(cat "$FULLSTATE" 2>/dev/null)
	case "$_lastfull" in
		''|*[!0-9]*) _lastfull=0 ;;
	esac
	_full=0
	if [ "$_state" != "down" ] || [ $((_nowf - _lastfull)) -ge 1800 ]; then
		_full=1
	fi
	if [ "$_full" = 1 ]; then
	echo "$_nowf" > "$FULLSTATE" 2>/dev/null
	# L3: restart wpad (hostapd userspace), lalu naikkan kedua radio lagi
	log_wd "$_radio recovery L3: restart wpad"
	service wpad restart >/dev/null 2>&1 || true
	sleep 5
	ubus call network.wireless up "{\"radio\":\"$_radio\"}" >/dev/null 2>&1 || true
	ubus call network.wireless up '{"radio":"radio0"}' >/dev/null 2>&1 || true
	ubus call network.wireless up '{"radio":"radio1"}' >/dev/null 2>&1 || true
	sleep 3
	probe_radio "$_radio" "$_phy"
	[ "$P_HEALTH" = 1 ] && { mark_recovered "$_radio" "L3 restart wpad"; return 0; }

	# L4: reload modul driver
	if [ -n "$_mod" ]; then
		log_wd "$_radio recovery L4: reload modul $_mod"
		rmmod "$_mod" 2>/dev/null || true
		sleep 1
		modprobe "$_mod" 2>/dev/null || true
		sleep 3
		ubus call network.wireless up "{\"radio\":\"$_radio\"}" >/dev/null 2>&1 || true
		sleep 4
		probe_radio "$_radio" "$_phy"
		[ "$P_HEALTH" = 1 ] && { mark_recovered "$_radio" "L4 reload modul $_mod"; return 0; }
	fi

	# L5: reboot otomatis sebagai jalan terakhir, cooldown 6 jam (persisten di overlay)
	log_wd "$_radio MASIH DOWN setelah semua recovery"
	_now=$(date +%s)
	_last=$(tail -n 1 "$REBOOTLOG" 2>/dev/null)
	case "$_last" in
		''|*[!0-9]*) _last=0 ;;
	esac
	if [ $((_now - _last)) -ge 21600 ]; then
		mkdir -p /etc/nettraffic 2>/dev/null
		echo "$_now" >> "$REBOOTLOG" 2>/dev/null
		log_wd "$_radio reboot otomatis (recovery terakhir gagal)"
		panel_alert error "$_radio masih down, reboot otomatis dilakukan"
		tg_alert "[wifi-watchdog] Radio $_radio tidak pulih dengan recovery ringan, router reboot otomatis"
		sync 2>/dev/null || true
		sleep 2
		reboot 2>/dev/null || reboot -f 2>/dev/null || true
		log_wd "$_radio perintah reboot kembali tanpa reboot!"
	else
		log_wd "$_radio masih down, cooldown reboot aktif (reboot otomatis terakhir $_last)"
	fi
	fi
	return 1
}

_uptime=$(cut -d' ' -f1 /proc/uptime 2>/dev/null | cut -d. -f1)
case "$_uptime" in
	''|*[!0-9]*) _uptime=0 ;;
esac
[ "$_uptime" -ge 180 ] || exit 0

check_radio radio1 phy1 mt76x2e
check_radio radio0 phy0 mt7603e
exit 0
