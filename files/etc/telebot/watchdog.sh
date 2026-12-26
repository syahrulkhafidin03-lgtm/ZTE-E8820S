#!/bin/sh
# Silent 5-Minute Cron Auto-Heal Watchdog (Hanya kirim alert jika ada kejadian kritis)
. /etc/telebot/config.env

is_svc_running() {
    case "$1" in
        voucher_web) pgrep -f "VOUCHER/server\.py" > /dev/null 2>&1 ;;
        voucher_bot) pgrep -f "VOUCHER/bot\.py" > /dev/null 2>&1 ;;
        mwan3)       pgrep -f "mwan3track" > /dev/null 2>&1 || pgrep -f "mwan3rtmon" > /dev/null 2>&1 ;;
        nettraffic)  pgrep -f "nettrafficd" > /dev/null 2>&1 ;;
        telebot)       pgrep -f "telebot/bot\.sh" > /dev/null 2>&1 ;;
        *)           pgrep -f "$1" > /dev/null 2>&1 ;;
    esac
}

nslookup_timed() {
    _f="/tmp/.wd-nslookup.$$"
    nslookup google.com 127.0.0.1 > "$_f" 2>&1 &
    _p=$!
    _t=0
    while kill -0 "$_p" 2>/dev/null && [ "$_t" -lt 8 ]; do
        sleep 1
        _t=$((_t + 1))
    done
    if kill -0 "$_p" 2>/dev/null; then
        kill "$_p" 2>/dev/null
        wait "$_p" 2>/dev/null
        rm -f "$_f"
        return 1
    fi
    wait "$_p" 2>/dev/null
    _rc=$?
    rm -f "$_f"
    [ "$_rc" -eq 0 ]
}

HEALED=""
FAILED=""

# 1. Pastikan semua daemon penting aktif (Pipe-Free Check)
for svc in dnsmasq smartdns nodogsplash uhttpd voucher_web voucher_bot mwan3 nettraffic telebot; do
    if [ -x "/etc/init.d/$svc" ] && "/etc/init.d/$svc" enabled 2>/dev/null; then
        if ! is_svc_running "$svc"; then
            "/etc/init.d/$svc" restart > /dev/null 2>&1
            sleep 2
            if is_svc_running "$svc"; then
                HEALED="${HEALED}• <code>$svc</code> (Auto-Restarted ✅)
"
            else
                FAILED="${FAILED}• <code>$svc</code> (Failed ❌)
"
            fi
        fi
    fi
done

# 2. Pastikan radio Wi-Fi yang aktif di LuCI/UCI dalam kondisi UP (abaikan saat reload manual)
BUSY_TS=$(cat "$RUN_DIR/wifi_busy" 2>/dev/null)
case "$BUSY_TS" in ''|*[!0-9]*) BUSY_TS=0 ;; esac
NOW_TS=$(date +%s)
if [ "$BUSY_TS" -eq 0 ] || [ "$NOW_TS" -lt "$BUSY_TS" ] || [ $((NOW_TS - BUSY_TS)) -gt 60 ]; then
    rm -f "$RUN_DIR/wifi_busy" 2>/dev/null
    DEAD_RADIOS=$(ubus call network.wireless status 2>/dev/null | jq -r 'to_entries[] | select(.value.disabled == false and .value.autostart == true and .value.up == false) | .key')
    if [ -n "$DEAD_RADIOS" ]; then
        for R in $DEAD_RADIOS; do
            wifi up "$R" > /dev/null 2>&1
            sleep 3
        done
        HEALED="${HEALED}• <code>WLAN ($DEAD_RADIOS)</code> (Restored UP ✅)
"
    fi
fi

# 3. Pastikan resolusi DNS berjalan
if ! nslookup_timed; then
    /etc/init.d/smartdns restart > /dev/null 2>&1
    /etc/init.d/dnsmasq restart > /dev/null 2>&1
    sleep 1
    if nslookup_timed; then
        HEALED="${HEALED}• <code>DNS Resolver</code> (Healed ✅)
"
    else
        FAILED="${FAILED}• <code>DNS Resolver</code> (Unresponsive ❌)
"
    fi
fi

# 4. Guard RAM < 35 MB
RAM_ALERT=""
RAM_KB=$(awk '/MemAvailable/ {print int($2)}' /proc/meminfo)
if [ "${RAM_KB:-99999}" -lt 35840 ]; then
    RAM_BEFORE=$(awk -v k="$RAM_KB" 'BEGIN {printf "%.1f", k/1024}')
    sync
    echo 3 > /proc/sys/vm/drop_caches 2>/dev/null
    [ -w /proc/sys/vm/compact_memory ] && echo 1 > /proc/sys/vm/compact_memory 2>/dev/null
    sleep 1
    RAM_AFTER=$(awk '/MemAvailable/ {printf "%.1f", $2/1024}' /proc/meminfo)
    RAM_ALERT="<b>Low RAM Guard:</b> ${RAM_BEFORE} MB → <b>${RAM_AFTER} MB</b> (Cache flushed)
"
fi

# Keluar senyap jika semua normal
[ -z "$HEALED" ] && [ -z "$FAILED" ] && [ -z "$RAM_ALERT" ] && exit 0

TXT="🚨 <b>WATCHDOG AUTO-RECOVERY</b>

"
[ -n "$HEALED" ] && TXT="${TXT}<b>Komponen Dipulihkan:</b>
${HEALED}
"
[ -n "$FAILED" ] && TXT="${TXT}<b>Komponen Bermasalah:</b>
${FAILED}
"
[ -n "$RAM_ALERT" ] && TXT="${TXT}${RAM_ALERT}"

curl -4 -s --connect-timeout 4 --max-time 10 "https://api.telegram.org/bot$TOKEN/sendMessage" \
    --data-urlencode "chat_id=$CHAT_ID" \
    --data-urlencode "text=$TXT" \
    --data-urlencode "parse_mode=HTML" \
    --data-urlencode "reply_markup=$MAIN_KB" > /dev/null 2>&1
