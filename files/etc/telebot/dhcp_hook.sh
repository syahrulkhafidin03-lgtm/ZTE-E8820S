#!/bin/sh
# DHCP Hotplug Hook: Alert Perangkat Baru br-lan & Re-sync IP Rule NFTables
. /etc/telebot/config.env

case "$ACTION" in
    add|old) ;;
    *) exit 0 ;;
esac

MAC=$(echo "$MACADDR" | tr 'A-Z' 'a-z')
[ -z "$MAC" ] || [ "$MAC" = "00:00:00:00:00:00" ] && exit 0

# Jika MAC ada di rules.conf, pastikan IP terbaru langsung tersinkron ke nftables
if grep -qi "|${MAC}|" "$RULES_FILE" 2>/dev/null; then
    nft delete table inet telebot_ctrl 2>/dev/null
    nft add table inet telebot_ctrl 2>/dev/null
    nft add chain inet telebot_ctrl forward '{ type filter hook forward priority -10; policy accept; }' 2>/dev/null
    while IFS='|' read -r ACT R_MAC R_IP KBPS; do
        [ -z "$R_MAC" ] && continue
        CUR_IP=$(awk -v m="$R_MAC" 'tolower($2)==tolower(m) {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
        [ -z "$CUR_IP" ] && CUR_IP="$R_IP"
        if [ "$ACT" = "BLOCK" ]; then
            nft add rule inet telebot_ctrl forward ether saddr "$R_MAC" drop 2>/dev/null
            [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" drop 2>/dev/null
        elif [ "$ACT" = "LIMIT" ]; then
            [ -z "$KBPS" ] && KBPS=250
            BURST=$((KBPS * 2))
            [ "$BURST" -lt 32 ] && BURST=32
            nft add rule inet telebot_ctrl forward ether saddr "$R_MAC" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
            [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
        fi
    done < "$RULES_FILE"
fi

# Alert perangkat baru khusus zona br-lan (abaikan br-voucher 10.50.0.*)
case "$IPADDR" in
    192.168.11.*) ;;
    *) exit 0 ;;
esac

touch "$KNOWN_MACS" 2>/dev/null || exit 0
if grep -qi "^${MAC}|" "$KNOWN_MACS" 2>/dev/null; then
    _newf="$KNOWN_MACS.tmp.$$"
    awk -F'|' -v m="$MAC" -v ip="$IPADDR" 'tolower($1)==tolower(m) {$2=ip} {print}' "$KNOWN_MACS" > "$_newf" 2>/dev/null && mv -f "$_newf" "$KNOWN_MACS"
    exit 0
fi

HOST="$HOSTNAME"
if [ -z "$HOST" ] || [ "$HOST" = "*" ] || [ "$HOST" = "-" ]; then
    HOST=$(awk -v m="$MAC" 'tolower($2)==m {print $4; exit}' /tmp/dhcp.leases 2>/dev/null)
fi
[ -z "$HOST" ] || [ "$HOST" = "*" ] && HOST="Client-${IPADDR##*.}"

echo "${MAC}|${IPADDR}|${HOST}|$(date +%Y-%m-%d_%H:%M:%S)" >> "$KNOWN_MACS"

SECOND_CHAR=$(echo "$MAC" | cut -c2)
case "$SECOND_CHAR" in
    2|6|a|e) MAC_TYPE="Random MAC" ;;
    *) MAC_TYPE="Hardware MAC" ;;
esac

BAND_INFO="Wired / LAN"
for WIF in $(iw dev 2>/dev/null | awk '/Interface / {iface=$2} /type AP/ {print iface}'); do
    MASTER=$(basename "$(readlink -f "/sys/class/net/$WIF/master" 2>/dev/null)" 2>/dev/null)
    [ "$MASTER" != "br-lan" ] && continue
    STA_OUT=$(iw dev "$WIF" station get "$MAC" 2>/dev/null)
    if [ -n "$STA_OUT" ]; then
        case "$WIF" in phy0*) B_LBL="2.4G LAN" ;; phy1*) B_LBL="5G LAN" ;; *) B_LBL="WiFi LAN" ;; esac
        SIG=$(echo "$STA_OUT" | awk '/signal avg:/ {print $3" dBm"}')
        BAND_INFO="$B_LBL (${SIG:-N/A})"
        break
    fi
done

TXT="🆕 <b>PERANGKAT BARU DI WI-FI / LAN</b>

<b>Host:</b> $HOST
<b>IPv4:</b> <code>$IPADDR</code>
<b>MAC:</b> <code>$MAC</code> ($MAC_TYPE)
<b>Koneksi:</b> $BAND_INFO"

KB='{"inline_keyboard":[[{"text":"🚫 Block","callback_data":"dev_blk|'"$MAC"'"},{"text":"🐢 Limit","callback_data":"dev_lim_menu|'"$MAC"'"}],[{"text":"🔍 Detail Telemetry","callback_data":"dev_info|'"$MAC"'"}]]}'

curl -4 -s --connect-timeout 4 --max-time 10 "https://api.telegram.org/bot$TOKEN/sendMessage" \
    --data-urlencode "chat_id=$CHAT_ID" \
    --data-urlencode "text=$TXT" \
    --data-urlencode "parse_mode=HTML" \
    --data-urlencode "reply_markup=$KB" > /dev/null 2>&1 &
