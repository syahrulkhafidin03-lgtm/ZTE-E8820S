#!/bin/sh
LOCKFILE="/tmp/voucher_limiter.lock"
STATEFILE="/tmp/voucher_limits.state"

if [ -f "$LOCKFILE" ]; then
    OLD_PID=$(cat "$LOCKFILE" 2>/dev/null)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        exit 0
    fi
fi
echo $$ > "$LOCKFILE"
trap 'rm -f "$LOCKFILE"' EXIT

for MOD in ifb sch_htb sch_fq_codel act_mirred cls_u32; do
    modprobe "$MOD" 2>/dev/null || true
done

DEV="br-voucher"
IFB="ifb-voucher"
ip link show "$DEV" >/dev/null 2>&1 || exit 0
sysctl -w net.ipv6.conf."$DEV".disable_ipv6=1 >/dev/null 2>&1 || true

LIMITS=$(/usr/bin/python3 /etc/VOUCHER/server.py --get-limits 2>/dev/null)
NEW_HASH=$(printf "v2|%s" "$LIMITS" | md5sum | awk '{print $1}')
OLD_HASH=$(cat "$STATEFILE" 2>/dev/null)

if [ "$NEW_HASH" = "$OLD_HASH" ] && tc qdisc show dev "$DEV" 2>/dev/null | grep -q "htb 1:"; then
    exit 0
fi

tc qdisc del dev "$DEV" root 2>/dev/null
tc qdisc del dev "$DEV" ingress 2>/dev/null

HAS_IFB=0
if ip link add "$IFB" type ifb 2>/dev/null || ip link show "$IFB" >/dev/null 2>&1; then
    ip link set dev "$IFB" up 2>/dev/null && HAS_IFB=1
fi

if [ "$HAS_IFB" -eq 1 ]; then
    tc qdisc del dev "$IFB" root 2>/dev/null
fi

# Kelas 1:5 khusus lalu lintas lokal Portal Web, Video, Poster & QRIS (10.50.0.1) agar sat-set tanpa delay
# Kelas default 1:999 tetap dikunci 256kbit-512kbit agar akses WAN tidak pernah bocor
tc qdisc add dev "$DEV" root handle 1: htb default 999 r2q 10
tc class add dev "$DEV" parent 1: classid 1:5 htb rate 150mbit ceil 200mbit burst 256k cburst 256k quantum 1514
tc qdisc add dev "$DEV" parent 1:5 handle 5: fq_codel
tc filter add dev "$DEV" protocol ip parent 1:0 prio 1 u32 match ip src 10.50.0.1/32 flowid 1:5

tc class add dev "$DEV" parent 1: classid 1:999 htb rate 256kbit ceil 512kbit quantum 1514
tc qdisc add dev "$DEV" parent 1:999 handle 999: fq_codel

if [ "$HAS_IFB" -eq 1 ]; then
    tc qdisc add dev "$DEV" handle ffff: ingress
    tc filter add dev "$DEV" parent ffff: protocol ip u32 match u32 0 0 action mirred egress redirect dev "$IFB"
    tc qdisc add dev "$IFB" root handle 2: htb default 999 r2q 10
    tc class add dev "$IFB" parent 2: classid 2:5 htb rate 150mbit ceil 200mbit burst 256k cburst 256k quantum 1514
    tc qdisc add dev "$IFB" parent 2:5 handle 5: fq_codel
    tc filter add dev "$IFB" protocol ip parent 2:0 prio 1 u32 match ip dst 10.50.0.1/32 flowid 2:5

    tc class add dev "$IFB" parent 2: classid 2:999 htb rate 256kbit ceil 512kbit quantum 1514
    tc qdisc add dev "$IFB" parent 2:999 handle 999: fq_codel
else
    tc qdisc add dev "$DEV" handle ffff: ingress
fi

IDX=10
for ITEM in $LIMITS; do
    IP="${ITEM%|*}"
    SPD="${ITEM#*|}"
    [ -z "$IP" ] || [ -z "$SPD" ] && continue
    [ "$SPD" -lt 1 ] 2>/dev/null && SPD=1
    BURST=$((SPD * 4))
    [ "$BURST" -lt 16 ] && BURST=16
    [ "$BURST" -gt 256 ] && BURST=256

    # 1. Download Limit WAN (1:1)
    tc class add dev "$DEV" parent 1: classid 1:$IDX htb rate "${SPD}mbit" ceil "${SPD}mbit" burst "${BURST}k" cburst "${BURST}k" quantum 1514
    tc qdisc add dev "$DEV" parent 1:$IDX handle $IDX: fq_codel
    tc filter add dev "$DEV" protocol ip parent 1:0 prio 2 u32 match ip dst "$IP/32" flowid 1:$IDX

    # 2. Upload Limit WAN (1:1 Simetris)
    if [ "$HAS_IFB" -eq 1 ]; then
        tc class add dev "$IFB" parent 2: classid 2:$IDX htb rate "${SPD}mbit" ceil "${SPD}mbit" burst "${BURST}k" cburst "${BURST}k" quantum 1514
        tc qdisc add dev "$IFB" parent 2:$IDX handle $IDX: fq_codel
        tc filter add dev "$IFB" protocol ip parent 2:0 prio 2 u32 match ip src "$IP/32" flowid 2:$IDX
    else
        tc filter add dev "$DEV" parent ffff: protocol ip prio 2 u32 match ip src "$IP/32" police rate "${SPD}mbit" burst "${BURST}k" drop flowid :1
    fi

    IDX=$((IDX + 1))
    [ "$IDX" -gt 990 ] && break
done

printf "%s" "$NEW_HASH" > "$STATEFILE"
