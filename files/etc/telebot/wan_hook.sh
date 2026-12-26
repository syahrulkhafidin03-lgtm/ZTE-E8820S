#!/bin/sh
# Hotplug Hook: WAN Link & MWAN3 Failover Alert (0 RAM Overhead)
. /etc/telebot/config.env

case "$INTERFACE" in
    wan|wan1|wan2|wan3|wan4|wanusb|wwan|wwan2) ;;
    *) exit 0 ;;
esac

case "$ACTION" in
    ifup|connected|ifupdate) EVENT="UP" ;;
    ifdown|disconnected)    EVENT="DOWN" ;;
    *) exit 0 ;;
esac

mkdir -p "$RUN_DIR"
STATE_FILE="$RUN_DIR/wan_state_${INTERFACE}"
NOW=$(date +%s)

(
    if [ "$EVENT" = "UP" ]; then
        sleep 1
        DEV="${DEVICE:-$(uci -q get network.${INTERFACE}.device)}"
        [ -z "$DEV" ] && DEV="$INTERFACE"
        NEW_IP=$(ip -4 addr show dev "$DEV" 2>/dev/null | awk '/inet / {print $2; exit}')
        [ -z "$NEW_IP" ] && exit 0
        GW_IP=$(ip route show default dev "$DEV" 2>/dev/null | awk '{print $3; exit}')

        if [ -f "$STATE_FILE" ]; then
            IFS='|' read -r PREV_ST PREV_IP PREV_TS < "$STATE_FILE"
            if [ "$PREV_ST" = "UP" ] && [ "$PREV_IP" = "$NEW_IP" ]; then
                exit 0
            fi
        fi
        echo "UP|${NEW_IP}|${NOW}" > "$STATE_FILE"

        DEF_ROUTE=$(ip route show default 2>/dev/null | head -n 1 | awk '{print $5 " via " $3}')
        MWAN_ONLINE=$(mwan3 interfaces 2>/dev/null | awk '/is online/ {printf "%s ", $2}')
        [ -n "$MWAN_ONLINE" ] && MWAN_LINE="
<b>MWAN3 Online:</b> <code>${MWAN_ONLINE% }</code>" || MWAN_LINE=""

        TXT="🟢 <b>WAN LINK UP / CONNECTED</b>

<b>Interface:</b> <code>$INTERFACE</code> ($DEV)
<b>IP Baru:</b> <code>$NEW_IP</code>
<b>Gateway:</b> <code>${GW_IP:-N/A}</code>
<b>Rute Utama:</b> <code>${DEF_ROUTE:-N/A}</code>${MWAN_LINE}"

        curl -4 -s --connect-timeout 4 --max-time 10 "https://api.telegram.org/bot$TOKEN/sendMessage" \
            --data-urlencode "chat_id=$CHAT_ID" \
            --data-urlencode "text=$TXT" \
            --data-urlencode "parse_mode=HTML" \
            --data-urlencode "reply_markup=$MAIN_KB" > /dev/null 2>&1
    else
        if [ -f "$STATE_FILE" ]; then
            IFS='|' read -r PREV_ST PREV_IP PREV_TS < "$STATE_FILE"
            if [ "$PREV_ST" = "DOWN" ] && [ $((NOW - ${PREV_TS:-0})) -lt 20 ]; then
                exit 0
            fi
        fi
        echo "DOWN||${NOW}" > "$STATE_FILE"

        sleep 2
        DEV="${DEVICE:-$(uci -q get network.${INTERFACE}.device)}"
        DEF_ROUTE=$(ip route show default 2>/dev/null | head -n 1 | awk '{print $5 " via " $3}')
        MWAN_ONLINE=$(mwan3 interfaces 2>/dev/null | awk '/is online/ {printf "%s ", $2}')
        [ -n "$MWAN_ONLINE" ] && MWAN_LINE="
<b>MWAN3 Online:</b> <code>${MWAN_ONLINE% }</code>" || MWAN_LINE="
<b>MWAN3 Online:</b> <code>None</code>"

        TXT="⚠️ <b>WAN LINK DOWN / FAILOVER</b>

<b>Interface:</b> <code>$INTERFACE</code> (${DEV:-N/A})
<b>Status:</b> DISCONNECTED
<b>Rute Aktif:</b> <code>${DEF_ROUTE:-No default route}</code>${MWAN_LINE}"

        curl -4 -s --connect-timeout 4 --max-time 10 "https://api.telegram.org/bot$TOKEN/sendMessage" \
            --data-urlencode "chat_id=$CHAT_ID" \
            --data-urlencode "text=$TXT" \
            --data-urlencode "parse_mode=HTML" \
            --data-urlencode "reply_markup=$MAIN_KB" > /dev/null 2>&1
    fi
) &
