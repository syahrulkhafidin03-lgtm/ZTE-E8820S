#!/bin/sh
. /etc/telebot/config.env

mkdir -p "$BASE_DIR" "$RUN_DIR" /root/.cloudflared
touch "$RULES_FILE" "$KNOWN_MACS"

# Single-instance guard (cegah proses ganda saat di-start/timpa)
LOCK_DIR="$RUN_DIR/bot.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    OLD_BOT_PID=$(cat "$LOCK_DIR/pid" 2>/dev/null)
    if [ -n "$OLD_BOT_PID" ] && [ "$OLD_BOT_PID" != "$$" ] && kill -0 "$OLD_BOT_PID" 2>/dev/null; then
        exit 0
    fi
    rm -rf "$LOCK_DIR"
    mkdir -p "$LOCK_DIR"
fi
echo "$$" > "$LOCK_DIR/pid"
trap 'rm -rf "$LOCK_DIR"' EXIT INT TERM

if usleep 1000 2>/dev/null; then
    POLL_SLEEP="usleep 500000"
    MAX_POLL=90
else
    POLL_SLEEP="sleep 1"
    MAX_POLL=45
fi

api_call() {
    METHOD="$1"
    shift
    curl -4 -s --connect-timeout 4 --max-time 12 "https://api.telegram.org/bot$TOKEN/$METHOD" "$@"
}

send_msg() {
    TEXT="$1"
    MARKUP="${2:-$MAIN_KB}"
    api_call "sendMessage" \
        --data-urlencode "chat_id=$CHAT_ID" \
        --data-urlencode "text=$TEXT" \
        --data-urlencode "parse_mode=HTML" \
        --data-urlencode "reply_markup=$MARKUP" > /dev/null
}

send_msg_id() {
    TEXT="$1"
    MARKUP="${2:-$MAIN_KB}"
    api_call "sendMessage" \
        --data-urlencode "chat_id=$CHAT_ID" \
        --data-urlencode "text=$TEXT" \
        --data-urlencode "parse_mode=HTML" \
        --data-urlencode "reply_markup=$MARKUP" | jq -r '.result.message_id // empty' 2>/dev/null
}

edit_msg() {
    MSG_ID="$1"
    TEXT="$2"
    MARKUP="$3"
    if [ -n "$MARKUP" ]; then
        api_call "editMessageText" \
            --data-urlencode "chat_id=$CHAT_ID" \
            --data-urlencode "message_id=$MSG_ID" \
            --data-urlencode "text=$TEXT" \
            --data-urlencode "parse_mode=HTML" \
            --data-urlencode "reply_markup=$MARKUP"
    else
        api_call "editMessageText" \
            --data-urlencode "chat_id=$CHAT_ID" \
            --data-urlencode "message_id=$MSG_ID" \
            --data-urlencode "text=$TEXT" \
            --data-urlencode "parse_mode=HTML"
    fi
}

answer_cb() {
    CB_ID="$1"
    CB_TXT="$2"
    if [ -n "$CB_TXT" ]; then
        api_call "answerCallbackQuery" \
            --data-urlencode "callback_query_id=$CB_ID" \
            --data-urlencode "text=$CB_TXT" > /dev/null &
    else
        api_call "answerCallbackQuery" \
            --data-urlencode "callback_query_id=$CB_ID" > /dev/null &
    fi
}

send_backup_archive() {
    TS=$(date +%Y%m%d_%H%M%S)
    BK_FILE="$RUN_DIR/ZTE_E8820S_Backup_${TS}.tar.gz"
    TARGETS="/etc/config /etc/telebot"
    [ -d /etc/VOUCHER ] && TARGETS="$TARGETS /etc/VOUCHER"
    # Kecualikan binary cloudflared (40MB, bisa download ulang) dan config.env (token) dari arsip.
    tar -czf "$BK_FILE" --exclude='cloudflared' --exclude='*/cloudflared' --exclude='config.env' --exclude='*/config.env' $TARGETS 2>/dev/null
    if [ -s "$BK_FILE" ]; then
        SZ=$(ls -lh "$BK_FILE" | awk '{print $5}')
        CAP="💾 Router & Voucher Backup ($SZ)
Host: ZTE E8820S | $(date '+%Y-%m-%d %H:%M:%S')
(arsip tanpa binary cloudflared & config.env)"
        _cfg="/tmp/.tb-backup.$$"
        (umask 077; printf 'url = "https://api.telegram.org/bot%s/sendDocument"\n' "$TOKEN" > "$_cfg") 2>/dev/null
        HTTP_CODE=$(curl -4 -s -o /dev/null -w '%{http_code}' --connect-timeout 5 --max-time 120 -K "$_cfg" -F "chat_id=$CHAT_ID" -F "document=@$BK_FILE" -F "caption=$CAP" 2>/dev/null)
        rm -f "$_cfg" "$BK_FILE"
        if [ "$HTTP_CODE" = "200" ]; then
            send_msg "✅ <b>BACKUP TERKIRIM</b>
Ukuran: $SZ (HTTP 200)"
        else
            send_msg "❌ <b>BACKUP GAGAL TERKIRIM</b>
HTTP: ${HTTP_CODE:-timeout} • Ukuran arsip: $SZ"
        fi
    else
        send_msg "❌ Gagal membuat arsip backup."
    fi
}

# ==================== FALLBACK WATCHER PERANGKAT BARU BR-LAN (30s THROTTLE) ====================
check_new_lan_clients() {
    [ ! -f /tmp/dhcp.leases ] && return
    awk '$3 ~ /^192\.168\.11\./ {print tolower($2)"|"$3"|"$4}' /tmp/dhcp.leases 2>/dev/null | while IFS='|' read -r MAC IP HOST; do
        [ -z "$MAC" ] || [ "$MAC" = "00:00:00:00:00:00" ] && continue
        _known=$(grep -i "^${MAC}|" "$KNOWN_MACS" 2>/dev/null | head -n 1)
        if [ -z "$_known" ]; then
            ACTION="add" MACADDR="$MAC" IPADDR="$IP" HOSTNAME="$HOST" /etc/telebot/dhcp_hook.sh
        elif [ "$(echo "$_known" | cut -d'|' -f2)" != "$IP" ]; then
            ACTION="add" MACADDR="$MAC" IPADDR="$IP" HOSTNAME="$HOST" /etc/telebot/dhcp_hook.sh
        fi
    done
}

# ==================== NFTABLES PER-DEVICE CONTROL ====================
apply_device_rules() {
    nft delete table inet telebot_ctrl 2>/dev/null
    nft add table inet telebot_ctrl 2>/dev/null
    nft add chain inet telebot_ctrl forward '{ type filter hook forward priority -10; policy accept; }' 2>/dev/null

    while IFS='|' read -r ACT MAC IP KBPS; do
        [ -z "$MAC" ] && continue
        CUR_IP=$(awk -v m="$MAC" 'tolower($2)==tolower(m) {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
        [ -z "$CUR_IP" ] && CUR_IP=$(ip -4 neigh show | awk -v m="$MAC" 'tolower($5)==tolower(m) {print $1; exit}')
        [ -z "$CUR_IP" ] && CUR_IP="$IP"

        if [ "$ACT" = "BLOCK" ]; then
            nft add rule inet telebot_ctrl forward ether saddr "$MAC" drop 2>/dev/null
            [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" drop 2>/dev/null
        elif [ "$ACT" = "LIMIT" ]; then
            [ -z "$KBPS" ] && KBPS=250
            BURST=$((KBPS * 2))
            [ "$BURST" -lt 32 ] && BURST=32
            nft add rule inet telebot_ctrl forward ether saddr "$MAC" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
            [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
        fi
    done < "$RULES_FILE"
}

set_device_rule() {
    ACT="$1"
    MAC=$(echo "$2" | tr 'A-Z' 'a-z')
    IP="$3"
    KBPS="$4"
    grep -vi "|$MAC|" "$RULES_FILE" > "$RULES_FILE.tmp" 2>/dev/null
    mv "$RULES_FILE.tmp" "$RULES_FILE"
    if [ "$ACT" != "NONE" ]; then
        echo "${ACT}|${MAC}|${IP}|${KBPS}" >> "$RULES_FILE"
    fi
    apply_device_rules
}

get_device_rule() {
    MAC=$(echo "$1" | tr 'A-Z' 'a-z')
    awk -F'|' -v m="$MAC" 'tolower($2)==m {print $1; exit}' "$RULES_FILE" 2>/dev/null
}

get_device_kbps() {
    MAC=$(echo "$1" | tr 'A-Z' 'a-z')
    awk -F'|' -v m="$MAC" 'tolower($2)==m {print ($4 != "" ? $4 : "250"); exit}' "$RULES_FILE" 2>/dev/null
}

format_kbps() {
    KB="$1"
    [ -z "$KB" ] && KB=250
    awk -v k="$KB" 'BEGIN {
        mbps = k / 125.0;
        if (mbps < 1.0) printf "%.0f Kbps", k * 8;
        else if (mbps == int(mbps)) printf "%d Mbps", mbps;
        else printf "%.1f Mbps", mbps;
    }'
}

parse_speed_to_kbps() {
    RAW=$(echo "$1" | tr 'A-Z,' 'a-z.' | tr -d ' ')
    awk -v s="$RAW" 'BEGIN {
        if (s ~ /^[0-9]+(\.[0-9]+)?(k|kbps)?$/ && s ~ /k/) {
            gsub(/(kbps|k)/, "", s);
            val = s + 0;
            if (val <= 0) exit 1;
            kbps = int((val / 8.0) + 0.5);
        } else {
            gsub(/(mbps|m)/, "", s);
            if (s !~ /^[0-9]+(\.[0-9]+)?$/) exit 1;
            val = s + 0;
            if (val <= 0) exit 1;
            kbps = int((val * 125.0) + 0.5);
        }
        if (kbps < 8) kbps = 8;
        if (kbps > 125000) kbps = 125000;
        print kbps;
    }'
}

# ==================== TUNNEL MANAGER ====================
stop_tunnel() {
    if [ -f "$TUNNEL_STATE" ]; then
        OLD_PID=$(awk -F'|' '{print ($1=="ACTIVE"?$3:$2)}' "$TUNNEL_STATE" 2>/dev/null)
        [ -n "$OLD_PID" ] && kill -9 "$OLD_PID" 2>/dev/null
    fi
    touch /tmp/telebot/tunnel.disabled 2>/dev/null
    rm -f "$TUNNEL_STATE"
    killall -9 cloudflared 2>/dev/null
    rm -f "$LOG"
}

start_tunnel() {
    TARGET_PORT="$1"
    TARGET_NAME="$2"

    if [ ! -s "$BIN" ]; then
        send_msg "❌ <b>BINARY MISSING</b>

File <code>$BIN</code> tidak ditemukan atau kosong (0 byte)."
        return
    fi
    [ ! -x "$BIN" ] && chmod +x "$BIN" 2>/dev/null

    if [ -f "$TUNNEL_STATE" ] && grep -q "^STARTING|" "$TUNNEL_STATE" 2>/dev/null; then
        CUR_PID=$(cut -d'|' -f2 "$TUNNEL_STATE")
        CUR_PORT=$(cut -d'|' -f3 "$TUNNEL_STATE")
        if [ "$CUR_PORT" = "$TARGET_PORT" ] && kill -0 "$CUR_PID" 2>/dev/null; then
            send_msg "⏳ <b>TUNNEL IN PROGRESS</b>

<b>Target:</b> $TARGET_NAME
<b>Status:</b> Sedang negosiasi dengan Cloudflare, tunggu sebentar..."
            return
        fi
    fi

    if [ -f "$TUNNEL_STATE" ] && grep -q "^ACTIVE|" "$TUNNEL_STATE" 2>/dev/null; then
        CUR_PID=$(cut -d'|' -f3 "$TUNNEL_STATE")
        CUR_PORT=$(cut -d'|' -f4 "$TUNNEL_STATE")
        CUR_NAME=$(cut -d'|' -f5 "$TUNNEL_STATE")
        CUR_LINK=$(cut -d'|' -f6 "$TUNNEL_STATE")
        if [ "$CUR_PORT" = "$TARGET_PORT" ] && kill -0 "$CUR_PID" 2>/dev/null && [ -n "$CUR_LINK" ]; then
            INLINE=$(jq -nc --arg lbl "🌐 Open $CUR_NAME" --arg url "$CUR_LINK" '{inline_keyboard:[[{"text":$lbl,"url":$url}],[{"text":"⏱️ +30m TTL","callback_data":"tun_extend"},{"text":"🛑 Stop","callback_data":"tun_stop"}]]}')
            send_msg "🟢 <b>TUNNEL ALREADY ACTIVE</b>

<b>Target:</b> $CUR_NAME
<b>Endpoint:</b> <a href=\"$CUR_LINK\">$CUR_LINK</a>" "$INLINE"
            return
        fi
    fi

    stop_tunnel
    rm -f /tmp/telebot/tunnel.disabled 2>/dev/null

    HOME="/root" "$BIN" tunnel --protocol http2 --no-autoupdate --url "http://127.0.0.1:$TARGET_PORT" > "$LOG" 2>&1 &
    CF_PID=$!
    echo "STARTING|$CF_PID|$TARGET_PORT|$TARGET_NAME|" > "$TUNNEL_STATE"

    STATUS_MSG_ID=$(send_msg_id "⏳ <b>CONNECTING TUNNEL</b>

<b>Target:</b> $TARGET_NAME
<b>Transport:</b> HTTP/2 (estimasi 10–25 detik)")

    sleep 1
    if ! kill -0 "$CF_PID" 2>/dev/null; then
        if grep -qiE 'flag|cliutil|usage' "$LOG" 2>/dev/null; then
            : > "$LOG"
            HOME="/root" "$BIN" tunnel --url "http://127.0.0.1:$TARGET_PORT" > "$LOG" 2>&1 &
            CF_PID=$!
            echo "STARTING|$CF_PID|$TARGET_PORT|$TARGET_NAME|" > "$TUNNEL_STATE"
        fi
    fi

    TICK=0
    LINK=""
    while [ $TICK -lt $MAX_POLL ]; do
        $POLL_SLEEP
        if [ ! -f "$TUNNEL_STATE" ] || ! grep -q "^STARTING|$CF_PID|" "$TUNNEL_STATE" 2>/dev/null; then
            exit 0
        fi
        if ! kill -0 "$CF_PID" 2>/dev/null; then
            break
        fi
        LINK=$(grep -o 'https://[-a-zA-Z0-9]*\.trycloudflare\.com' "$LOG" 2>/dev/null | head -n 1)
        [ -n "$LINK" ] && break
        TICK=$((TICK + 1))
    done

    if [ ! -f "$TUNNEL_STATE" ] || ! grep -q "^STARTING|$CF_PID|" "$TUNNEL_STATE" 2>/dev/null; then
        exit 0
    fi

    if [ -n "$LINK" ]; then
        echo "ACTIVE|$(date +%s)|$CF_PID|$TARGET_PORT|$TARGET_NAME|$LINK" > "$TUNNEL_STATE"
        if [ "$TARGET_PORT" = "80" ]; then
            SW_BTN='{"text":"🎫 Switch Voucher (:8088)","callback_data":"tun_voucher"}'
        else
            SW_BTN='{"text":"🖥️ Switch LuCI (:80)","callback_data":"tun_luci"}'
        fi
        INLINE=$(jq -nc --arg lbl "🌐 Open $TARGET_NAME" --arg url "$LINK" --argjson sw "$SW_BTN" '{inline_keyboard:[[{"text":$lbl,"url":$url}],[$sw,{"text":"⏱️ +30m","callback_data":"tun_extend"}],[{"text":"🛑 Terminate Tunnel","callback_data":"tun_stop"}]]}')
        DONE_TXT="🖥️ <b>TUNNEL ESTABLISHED</b>

<b>Target:</b> $TARGET_NAME
<b>Endpoint:</b> <a href=\"$LINK\">$LINK</a>
<b>Session TTL:</b> 30m"
        if [ -n "$STATUS_MSG_ID" ]; then
            EDIT_RES=$(edit_msg "$STATUS_MSG_ID" "$DONE_TXT" "$INLINE")
            echo "$EDIT_RES" | grep -q '"ok":true' || send_msg "$DONE_TXT" "$INLINE"
        else
            send_msg "$DONE_TXT" "$INLINE"
        fi
    else
        ERR_LINE=$(grep -vE '^[[:space:]]*$|Thank you for trying|without a Cloudflare|quick way to experiment|no uptime guarantee|Cloudflare Online Services|violating|developers\.cloudflare\.com' "$LOG" 2>/dev/null | head -n 3 | tr '\n' ' ' | cut -c1-180 | sed 's/[&<>]//g')
        stop_tunnel
        FAIL_TXT="❌ <b>TUNNEL FAILED</b>

<b>Target:</b> $TARGET_NAME
<b>Reason:</b> <code>${ERR_LINE:-Handshake timeout (45s)}</code>"
        if [ -n "$STATUS_MSG_ID" ]; then
            EDIT_RES=$(edit_msg "$STATUS_MSG_ID" "$FAIL_TXT")
            echo "$EDIT_RES" | grep -q '"ok":true' || send_msg "$FAIL_TXT"
        else
            send_msg "$FAIL_TXT"
        fi
    fi
}

# ==================== CONNECTED DEVICES SCANNER (DYNAMIC AP-AWARE) ====================
collect_devices() {
    TMP_DEV="$RUN_DIR/dev_scan.tmp"
    : > "$TMP_DEV"
    : > "$RUN_DIR/wifi_sta.tmp"

    AP_LIST=$(iw dev 2>/dev/null | awk '/Interface / {iface=$2} /type AP/ {print iface}')
    for WIF in $AP_LIST; do
        if iw dev "$WIF" info > /dev/null 2>&1; then
            case "$WIF" in phy0*) BAND="2.4G" ;; phy1*) BAND="5G" ;; *) BAND="WiFi" ;; esac
            MASTER=$(basename "$(readlink -f "/sys/class/net/$WIF/master" 2>/dev/null)" 2>/dev/null)
            [ "$MASTER" = "br-voucher" ] && WZONE="VOUCHER" || WZONE="LAN"
            iw dev "$WIF" station dump 2>/dev/null | awk -v b="$BAND" -v z="$WZONE" '
                /^Station / { if (mac != "") print mac"|"b"|"sig"|"z; mac=tolower($2); sig="N/A" }
                /signal avg:/ { sig=$3" dBm" }
                END { if (mac != "") print mac"|"b"|"sig"|"z }
            ' >> "$RUN_DIR/wifi_sta.tmp"
        fi
    done

    ip -4 neigh show 2>/dev/null | grep -E 'br-lan|br-voucher' | grep -vE 'FAILED|INCOMPLETE' | while read -r IP _ DEV _ MAC STATE; do
        MAC=$(echo "$MAC" | tr 'A-Z' 'a-z')
        [ -z "$MAC" ] || [ "$MAC" = "00:00:00:00:00:00" ] && continue

        HOST=$(awk -v m="$MAC" 'tolower($2)==m {print $4; exit}' /tmp/dhcp.leases 2>/dev/null)
        if [ -z "$HOST" ] || [ "$HOST" = "*" ]; then
            HOST="Client-${IP##*.}"
        fi

        WINFO=$(awk -F'|' -v m="$MAC" '$1==m {print $2"|"$3; exit}' "$RUN_DIR/wifi_sta.tmp")
        if [ -n "$WINFO" ]; then
            BAND=$(echo "$WINFO" | cut -d'|' -f1)
            SIG=$(echo "$WINFO" | cut -d'|' -f2)
        else
            BAND="Wired/Idle"
            SIG="-"
        fi

        [ "$DEV" = "br-voucher" ] && ZONE="VOUCHER" || ZONE="LAN"
        echo "${MAC}|${IP}|${ZONE}|${HOST}|${BAND}|${SIG}" >> "$TMP_DEV"
    done

    while IFS='|' read -r MAC BAND SIG WZONE; do
        [ -z "$MAC" ] && continue
        if ! grep -qi "^${MAC}|" "$TMP_DEV" 2>/dev/null; then
            IP=$(awk -v m="$MAC" 'tolower($2)==m {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
            [ -z "$IP" ] && IP="No-IP"
            HOST=$(awk -v m="$MAC" 'tolower($2)==m {print $4; exit}' /tmp/dhcp.leases 2>/dev/null)
            [ -z "$HOST" ] || [ "$HOST" = "*" ] && HOST="STA-${MAC##*:}"
            echo "${MAC}|${IP}|${WZONE}|${HOST}|${BAND}|${SIG}" >> "$TMP_DEV"
        fi
    done < "$RUN_DIR/wifi_sta.tmp"

    awk -F'|' '!seen[$1]++' "$TMP_DEV"
}

render_device_list() {
    MODE="$1"
    MSG_ID="$2"
    DEV_DATA=$(collect_devices)

    if [ -z "$DEV_DATA" ]; then
        TXT="📱 <b>ACTIVE CLIENTS (0)</b>

Tidak ada client aktif terdeteksi."
        KB='{"inline_keyboard":[[{"text":"🔄 Refresh","callback_data":"dev_list"}]]}'
    else
        COUNT=$(echo "$DEV_DATA" | wc -l | tr -d ' ')
        TXT="📱 <b>ACTIVE CLIENTS ($COUNT)</b>"
        BTNS="[]"
        IDX=1
        echo "$DEV_DATA" > "$RUN_DIR/last_devs"
        while IFS='|' read -r MAC IP ZONE HOST BAND SIG; do
            RULE=$(get_device_rule "$MAC")
            TAG=""
            if [ "$RULE" = "BLOCK" ]; then
                TAG=" 🚫"
            elif [ "$RULE" = "LIMIT" ]; then
                KB_VAL=$(get_device_kbps "$MAC")
                LIM_LBL=$(format_kbps "$KB_VAL")
                TAG=" 🐢($LIM_LBL)"
            fi
            [ "$ZONE" = "VOUCHER" ] && ZICON="🎫" || ZICON="🏠"

            TXT="${TXT}

<b>${IDX}. ${HOST}</b>${TAG}
${ZICON} <code>${IP}</code> | ${BAND} (${SIG})"
            BTN_LABEL="${IDX}. ${HOST} (${IP})${TAG}"
            BTNS=$(echo "$BTNS" | jq -c --arg lbl "$BTN_LABEL" --arg cb "dev_info|$MAC" '. + [[{"text":$lbl,"callback_data":$cb}]]')
            IDX=$((IDX + 1))
        done < "$RUN_DIR/last_devs"

        if [ -s "$RULES_FILE" ]; then
            BTNS=$(echo "$BTNS" | jq -c '. + [[{"text":"🔄 Refresh","callback_data":"dev_list"},{"text":"🧹 Reset Rules","callback_data":"dev_clear_rules"}]]')
        else
            BTNS=$(echo "$BTNS" | jq -c '. + [[{"text":"🔄 Refresh","callback_data":"dev_list"}]]')
        fi
        KB="{\"inline_keyboard\":$BTNS}"
    fi

    if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then
        edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
    else
        send_msg "$TXT" "$KB"
    fi
}

render_device_detail() {
    MSG_ID="$1"
    MAC=$(echo "$2" | tr 'A-Z' 'a-z')
    DO_PING="$3"

    IP=$(awk -v m="$MAC" 'tolower($2)==m {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
    [ -z "$IP" ] && IP=$(ip -4 neigh show | awk -v m="$MAC" 'tolower($5)==m {print $1; exit}')
    [ -z "$IP" ] && IP="Unknown"

    HOST=$(awk -v m="$MAC" 'tolower($2)==m {print $4; exit}' /tmp/dhcp.leases 2>/dev/null)
    [ -z "$HOST" ] || [ "$HOST" = "*" ] && HOST="Client-${IP##*.}"

    SECOND_CHAR=$(echo "$MAC" | cut -c2)
    case "$SECOND_CHAR" in
        2|6|a|e) MAC_TYPE="Random MAC" ;;
        *) MAC_TYPE="Hardware MAC" ;;
    esac

    IS_VOUCHER=0
    case "$IP" in
        10.50.0.*) IS_VOUCHER=1 ;;
    esac
    ip -4 neigh show dev br-voucher 2>/dev/null | grep -qi "$MAC" && IS_VOUCHER=1

    W_DETAIL="Wired / Sleep"
    AP_LIST=$(iw dev 2>/dev/null | awk '/Interface / {iface=$2} /type AP/ {print iface}')
    for WIF in $AP_LIST; do
        STA_OUT=$(iw dev "$WIF" station get "$MAC" 2>/dev/null)
        if [ -n "$STA_OUT" ]; then
            case "$WIF" in phy0*) B_PRE="2.4G" ;; phy1*) B_PRE="5G" ;; *) B_PRE="WiFi" ;; esac
            MASTER=$(basename "$(readlink -f "/sys/class/net/$WIF/master" 2>/dev/null)" 2>/dev/null)
            if [ "$MASTER" = "br-voucher" ]; then
                B_NAME="$B_PRE Hotspot"
                IS_VOUCHER=1
            else
                B_NAME="$B_PRE LAN"
            fi
            SIG_VAL=$(echo "$STA_OUT" | awk '/signal avg:/ {print $3" dBm"}')
            TX_BIT=$(echo "$STA_OUT" | awk '/tx bitrate:/ {print $3" "$4}')
            RX_MB=$(echo "$STA_OUT" | awk '/rx bytes:/ {printf "%.1f MB", $3/1048576}')
            TX_MB=$(echo "$STA_OUT" | awk '/tx bytes:/ {printf "%.1f MB", $3/1048576}')
            INACT=$(echo "$STA_OUT" | awk '/inactive time:/ {print $3" ms"}')
            W_DETAIL="$B_NAME ($SIG_VAL)
<b>Traffic:</b> $TX_BIT | ↓$TX_MB ↑$RX_MB (idle $INACT)"
            break
        fi
    done

    RULE=$(get_device_rule "$MAC")
    case "$RULE" in
        BLOCK) RULE_TXT="🚫 Blocked (DROP)" ;;
        LIMIT)
            KB_VAL=$(get_device_kbps "$MAC")
            LIM_LBL=$(format_kbps "$KB_VAL")
            RULE_TXT="🐢 Throttled ($LIM_LBL)"
            ;;
        *) RULE_TXT="✅ Unrestricted" ;;
    esac

    PING_TXT="-"
    if [ "$IP" != "Unknown" ]; then
        P_CNT=1
        [ "$DO_PING" = "1" ] && P_CNT=3
        P_RES=$(ping -c "$P_CNT" -W 1 -q "$IP" 2>/dev/null | awk -F'/' '/round-trip|rtt/ {printf "%.1f ms", $5}')
        [ -n "$P_RES" ] && PING_TXT="🟢 Reachable ($P_RES)" || PING_TXT="🟡 Unreachable / Sleep"
    fi

    NDS_LINE=""
    if [ "$IS_VOUCHER" -eq 1 ] && command -v ndsctl > /dev/null 2>&1; then
        if ndsctl clients 2>/dev/null | grep -qiE "$MAC|$IP"; then
            NDS_LINE="
<b>Captive Auth:</b> 🎫 Authenticated"
        else
            NDS_LINE="
<b>Captive Auth:</b> 🔒 Unauthenticated"
        fi
    fi

    TXT="🔍 <b>CLIENT TELEMETRY</b>

<b>Host:</b> $HOST
<b>IPv4:</b> <code>$IP</code>
<b>MAC:</b> <code>$MAC</code> ($MAC_TYPE)
<b>ICMP:</b> $PING_TXT
<b>Radio:</b> $W_DETAIL
<b>Policy:</b> $RULE_TXT${NDS_LINE}"

    if [ "$RULE" = "BLOCK" ]; then
        BTN_BLK='{"text":"✅ Unblock WAN","callback_data":"dev_unblk|'"$MAC"'"}'
    else
        BTN_BLK='{"text":"🚫 Block WAN","callback_data":"dev_blk|'"$MAC"'"}'
    fi

    if [ "$RULE" = "LIMIT" ]; then
        LIM_ROW='['"$BTN_BLK"',{"text":"⚙️ Ubah Limit","callback_data":"dev_lim_menu|'"$MAC"'"}],[{"text":"🚀 Unlimit Speed","callback_data":"dev_unlim|'"$MAC"'"}]'
    else
        LIM_ROW='['"$BTN_BLK"',{"text":"🐢 Limit Speed","callback_data":"dev_lim_menu|'"$MAC"'"}]'
    fi

    if [ "$IS_VOUCHER" -eq 1 ]; then
        KB='{"inline_keyboard":[[{"text":"📶 Ping & Refresh","callback_data":"dev_ping|'"$MAC"'"},{"text":"👢 Deauth WiFi","callback_data":"dev_kick|'"$MAC"'"}],'"$LIM_ROW"',[{"text":"🎫 Auth Voucher","callback_data":"dev_ndsa|'"$MAC"'"},{"text":"🔒 Deauth Voucher","callback_data":"dev_ndsd|'"$MAC"'"}],[{"text":"⬅️ Client List","callback_data":"dev_list"}]]}'
    else
        KB='{"inline_keyboard":[[{"text":"📶 Ping & Refresh","callback_data":"dev_ping|'"$MAC"'"},{"text":"👢 Deauth WiFi","callback_data":"dev_kick|'"$MAC"'"}],'"$LIM_ROW"',[{"text":"⬅️ Client List","callback_data":"dev_list"}]]}'
    fi

    edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
}

render_limit_menu() {
    MSG_ID="$1"
    MAC=$(echo "$2" | tr 'A-Z' 'a-z')
    RULE=$(get_device_rule "$MAC")
    if [ "$RULE" = "LIMIT" ]; then
        KB_VAL=$(get_device_kbps "$MAC")
        CUR_STAT="🐢 Aktif ($(format_kbps "$KB_VAL"))"
        LAST_ROW='[{"text":"🚀 Unlimit Speed","callback_data":"dev_unlim|'"$MAC"'"},{"text":"⬅️ Kembali","callback_data":"dev_info|'"$MAC"'"}]'
    else
        CUR_STAT="✅ Unrestricted"
        LAST_ROW='[{"text":"⬅️ Kembali","callback_data":"dev_info|'"$MAC"'"}]'
    fi

    TXT="🐢 <b>BANDWIDTH LIMITER</b>

<b>Target:</b> <code>$MAC</code>
<b>Status:</b> $CUR_STAT

Pilih preset kecepatan atau gunakan <b>Custom Limit</b>:"

    KB='{"inline_keyboard":[[{"text":"🐢 512 Kbps","callback_data":"dev_limset|'"$MAC"'|64"},{"text":"🐢 1 Mbps","callback_data":"dev_limset|'"$MAC"'|125"},{"text":"🐢 2 Mbps","callback_data":"dev_limset|'"$MAC"'|250"}],[{"text":"🐢 5 Mbps","callback_data":"dev_limset|'"$MAC"'|625"},{"text":"🐢 10 Mbps","callback_data":"dev_limset|'"$MAC"'|1250"},{"text":"✏️ Custom","callback_data":"dev_lim_cust|'"$MAC"'|'"$MSG_ID"'"}],'"$LAST_ROW"']}'

    edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
}

render_limit_custom_prompt() {
    MSG_ID="$1"
    MAC=$(echo "$2" | tr 'A-Z' 'a-z')
    TXT="✏️ <b>CUSTOM BANDWIDTH LIMIT</b>

<b>Target:</b> <code>$MAC</code>

Ketik &amp; kirim angka kecepatan dalam <b>Mbps</b>:
• Contoh: <code>0.5</code>, <code>1.5</code>, <code>3</code>, atau <code>512k</code>"
    KB='{"inline_keyboard":[[{"text":"❌ Batal","callback_data":"dev_lim_cancel|'"$MAC"'"}]]}'
    edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
}

render_host_status() {
    MODE="$1"
    MSG_ID="$2"
    UPTIME_STR=$(uptime | sed 's/^.*up //; s/, *load.*//')
    NOW_TIME=$(date '+%H:%M:%S %Z')
    RAM_AVAIL=$(awk '/MemAvailable/ {printf "%.1f", $2/1024}' /proc/meminfo)
    RAM_TOT=$(awk '/MemTotal/ {printf "%.1f", $2/1024}' /proc/meminfo)
    SWAP_USED=$(awk '/SwapTotal/ {t=$2} /SwapFree/ {f=$2} END {printf "%.1f/%.1f", (t-f)/1024, t/1024}' /proc/meminfo)
    LOAD_AVG=$(awk '{print $1", "$2", "$3}' /proc/loadavg)
    OVL_STAT=$(df -h /overlay 2>/dev/null | awk 'NR==2 {print $3"/"$2" ("$5")"}')
    LAN_CNT=$(ip -4 neigh show dev br-lan 2>/dev/null | grep -cvE 'FAILED|INCOMPLETE')
    VCH_CNT=$(ip -4 neigh show dev br-voucher 2>/dev/null | grep -cvE 'FAILED|INCOMPLETE')
    if [ -f "$TUNNEL_STATE" ] && grep -q '^ACTIVE|' "$TUNNEL_STATE" 2>/dev/null; then
        T_LINK=$(cut -d'|' -f6 "$TUNNEL_STATE")
        TUN_STAT="🟢 Active (<a href=\"$T_LINK\">Open</a>)"
    else
        TUN_STAT="⚪ Standby"
    fi

    TXT="📊 <b>HOST TELEMETRY (ZTE E8820S)</b>

<b>Uptime:</b> $UPTIME_STR ($NOW_TIME)
<b>Memory:</b> ${RAM_AVAIL}/${RAM_TOT} MB free
<b>Swap:</b> ${SWAP_USED} MB used
<b>Extroot:</b> $OVL_STAT
<b>CPU Load:</b> $LOAD_AVG
<b>Clients:</b> ${LAN_CNT} LAN | ${VCH_CNT} Voucher
<b>Auto-Heal:</b> ✅ Watchdog 5m + WAN/LAN Hooks
<b>Tunnel:</b> $TUN_STAT"

    KB='{"inline_keyboard":[[{"text":"🧹 Flush RAM & Swap","callback_data":"host_ram_flush"},{"text":"🔄 Refresh","callback_data":"host_refresh"}],[{"text":"📡 Reload Wi-Fi","callback_data":"host_wifi_restart"},{"text":"🕒 Sync NTP","callback_data":"host_ntp_sync"}],[{"text":"💾 Backup Config","callback_data":"vb_backup"},{"text":"🔁 Reboot Router","callback_data":"host_reboot_ask"}]]}'

    if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then
        edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
    else
        send_msg "$TXT" "$KB"
    fi
}

_traffic_fmt() {
    awk -v v="$1" 'BEGIN { if (v >= 1073741824) printf "%.2f GB", v/1073741824; else if (v >= 1048576) printf "%.1f MB", v/1048576; else if (v >= 1024) printf "%.0f KB", v/1024; else printf "%d B", v }'
}

render_traffic() {
    MODE="$1"
    MSG_ID="$2"
    SF="/var/run/nettraffic/status.json"
    KB='{"inline_keyboard":[[{"text":"🔄 Refresh","callback_data":"traffic_refresh"}]]}'
    if [ ! -s "$SF" ]; then
        TXT="⚠️ <b>TRAFFIC MONITOR</b>

Monitor trafik (nettraffic) tidak aktif / data status tidak ditemukan."
        if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null; else send_msg "$TXT" "$KB"; fi
        return
    fi
    _stats=$(jq -r '[(.rx_rate//0),(.tx_rate//0),(.day_rx//0),(.day_tx//0),(.month_rx//0),(.month_tx//0),((.quality.gw_avg)//0),((.quality.gw_loss)//100),((.quality.inet_avg)//0),((.quality.inet_loss)//100)] | @tsv' "$SF" 2>/dev/null)
    _down=$(jq -r '[.health | to_entries[] | select((.value|type)=="object" and .value.running==false) | .key] | join(", ")' "$SF" 2>/dev/null)
    _alert=$(jq -r '(.alerts // []) | last | if . then "\(.level) \(.source): \(.message)" else "" end' "$SF" 2>/dev/null)
    _alert=$(printf '%s' "$_alert" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g')
    _oifs=$IFS
    IFS='	'
    set -- $_stats
    IFS=$_oifs
    _rxr=$(format_kbps "$(awk -v r="${1:-0}" 'BEGIN {printf "%.0f", r/1024}')")
    _txr=$(format_kbps "$(awk -v r="${2:-0}" 'BEGIN {printf "%.0f", r/1024}')")
    _day="$(_traffic_fmt "${3:-0}") + $(_traffic_fmt "${4:-0}")"
    _mon="$(_traffic_fmt "${5:-0}") + $(_traffic_fmt "${6:-0}")"
    _gw="${7:-0}"; _gwl="${8:-100}"; _inet="${9:-0}"; _inl="${10:-100}"
    _gw_txt=$(awk -v a="$_gw" -v l="$_gwl" 'BEGIN { if (l >= 100) printf "timeout"; else printf "%.1f ms (loss %s%%)", a, l }')
    _inet_txt=$(awk -v a="$_inet" -v l="$_inl" 'BEGIN { if (l >= 100) printf "timeout"; else printf "%.1f ms (loss %s%%)", a, l }')
    if [ -n "$_down" ]; then
        _svc_txt="🔴 Down: $_down"
    else
        _svc_txt="✅ Semua service sehat"
    fi
    _alert_line=""
    [ -n "$_alert" ] && _alert_line="
<b>Insiden terakhir:</b> $_alert"
    TXT="📊 <b>TRAFFIC MONITOR (live)</b>

<b>Download:</b> $_rxr
<b>Upload:</b> $_txr
<b>Hari ini (↓+↑):</b> $_day
<b>Bulan ini (↓+↑):</b> $_mon

<b>Kualitas DNS/WAN:</b>
• Gateway ONT: $_gw_txt
• Internet: $_inet_txt

<b>Service:</b> $_svc_txt$_alert_line"
    if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null; else send_msg "$TXT" "$KB"; fi
}

render_wan_dns() {
    MODE="$1"
    MSG_ID="$2"
    WAN_LIST=""
    ACTIVE_DEVS=$(ip -o -4 addr show 2>/dev/null | awk '$2 !~ /^(lo|br-lan|br-voucher)$/ {print $2}' | sort -u)
    for IF in $ACTIVE_DEVS; do
        IP_IF=$(ip -4 addr show dev "$IF" 2>/dev/null | awk '/inet / {print $2; exit}')
        if [ -n "$IP_IF" ]; then
            GW_IF=$(ip route show default dev "$IF" 2>/dev/null | awk '{print $3; exit}')
            RX_GB=$(awk -v d="$IF:" '$1==d {printf "%.2f GB", $2/1073741824}' /proc/net/dev 2>/dev/null)
            TX_GB=$(awk -v d="$IF:" '$1==d {printf "%.2f GB", $10/1073741824}' /proc/net/dev 2>/dev/null)
            if [ -n "$GW_IF" ]; then
                WAN_LIST="${WAN_LIST}
• <b>$IF:</b> <code>$IP_IF</code> → GW <code>$GW_IF</code> (↓${RX_GB} ↑${TX_GB})"
            else
                WAN_LIST="${WAN_LIST}
• <b>$IF:</b> <code>$IP_IF</code> (↓${RX_GB} ↑${TX_GB})"
            fi
        fi
    done
    [ -z "$WAN_LIST" ] && WAN_LIST="
• No active WAN interface"

    MWAN_STAT=""
    if command -v mwan3 > /dev/null 2>&1 && pgrep -f mwan3track > /dev/null 2>&1; then
        MWAN_UP=$(mwan3 interfaces 2>/dev/null | awk '/is online/ {printf "%s ", $2}')
        [ -n "$MWAN_UP" ] && MWAN_STAT="
<b>MWAN3 Online:</b> <code>${MWAN_UP% }</code>"
    fi

    ping -c 1 -W 1 -q 1.1.1.1 2>/dev/null | awk -F'/' '/round-trip|rtt/ {printf "%.1f ms", $5}' > "$RUN_DIR/p_cf.tmp" &
    ping -c 1 -W 1 -q 8.8.8.8 2>/dev/null | awk -F'/' '/round-trip|rtt/ {printf "%.1f ms", $5}' > "$RUN_DIR/p_gg.tmp" &
    wait
    P_CF=$(cat "$RUN_DIR/p_cf.tmp" 2>/dev/null)
    P_GG=$(cat "$RUN_DIR/p_gg.tmp" 2>/dev/null)

    if grep -qi ':17A5 ' /proc/net/tcp /proc/net/tcp6 2>/dev/null && nslookup google.com 127.0.0.1 > /dev/null 2>&1; then
        DNS_LINE="SmartDNS 127.0.0.1#6053 (🟢 Verified)"
    else
        DNS_LINE="SmartDNS 127.0.0.1#6053 (⚠️ Check Needed)"
    fi

    TXT="🌐 <b>UPLINK, TRAFFIC &amp; DNS</b>

<b>Active Interfaces:</b>${WAN_LIST}${MWAN_STAT}

<b>ICMP 1.1.1.1:</b> ${P_CF:-Timeout}
<b>ICMP 8.8.8.8:</b> ${P_GG:-Timeout}
<b>Resolver:</b> $DNS_LINE"

    KB='{"inline_keyboard":[[{"text":"🔄 Reload DNS & SmartDNS","callback_data":"dns_flush"}],[{"text":"🔀 Restart mwan3","callback_data":"wan_mwan_restart"},{"text":"🔄 Renew DHCP WAN","callback_data":"wan_dhcp_renew"}],[{"text":"🔄 Refresh","callback_data":"wan_refresh"}]]}'

    if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then
        edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
    else
        send_msg "$TXT" "$KB"
    fi
}

render_voucher_backup() {
    MODE="$1"
    MSG_ID="$2"
    pgrep -f "nodogsplash" > /dev/null 2>&1 && S_NDS="🟢" || S_NDS="🔴"
    pgrep -f "server.py" > /dev/null 2>&1 && S_WEB="🟢" || S_WEB="🔴"
    pgrep -f "bot.py" > /dev/null 2>&1 && S_BOT="🟢" || S_BOT="🔴"
    pgrep -f "nettrafficd" > /dev/null 2>&1 && S_NET="🟢" || S_NET="🔴"

    NDS_AUTH_CNT=0
    if command -v ndsctl > /dev/null 2>&1; then
        NDS_AUTH_CNT=$(ndsctl status 2>/dev/null | awk '/Authenticated clients:/ {print $3; exit}')
        [ -z "$NDS_AUTH_CNT" ] && NDS_AUTH_CNT=0
    fi
    VCH_STA=$(ip -4 neigh show dev br-voucher 2>/dev/null | grep -cvE 'FAILED|INCOMPLETE')
    RULE_TOTAL=$(grep -c '|' "$RULES_FILE" 2>/dev/null || echo 0)
    KNOWN_TOTAL=$(grep -c '|' "$KNOWN_MACS" 2>/dev/null || echo 0)

    TXT="🎫 <b>VOUCHER SERVER &amp; BACKUP</b>

<b>Hotspot Stack:</b>
• Nodogsplash: $S_NDS | Web (:8088): $S_WEB
• Voucher Bot: $S_BOT | NetTraffic: $S_NET

<b>Statistik Mini-Server:</b>
• Client Voucher: <b>${VCH_STA}</b> terhubung (<b>${NDS_AUTH_CNT}</b> Auth)
• Active Firewall Rules: <b>${RULE_TOTAL}</b> perangkat
• Known LAN Devices: <b>${KNOWN_TOTAL}</b> MAC"

    KB='{"inline_keyboard":[[{"text":"🎫 Tunnel Voucher (:8088)","callback_data":"tun_voucher"},{"text":"🔄 Restart Hotspot","callback_data":"vb_restart_hotspot"}],[{"text":"💾 Send Backup (.tar.gz)","callback_data":"vb_backup"},{"text":"📋 Active Rules","callback_data":"vb_rules"}],[{"text":"🧹 Reset Known MACs","callback_data":"vb_reset_macs"},{"text":"🔄 Refresh","callback_data":"vb_refresh"}]]}'

    if [ "$MODE" = "edit" ] && [ -n "$MSG_ID" ]; then
        edit_msg "$MSG_ID" "$TXT" "$KB" > /dev/null
    else
        send_msg "$TXT" "$KB"
    fi
}

# ==================== INISIALISASI BOOT ====================
apply_device_rules
[ ! -f "$OFFSET_FILE" ] && echo 0 > "$OFFSET_FILE"
case "$(cat "$OFFSET_FILE" 2>/dev/null)" in
    ''|*[!0-9]*) echo 0 > "$OFFSET_FILE" ;;
esac
api_call "deleteWebhook" > /dev/null
LAST_LAN_SCAN=0

# ==================== MAIN LOOP (FAST IPv4 LONG-POLLING) ====================
while true; do
    NOW_LOOP=$(date +%s)
    if [ $((NOW_LOOP - LAST_LAN_SCAN)) -ge 30 ]; then
        check_new_lan_clients
        LAST_LAN_SCAN=$NOW_LOOP
    fi

    if [ -f "$TUNNEL_STATE" ] && grep -q '^ACTIVE|' "$TUNNEL_STATE" 2>/dev/null; then
        T_START=$(cut -d'|' -f2 "$TUNNEL_STATE")
        T_PID=$(cut -d'|' -f3 "$TUNNEL_STATE")
        NOW=$(date +%s)
        if ! kill -0 "$T_PID" 2>/dev/null; then
            stop_tunnel
        elif [ $((NOW - T_START)) -ge "$TUNNEL_TIMEOUT" ]; then
            stop_tunnel
            send_msg "⏱️ <b>TUNNEL SESSION EXPIRED</b>

Session ditutup otomatis setelah 30m (TTL limit)."
        fi
    fi

    OFFSET=$(cat "$OFFSET_FILE" 2>/dev/null || echo 0)
    DATA=$(curl -4 -s --connect-timeout 4 --max-time 28 "https://api.telegram.org/bot$TOKEN/getUpdates?offset=$OFFSET&timeout=25&allowed_updates=%5B%22message%22%2C%22callback_query%22%5D")

    if [ -z "$DATA" ]; then
        sleep 1
        continue
    fi

    echo "$DATA" | jq -c '.result[]?' 2>/dev/null | while read -r ITEM; do
        UPD_ID=""
        CB_ID=""
        SENDER=""
        MSG_ID=""
        CB_DATA=""
        CMD=""
        eval "$(echo "$ITEM" | jq -r '@sh "UPD_ID=\(.update_id // "") CB_ID=\(.callback_query.id // "") SENDER=\(.callback_query.message.chat.id // .message.chat.id // "") MSG_ID=\(.callback_query.message.message_id // .message.message_id // "") CB_DATA=\(.callback_query.data // "") CMD=\(.message.text // "")"' 2>/dev/null)"
        [ -n "$UPD_ID" ] && echo $((UPD_ID + 1)) > "$OFFSET_FILE"

        if [ -n "$CB_ID" ]; then
            [ "$SENDER" != "$CHAT_ID" ] && continue

            ACT=$(echo "$CB_DATA" | cut -d'|' -f1)
            ARG=$(echo "$CB_DATA" | cut -d'|' -f2)
            ARG2=$(echo "$CB_DATA" | cut -d'|' -f3)

            case "$ACT" in
                tun_luci)
                    answer_cb "$CB_ID" "Launching LuCI tunnel..."
                    start_tunnel "80" "LuCI Admin (:80)" &
                    ;;
                tun_voucher)
                    answer_cb "$CB_ID" "Launching Voucher tunnel..."
                    start_tunnel "8088" "Voucher Panel (:8088)" &
                    ;;
                tun_extend)
                    if [ -f "$TUNNEL_STATE" ] && grep -q '^ACTIVE|' "$TUNNEL_STATE" 2>/dev/null; then
                        T_PID=$(cut -d'|' -f3 "$TUNNEL_STATE")
                        T_PORT=$(cut -d'|' -f4 "$TUNNEL_STATE")
                        T_NAME=$(cut -d'|' -f5 "$TUNNEL_STATE")
                        T_LINK=$(cut -d'|' -f6 "$TUNNEL_STATE")
                        echo "ACTIVE|$(date +%s)|$T_PID|$T_PORT|$T_NAME|$T_LINK" > "$TUNNEL_STATE"
                        answer_cb "$CB_ID" "⏱️ TTL diperpanjang +30 menit"
                    else
                        answer_cb "$CB_ID" "⚠️ Tidak ada tunnel aktif"
                    fi
                    ;;
                tun_stop)
                    answer_cb "$CB_ID" "Terminating tunnel..."
                    stop_tunnel
                    edit_msg "$MSG_ID" "🛑 <b>TUNNEL TERMINATED</b>

Session remote tunnel ditutup." > /dev/null &
                    ;;
                dev_list)
                    answer_cb "$CB_ID" "Scanning clients..."
                    render_device_list "edit" "$MSG_ID" &
                    ;;
                dev_clear_rules)
                    answer_cb "$CB_ID" "🧹 Semua rule dihapus"
                    : > "$RULES_FILE"
                    apply_device_rules
                    render_device_list "edit" "$MSG_ID" &
                    ;;
                dev_info)
                    answer_cb "$CB_ID" "Loading telemetry..."
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_ping)
                    answer_cb "$CB_ID" "Running ICMP ping..."
                    render_device_detail "$MSG_ID" "$ARG" "1" &
                    ;;
                dev_kick)
                    answer_cb "$CB_ID" "👢 Deauthenticating $ARG..."
                    (
                        for WIF in $(iw dev 2>/dev/null | awk '/Interface / {iface=$2} /type AP/ {print iface}'); do
                            ubus call "hostapd.$WIF" del_client "{\"addr\":\"$ARG\",\"reason\":5,\"deauth\":true,\"ban_time\":3000}" > /dev/null 2>&1
                        done
                        sleep 1
                        render_device_detail "$MSG_ID" "$ARG" "0"
                    ) &
                    ;;
                dev_blk)
                    answer_cb "$CB_ID" "🚫 WAN blocked: $ARG"
                    set_device_rule "BLOCK" "$ARG" "" ""
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_unblk)
                    answer_cb "$CB_ID" "✅ WAN unblocked: $ARG"
                    set_device_rule "NONE" "$ARG" "" ""
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_lim_menu)
                    answer_cb "$CB_ID" "Pilih limit bandwidth..."
                    render_limit_menu "$MSG_ID" "$ARG" &
                    ;;
                dev_limset)
                    set_device_rule "LIMIT" "$ARG" "" "$ARG2"
                    LBL=$(format_kbps "$ARG2")
                    answer_cb "$CB_ID" "🐢 Limit $LBL aktif"
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_lim_cust)
                    echo "${ARG}|${ARG2:-$MSG_ID}|$(date +%s)" > "$AWAIT_LIMIT"
                    answer_cb "$CB_ID" "Ketik kecepatan (Mbps)..."
                    render_limit_custom_prompt "$MSG_ID" "$ARG" &
                    ;;
                dev_lim_cancel)
                    rm -f "$AWAIT_LIMIT"
                    answer_cb "$CB_ID" "Dibatalkan"
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_unlim)
                    answer_cb "$CB_ID" "🚀 Speed restored: $ARG"
                    set_device_rule "NONE" "$ARG" "" ""
                    render_device_detail "$MSG_ID" "$ARG" "0" &
                    ;;
                dev_ndsa)
                    answer_cb "$CB_ID" "🎫 Authorizing voucher..."
                    (
                        ndsctl auth "$ARG" > /dev/null 2>&1
                        C_IP=$(awk -v m="$ARG" 'tolower($2)==tolower(m) {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
                        [ -n "$C_IP" ] && ndsctl auth "$C_IP" > /dev/null 2>&1
                        render_device_detail "$MSG_ID" "$ARG" "0"
                    ) &
                    ;;
                dev_ndsd)
                    answer_cb "$CB_ID" "🔒 Deauthorizing voucher..."
                    (
                        ndsctl deauth "$ARG" > /dev/null 2>&1
                        C_IP=$(awk -v m="$ARG" 'tolower($2)==tolower(m) {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
                        [ -n "$C_IP" ] && ndsctl deauth "$C_IP" > /dev/null 2>&1
                        render_device_detail "$MSG_ID" "$ARG" "0"
                    ) &
                    ;;
                traffic_refresh)
                    answer_cb "$CB_ID" "📊 Refreshing traffic..."
                    render_traffic "edit" "$MSG_ID" &
                    ;;
                sys_check_rerun)
                    answer_cb "$CB_ID" "🩺 Running auto-repair & check..."
                    (
                        REPORT=$(sh "$SYSHEALTH")
                        KB='{"inline_keyboard":[[{"text":"🔄 Run Check Again","callback_data":"sys_check_rerun"},{"text":"🔁 Restart Services","callback_data":"sys_restart_all"}]]}'
                        edit_msg "$MSG_ID" "$REPORT" "$KB" > /dev/null
                    ) &
                    ;;
                sys_restart_all)
                    answer_cb "$CB_ID" "🔁 Restarting core services..."
                    (
                        for svc in smartdns dnsmasq mwan3 nodogsplash voucher_web voucher_bot nettraffic; do
                            [ -x "/etc/init.d/$svc" ] && "/etc/init.d/$svc" restart > /dev/null 2>&1
                        done
                        sleep 2
                        REPORT=$(sh "$SYSHEALTH")
                        KB='{"inline_keyboard":[[{"text":"🔄 Run Check Again","callback_data":"sys_check_rerun"},{"text":"🔁 Restart Services","callback_data":"sys_restart_all"}]]}'
                        edit_msg "$MSG_ID" "$REPORT" "$KB" > /dev/null
                    ) &
                    ;;
                host_refresh)
                    answer_cb "$CB_ID" "Refreshing..."
                    render_host_status "edit" "$MSG_ID" &
                    ;;
                host_ram_flush)
                    answer_cb "$CB_ID" "🧹 Flushing RAM & Swap..."
                    (
                        sync && echo 3 > /proc/sys/vm/drop_caches 2>/dev/null
                        [ -w /proc/sys/vm/compact_memory ] && echo 1 > /proc/sys/vm/compact_memory 2>/dev/null
                        render_host_status "edit" "$MSG_ID"
                    ) &
                    ;;
                host_wifi_restart)
                    BUSY_TS=$(cat "$RUN_DIR/wifi_busy" 2>/dev/null)
                    case "$BUSY_TS" in ''|*[!0-9]*) BUSY_TS=0 ;; esac
                    NOW_TS=$(date +%s)
                    if [ "$BUSY_TS" -gt 0 ] && [ "$NOW_TS" -ge "$BUSY_TS" ] && [ $((NOW_TS - BUSY_TS)) -le 60 ]; then
                        answer_cb "$CB_ID" "⏳ Reload Wi-Fi sedang berjalan..."
                    else
                        echo "$NOW_TS" > "$RUN_DIR/wifi_busy"
                        answer_cb "$CB_ID" "📡 Reload Wi-Fi (mode aman)..."
                        (
                            wifi reload > /dev/null 2>&1
                            sleep 6
                            DEAD_R=$(ubus call network.wireless status 2>/dev/null | jq -r 'to_entries[] | select(.value.disabled == false and .value.autostart == true and .value.up == false) | .key')
                            for R in $DEAD_R; do
                                wifi up "$R" > /dev/null 2>&1
                                sleep 4
                            done
                            rm -f "$RUN_DIR/wifi_busy"
                            render_host_status "edit" "$MSG_ID"
                        ) &
                    fi
                    ;;
                host_ntp_sync)
                    answer_cb "$CB_ID" "🕒 Syncing NTP clock..."
                    (
                        ntpd -q -n -p 0.id.pool.ntp.org > /dev/null 2>&1
                        render_host_status "edit" "$MSG_ID"
                    ) &
                    ;;
                host_reboot_ask)
                    answer_cb "$CB_ID" "⚠️ Konfirmasi reboot"
                    KB='{"inline_keyboard":[[{"text":"✅ Ya, Reboot Sekarang","callback_data":"host_reboot_now"},{"text":"❌ Batal","callback_data":"host_refresh"}]]}'
                    edit_msg "$MSG_ID" "⚠️ <b>KONFIRMASI REBOOT ROUTER</b>

Router <b>ZTE E8820S</b> akan restart penuh (±60 detik). Lanjutkan?" "$KB" > /dev/null &
                    ;;
                host_reboot_now)
                    answer_cb "$CB_ID" "♻️ Rebooting router..."
                    edit_msg "$MSG_ID" "♻️ <b>ROUTER REBOOTING...</b>

Tunggu ±60 detik hingga bot kembali online." > /dev/null
                    sync && reboot &
                    ;;
                dns_flush)
                    answer_cb "$CB_ID" "🔄 Reloading DNS & SmartDNS..."
                    (
                        killall -HUP dnsmasq 2>/dev/null
                        /etc/init.d/smartdns restart > /dev/null 2>&1
                        sleep 1
                        render_wan_dns "edit" "$MSG_ID"
                    ) &
                    ;;
                wan_mwan_restart)
                    answer_cb "$CB_ID" "🔀 Restarting mwan3..."
                    (
                        /etc/init.d/mwan3 restart > /dev/null 2>&1
                        sleep 2
                        render_wan_dns "edit" "$MSG_ID"
                    ) &
                    ;;
                wan_dhcp_renew)
                    answer_cb "$CB_ID" "🔄 Renewing DHCP WAN..."
                    (
                        for WIFACE in wan wan1 wan2 wan3 wan4 wanusb wwan wwan2; do
                            ubus call "network.interface.$WIFACE" renew > /dev/null 2>&1
                        done
                        sleep 2
                        render_wan_dns "edit" "$MSG_ID"
                    ) &
                    ;;
                wan_refresh)
                    answer_cb "$CB_ID" "Refreshing WAN & DNS..."
                    render_wan_dns "edit" "$MSG_ID" &
                    ;;
                vb_refresh)
                    answer_cb "$CB_ID" "Refreshing..."
                    render_voucher_backup "edit" "$MSG_ID" &
                    ;;
                vb_restart_hotspot)
                    answer_cb "$CB_ID" "🔄 Restarting Hotspot Stack..."
                    (
                        for svc in nodogsplash voucher_web voucher_bot; do
                            [ -x "/etc/init.d/$svc" ] && "/etc/init.d/$svc" restart > /dev/null 2>&1
                        done
                        sleep 2
                        render_voucher_backup "edit" "$MSG_ID"
                    ) &
                    ;;
                vb_backup)
                    answer_cb "$CB_ID" "💾 Mengemas & mengirim backup..."
                    send_backup_archive &
                    ;;
                vb_rules)
                    answer_cb "$CB_ID" "Loading active rules..."
                    (
                        if [ -s "$RULES_FILE" ]; then
                            RLIST=$(awk -F'|' '{print "• <b>"$1"</b>: <code>"$2"</code> (" ($4!=""?$4" KB/s":"DROP") ")"}' "$RULES_FILE")
                        else
                            RLIST="• Tidak ada aturan blokir/limit aktif."
                        fi
                        KB='{"inline_keyboard":[[{"text":"🧹 Reset Semua Rule","callback_data":"dev_clear_rules"},{"text":"⬅️ Kembali","callback_data":"vb_refresh"}]]}'
                        edit_msg "$MSG_ID" "📋 <b>ACTIVE FIREWALL RULES</b>

$RLIST" "$KB" > /dev/null
                    ) &
                    ;;
                vb_reset_macs)
                    answer_cb "$CB_ID" "🧹 Known MACs cache di-reset"
                    (
                        : > "$KNOWN_MACS"
                        awk '$3 ~ /^192\.168\.11\./ {print tolower($2)"|"$3"|"$4"|SEED"}' /tmp/dhcp.leases 2>/dev/null >> "$KNOWN_MACS"
                        render_voucher_backup "edit" "$MSG_ID"
                    ) &
                    ;;
            esac
            continue
        fi

        [ "$SENDER" != "$CHAT_ID" ] && continue

        # Cek apakah sedang menunggu input angka Custom Limit
        if [ -f "$AWAIT_LIMIT" ]; then
            case "$CMD" in
                /*|*REMOTE*|*STOP*|*SYSTEM*|*ACTIVE*|*HOST*|*WAN*|*VOUCHER*)
                    rm -f "$AWAIT_LIMIT"
                    ;;
                *)
                    IFS='|' read -r A_MAC A_MSG_ID A_TS < "$AWAIT_LIMIT"
                    NOW_TS=$(date +%s)
                    if [ -n "$A_MAC" ] && [ $((NOW_TS - ${A_TS:-0})) -le 180 ]; then
                        KBPS=$(parse_speed_to_kbps "$CMD")
                        if [ -n "$KBPS" ]; then
                            rm -f "$AWAIT_LIMIT"
                            set_device_rule "LIMIT" "$A_MAC" "" "$KBPS"
                            LBL=$(format_kbps "$KBPS")
                            [ -n "$A_MSG_ID" ] && render_device_detail "$A_MSG_ID" "$A_MAC" "0" &
                            send_msg "✅ <b>CUSTOM LIMIT APPLIED</b>

<b>Target:</b> <code>$A_MAC</code>
<b>Speed Cap:</b> <b>$LBL</b>" &
                            continue
                        else
                            send_msg "⚠️ <b>FORMAT TIDAK VALID</b>

Ketik angka kecepatan dalam <b>Mbps</b> (contoh: <code>0.5</code>, <code>1.5</code>, <code>3</code>, atau <code>512k</code>)." &
                            continue
                        fi
                    else
                        rm -f "$AWAIT_LIMIT"
                    fi
                    ;;
            esac
        fi

        case "$CMD" in
            */start*)
                send_msg "🤖 <b>ZTE E8820S MINI-SERVER CONTROLLER</b>

<b>Daemon:</b> Active (Fast IPv4 Long-Polling)
<b>Auto-Heal:</b> 10-in-1 Repair + 5m Watchdog + WAN/LAN Hooks
<b>Base Dir:</b> <code>/etc/telebot</code>" &
                ;;
            *REMOTE*LUCI* | */luci*)
                start_tunnel "80" "LuCI Admin (:80)" &
                ;;
            *REMOTE*VOUCHER* | */voucher*)
                start_tunnel "8088" "Voucher Panel (:8088)" &
                ;;
            *REMOTE*ACCESS* | */remote*)
                if [ -f "$TUNNEL_STATE" ] && grep -q '^ACTIVE|' "$TUNNEL_STATE" 2>/dev/null; then
                    T_NAME=$(cut -d'|' -f5 "$TUNNEL_STATE")
                    T_LINK=$(cut -d'|' -f6 "$TUNNEL_STATE")
                    INLINE=$(jq -nc --arg lbl "🌐 Open $T_NAME" --arg url "$T_LINK" '{inline_keyboard:[[{"text":$lbl,"url":$url}],[{"text":"⏱️ +30m TTL","callback_data":"tun_extend"},{"text":"🛑 Stop","callback_data":"tun_stop"}],[{"text":"🖥️ Switch LuCI (:80)","callback_data":"tun_luci"},{"text":"🎫 Switch Voucher (:8088)","callback_data":"tun_voucher"}]]}')
                    send_msg "🟢 <b>TUNNEL SESSION ACTIVE</b>

<b>Target:</b> $T_NAME
<b>Endpoint:</b> <a href=\"$T_LINK\">$T_LINK</a>" "$INLINE" &
                else
                    INLINE='{"inline_keyboard":[[{"text":"🖥️ LuCI Admin (:80)","callback_data":"tun_luci"}],[{"text":"🎫 Voucher Panel (:8088)","callback_data":"tun_voucher"}]]}'
                    send_msg "⚡ <b>REMOTE TUNNEL GATEWAY</b>

Pilih target service lokal:" "$INLINE" &
                fi
                ;;
            *STOP*TUNNEL* | */stop*)
                (
                    stop_tunnel
                    sync && echo 3 > /proc/sys/vm/drop_caches 2>/dev/null
                    RAM_AVAIL=$(awk '/MemAvailable/ {printf "%.1f MB", $2/1024}' /proc/meminfo)
                    send_msg "🛑 <b>TUNNEL TERMINATED</b>

<b>Session:</b> Closed
<b>Memory Free:</b> $RAM_AVAIL"
                ) &
                ;;
            *SYSTEM*CHECK* | *CHECK*CLEAN* | */clean*)
                (
                    REPORT=$(sh "$SYSHEALTH")
                    KB='{"inline_keyboard":[[{"text":"🔄 Run Check Again","callback_data":"sys_check_rerun"},{"text":"🔁 Restart Services","callback_data":"sys_restart_all"}]]}'
                    send_msg "$REPORT" "$KB"
                ) &
                ;;
            *TRAFFIC* | */traffic*)
                render_traffic "new" "" &
                ;;
            *ACTIVE*CLIENTS* | *CONNECTED*DEVICES* | */devices*)
                render_device_list "new" "" &
                ;;
            *HOST*STATUS* | *STATUS*ROUTER* | */status*)
                render_host_status "new" "" &
                ;;
            *WAN*DNS* | */wan*)
                render_wan_dns "new" "" &
                ;;
            *VOUCHER*BACKUP* | */backup*)
                render_voucher_backup "new" "" &
                ;;
        esac
    done
done
