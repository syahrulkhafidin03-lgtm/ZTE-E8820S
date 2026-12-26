#!/bin/sh
# 10-in-1 Active System Diagnostic, Auto-Repair & Kernel Optimization (ZTE E8820S)
. /etc/telebot/config.env
mkdir -p "$RUN_DIR"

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

# [01] Deep RAM Compaction & Safe Swap Guard
RAM_BEFORE=$(awk '/MemAvailable/ {print int($2)}' /proc/meminfo)
case "$RAM_BEFORE" in ''|*[!0-9]*) RAM_BEFORE=0 ;; esac
sync
echo 3 > /proc/sys/vm/drop_caches 2>/dev/null
[ -w /proc/sys/vm/compact_memory ] && echo 1 > /proc/sys/vm/compact_memory 2>/dev/null
SWAP_USED_KB=$(awk '/SwapTotal/ {t=$2} /SwapFree/ {f=$2} END {d=t-f; if(d<0) d=0; print int(d)}' /proc/meminfo)
case "$SWAP_USED_KB" in ''|*[!0-9]*) SWAP_USED_KB=0 ;; esac
# Siklus swapoff/swapon DIHAPUS: swapfile di USB berisiko korup saat siklus; swap tidak pernah terpakai.
sleep 1
RAM_AFTER=$(awk '/MemAvailable/ {print int($2)}' /proc/meminfo)
case "$RAM_AFTER" in ''|*[!0-9]*) RAM_AFTER=0 ;; esac
RAM_TOTAL=$(awk '/MemTotal/ {printf "%.1f", $2/1024}' /proc/meminfo)
RAM_FREE_MB=$(awk -v a="$RAM_AFTER" 'BEGIN {printf "%.1f", a/1024}')
RAM_DIFF_MB=$(awk -v b="$RAM_BEFORE" -v a="$RAM_AFTER" 'BEGIN {d=(a-b)/1024; if(d<0) d=0; printf "%.1f", d}')

# [02] Conntrack Timeout Tuning & Firewall Rules IP Sync
CT_CUR=$(cat /proc/sys/net/netfilter/nf_conntrack_count 2>/dev/null || echo 0)
CT_MAX=$(cat /proc/sys/net/netfilter/nf_conntrack_max 2>/dev/null || echo 16384)
[ -w /proc/sys/net/netfilter/nf_conntrack_tcp_timeout_established ] && echo 3600 > /proc/sys/net/netfilter/nf_conntrack_tcp_timeout_established 2>/dev/null
[ -w /proc/sys/net/netfilter/nf_conntrack_tcp_timeout_time_wait ] && echo 30 > /proc/sys/net/netfilter/nf_conntrack_tcp_timeout_time_wait 2>/dev/null
[ -w /proc/sys/net/netfilter/nf_conntrack_udp_timeout ] && echo 30 > /proc/sys/net/netfilter/nf_conntrack_udp_timeout 2>/dev/null
[ -w /proc/sys/net/netfilter/nf_conntrack_udp_timeout_stream ] && echo 120 > /proc/sys/net/netfilter/nf_conntrack_udp_timeout_stream 2>/dev/null
[ -w /proc/sys/net/netfilter/nf_conntrack_generic_timeout ] && echo 120 > /proc/sys/net/netfilter/nf_conntrack_generic_timeout 2>/dev/null

# Re-sync nftables telebot_ctrl IP bindings
nft delete table inet telebot_ctrl 2>/dev/null
nft add table inet telebot_ctrl 2>/dev/null
nft add chain inet telebot_ctrl forward '{ type filter hook forward priority -10; policy accept; }' 2>/dev/null
RULE_CNT=0
while IFS='|' read -r ACT MAC IP KBPS; do
    [ -z "$MAC" ] && continue
    CUR_IP=$(awk -v m="$MAC" 'tolower($2)==tolower(m) {print $3; exit}' /tmp/dhcp.leases 2>/dev/null)
    [ -z "$CUR_IP" ] && CUR_IP=$(ip -4 neigh show | awk -v m="$MAC" 'tolower($5)==tolower(m) {print $1; exit}')
    [ -z "$CUR_IP" ] && CUR_IP="$IP"
    if [ "$ACT" = "BLOCK" ]; then
        nft add rule inet telebot_ctrl forward ether saddr "$MAC" drop 2>/dev/null
        [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" drop 2>/dev/null
        RULE_CNT=$((RULE_CNT + 1))
    elif [ "$ACT" = "LIMIT" ]; then
        [ -z "$KBPS" ] && KBPS=250
        BURST=$((KBPS * 2))
        [ "$BURST" -lt 32 ] && BURST=32
        nft add rule inet telebot_ctrl forward ether saddr "$MAC" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
        [ -n "$CUR_IP" ] && nft add rule inet telebot_ctrl forward ip daddr "$CUR_IP" limit rate over "$KBPS" kbytes/second burst "$BURST" kbytes drop 2>/dev/null
        RULE_CNT=$((RULE_CNT + 1))
    fi
done < "$RULES_FILE"

# [03] Deep Temp, APK Cache & Oversized Log Purge
CLEAN_CNT=0
for f in /tmp/*.log.old /tmp/*.tmp /tmp/opkg-lists/* /var/cache/apk/*; do
    if [ -e "$f" ]; then
        rm -f "$f" 2>/dev/null
        CLEAN_CNT=$((CLEAN_CNT + 1))
    fi
done
for lg in /tmp/*.log; do
    if [ -f "$lg" ] && [ "$lg" != "/tmp/telebot/cf.log" ]; then
        SZ=$(wc -c < "$lg" 2>/dev/null || echo 0)
        if [ "$SZ" -gt 262144 ]; then
            : > "$lg"
            CLEAN_CNT=$((CLEAN_CNT + 1))
        fi
    fi
done

# [04] Kernel Ring Buffer (dmesg) Audit (Baseline-aware + detail baris baru)
DMESG_PAT="out of memory|oom-killer|WARNING: CPU:|BUG:|SIGSEGV|ecc error|tx timeout"
DMESG_MATCHES=$(dmesg 2>/dev/null | grep -iE "$DMESG_PAT")
if [ -n "$DMESG_MATCHES" ]; then
    DMESG_TOTAL=$(printf '%s\n' "$DMESG_MATCHES" | wc -l | tr -d ' ')
else
    DMESG_TOTAL=0
fi
DMESG_SEEN=$(cat "$RUN_DIR/dmesg_seen" 2>/dev/null)
case "$DMESG_SEEN" in ''|*[!0-9]*) DMESG_SEEN=0 ;; esac
[ "$DMESG_TOTAL" -lt "$DMESG_SEEN" ] && DMESG_SEEN=0
DMESG_NEW=$((DMESG_TOTAL - DMESG_SEEN))
echo "$DMESG_TOTAL" > "$RUN_DIR/dmesg_seen"
if [ "$DMESG_NEW" -gt 0 ]; then
    LAST_LINES=$(printf '%s\n' "$DMESG_MATCHES" | tail -n "$DMESG_NEW" | tail -n 3 | sed 's/^\[[^]]*\] *//' | cut -c1-65 | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g' | awk 'NR>1{printf " | "}{printf "%s",$0}')
    KERNEL_STAT="⚠️ ${DMESG_NEW} new (total ${DMESG_TOTAL})
  ↳ <code>${LAST_LINES}</code>"
else
    KERNEL_STAT="✅ Clean (${DMESG_TOTAL} historical)"
fi

# [05] Extroot /overlay Storage & RW Auto-Repair
OVL_INFO=$(df -h /overlay 2>/dev/null | awk 'NR==2 {print $3"/"$2", "$5}')
OVL_RO=$(mount | grep ' /overlay ' | grep -c '(ro')
if [ "$OVL_RO" -gt 0 ]; then
    mount -o remount,rw /overlay 2>/dev/null
fi
if touch /overlay/.rw_probe 2>/dev/null; then
    rm -f /overlay/.rw_probe 2>/dev/null
    [ "$OVL_RO" -gt 0 ] && NAND_STAT="🔄 Remounted RW ($OVL_INFO)" || NAND_STAT="✅ RW Healthy ($OVL_INFO)"
else
    NAND_STAT="❌ Read-Only / Write Fail ($OVL_INFO)"
fi

# [06] Core Daemon Watchdog & Auto-Recovery (Pipe-Free Check)
HEALED=""
DEAD_SVC=""
for svc in dnsmasq smartdns nodogsplash uhttpd voucher_web voucher_bot mwan3 nettraffic telebot; do
    if [ -x "/etc/init.d/$svc" ] && "/etc/init.d/$svc" enabled 2>/dev/null; then
        if ! is_svc_running "$svc"; then
            "/etc/init.d/$svc" restart > /dev/null 2>&1
            sleep 1
            if is_svc_running "$svc"; then
                HEALED="$HEALED $svc"
            else
                DEAD_SVC="$DEAD_SVC $svc"
            fi
        fi
    fi
done
if [ -n "$DEAD_SVC" ]; then
    SVC_STAT="❌ Failed:$DEAD_SVC"
elif [ -n "$HEALED" ]; then
    SVC_STAT="🔄 Auto-Healed:$HEALED"
else
    SVC_STAT="✅ All daemons verified"
fi

# [07] DNS & SmartDNS (:6053) Live Probe + Auto-Repair
DNS_OK=0
if grep -qi ':17A5 ' /proc/net/tcp /proc/net/tcp6 2>/dev/null; then
    nslookup_timed && DNS_OK=1
fi
if [ "$DNS_OK" -eq 1 ]; then
    killall -HUP dnsmasq 2>/dev/null
    DNS_STAT="✅ SmartDNS :6053 verified & reloaded"
else
    /etc/init.d/smartdns restart > /dev/null 2>&1
    /etc/init.d/dnsmasq restart > /dev/null 2>&1
    sleep 1
    if nslookup_timed; then
        DNS_STAT="🔄 Auto-Healed :6053 (verified)"
    else
        DNS_STAT="❌ DNS lookup failed"
    fi
fi

# Probe DoH upstream grup default - bila semua DoH mati, tambah fallback UDP plain sekali (marker)
DOH_OK=0
for _du in https://1.1.1.1/dns-query https://8.8.8.8/dns-query https://9.9.9.9/dns-query; do
    _dc=$(curl -4 -s -o /dev/null -w '%{http_code}' --connect-timeout 3 --max-time 6 "$_du" 2>/dev/null)
    case "$_dc" in
        200|400) DOH_OK=1; break ;;
    esac
done
if [ "$DOH_OK" = 0 ]; then
    if ! grep -q 'AUTO FALLBACK PLAIN UDP' /etc/smartdns/custom.conf 2>/dev/null; then
        printf '%s\n' '# --- AUTO FALLBACK PLAIN UDP (syshealth) ---' 'server 1.1.1.1' 'server 8.8.8.8' >> /etc/smartdns/custom.conf
        /etc/init.d/smartdns restart >/dev/null 2>&1
        DNS_STAT="$DNS_STAT | 🔄 DoH mati, fallback UDP ditambahkan"
    else
        DNS_STAT="$DNS_STAT | ⚠️ DoH mati (fallback UDP sudah ada)"
    fi
else
    DNS_STAT="$DNS_STAT | DoH OK"
fi

# [08] Multi-WAN Uplink Probe & Failover Auto-Recovery
DEF_LINE=$(ip route show default 2>/dev/null | head -n 1)
GW_IP=$(echo "$DEF_LINE" | awk '{print $3}')
WAN_DEV=$(echo "$DEF_LINE" | awk '{print $5}')
if [ -n "$GW_IP" ]; then
    PING_WAN=$(ping -c 2 -W 1 -q 1.1.1.1 2>/dev/null | awk -F'/' '/round-trip|rtt/ {printf "%.1f ms", $5}')
    if [ -n "$PING_WAN" ]; then
        WAN_STAT="✅ $WAN_DEV ($GW_IP) | RTT $PING_WAN"
    else
        /etc/init.d/mwan3 restart > /dev/null 2>&1
        sleep 2
        DEF_LINE=$(ip route show default 2>/dev/null | head -n 1)
        GW_IP=$(echo "$DEF_LINE" | awk '{print $3}')
        WAN_DEV=$(echo "$DEF_LINE" | awk '{print $5}')
        PING_WAN=$(ping -c 2 -W 1 -q 8.8.8.8 2>/dev/null | awk -F'/' '/round-trip|rtt/ {printf "%.1f ms", $5}')
        if [ -n "$PING_WAN" ]; then
            WAN_STAT="🔄 Failover → $WAN_DEV ($GW_IP) | $PING_WAN"
        else
            WAN_STAT="⚠️ $WAN_DEV ($GW_IP) | Packet loss"
        fi
    fi
else
    WAN_STAT="❌ No default route"
fi

# [09] Dual-Band WLAN Radios Health & Per-Radio Auto-Up (Lock-Aware)
WIFI_HEALED=0
WIFI_BUSY=0
BUSY_TS=$(cat "$RUN_DIR/wifi_busy" 2>/dev/null)
case "$BUSY_TS" in ''|*[!0-9]*) BUSY_TS=0 ;; esac
NOW_TS=$(date +%s)
if [ "$BUSY_TS" -gt 0 ] && [ "$NOW_TS" -ge "$BUSY_TS" ] && [ $((NOW_TS - BUSY_TS)) -le 60 ]; then
    WIFI_BUSY=1
else
    rm -f "$RUN_DIR/wifi_busy" 2>/dev/null
    DEAD_RADIOS=$(ubus call network.wireless status 2>/dev/null | jq -r 'to_entries[] | select(.value.disabled == false and .value.autostart == true and .value.up == false) | .key')
    if [ -n "$DEAD_RADIOS" ]; then
        WIFI_HEALED=1
        for R in $DEAD_RADIOS; do
            wifi up "$R" > /dev/null 2>&1
            sleep 3
        done
    fi
fi
AP_LIST=$(iw dev 2>/dev/null | awk '/Interface / {iface=$2} /type AP/ {print iface}')
if [ -n "$AP_LIST" ]; then
    AP_CNT=$(printf '%s\n' "$AP_LIST" | wc -l | tr -d ' ')
else
    AP_CNT=0
fi
CLI_2G=0
CLI_5G=0
for WIF in $AP_LIST; do
    CNT=$(iw dev "$WIF" station dump 2>/dev/null | grep -c '^Station ')
    case "$WIF" in
        phy0*) CLI_2G=$((CLI_2G + CNT)) ;;
        phy1*) CLI_5G=$((CLI_5G + CNT)) ;;
    esac
done
if [ "$WIFI_BUSY" -eq 1 ]; then
    WIFI_STAT="⏳ Reload in progress | 2.4G: ${CLI_2G} sta | 5G: ${CLI_5G} sta"
elif [ "$WIFI_HEALED" -eq 1 ]; then
    WIFI_STAT="🔄 Radio Restored | 2.4G: ${CLI_2G} sta | 5G: ${CLI_5G} sta"
else
    WIFI_STAT="✅ ${AP_CNT} AP UP | 2.4G: ${CLI_2G} sta | 5G: ${CLI_5G} sta"
fi

# Probe driver wedged via survey dump (timeout = firmware tidak responsif) lalu bounce radio terkait
_drv=""
for _ph in phy0 phy1; do
    _sf="/tmp/.syshealth-survey.$$"
    iw dev ${_ph}-ap0 survey dump > "$_sf" 2>/dev/null &
    _sp=$!
    _t=0
    while kill -0 "$_sp" 2>/dev/null && [ "$_t" -lt 8 ]; do
        sleep 1
        _t=$((_t + 1))
    done
    _wedged=0
    if kill -0 "$_sp" 2>/dev/null; then
        kill "$_sp" 2>/dev/null
        wait "$_sp" 2>/dev/null
        _wedged=1
    else
        wait "$_sp" 2>/dev/null
        grep -q '^Survey data' "$_sf" 2>/dev/null || _wedged=1
    fi
    rm -f "$_sf"
    if [ "$_wedged" = 1 ]; then
        _drv="${_drv} ${_ph}"
        ubus call network.wireless down "{\"radio\":\"radio${_ph#phy}\"}" >/dev/null 2>&1 || true
        sleep 2
        ubus call network.wireless up "{\"radio\":\"radio${_ph#phy}\"}" >/dev/null 2>&1 || true
        sleep 3
    fi
done
[ -n "$_drv" ] && WIFI_STAT="${WIFI_STAT} | ⚠️ Driver${_drv} wedged -> dibounce"

# [10] Kernel VM (Extroot-Tuned), NTP Clock & Load Verification
sysctl -w vm.vfs_cache_pressure=50 > /dev/null 2>&1
sysctl -w vm.min_free_kbytes=8192 > /dev/null 2>&1
sysctl -w vm.swappiness=10 > /dev/null 2>&1
sysctl -w net.core.netdev_max_backlog=2000 > /dev/null 2>&1
CUR_YR=$(date +%Y)
if [ "${CUR_YR:-2020}" -lt 2026 ]; then
    ntpd -q -n -p 0.id.pool.ntp.org > /dev/null 2>&1 &
    NTP_TXT="Syncing NTP"
else
    NTP_TXT="NTP OK"
fi
LOAD_NOW=$(awk '{print $1", "$2", "$3}' /proc/loadavg)

cat << MSG
🩺 <b>SYSTEM DIAGNOSTIC &amp; AUTO-REPAIR</b>

<code>[01]</code> <b>Memory:</b> ${RAM_FREE_MB}/${RAM_TOTAL} MB (+${RAM_DIFF_MB} MB freed)
<code>[02]</code> <b>Conntrack:</b> ${CT_CUR}/${CT_MAX} active (${RULE_CNT} rules synced)
<code>[03]</code> <b>Cleanup:</b> ${CLEAN_CNT} temp/cache files purged
<code>[04]</code> <b>Kernel Log:</b> ${KERNEL_STAT}
<code>[05]</code> <b>Extroot Storage:</b> ${NAND_STAT}
<code>[06]</code> <b>Daemons:</b> ${SVC_STAT}
<code>[07]</code> <b>DNS Engine:</b> ${DNS_STAT}
<code>[08]</code> <b>WAN Uplink:</b> ${WAN_STAT}
<code>[09]</code> <b>WLAN Radios:</b> ${WIFI_STAT}
<code>[10]</code> <b>VM &amp; Clock:</b> ${NTP_TXT} | Load ${LOAD_NOW}
MSG
