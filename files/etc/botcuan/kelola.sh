#!/bin/sh
set -u

BASE="/etc/botcuan"
SCRIPT="$BASE/botcuan.py"
INIT_SRC="$BASE/botcuan.init"
INIT_DST="/etc/init.d/botcuan"
PY="/usr/bin/python3 -B"

get_pid() {
    ps w | awk '/\/etc\/botcuan\/botcuan\.py --listen/ && !/awk/ {print $1; exit}'
}

cmd="${1:-help}"
case "$cmd" in
    cek)
        $PY -c "compile(open('$SCRIPT', 'rb').read(), '$SCRIPT', 'exec')" || exit 1
        echo "Sintaks Python   : OK"
        $PY "$SCRIPT" --check
        ;;
    test)
        $PY "$SCRIPT" --test
        ;;
    kirim)
        $PY "$SCRIPT" --daily
        ;;
    pasang)
        $PY "$SCRIPT" --check || {
            echo "Lengkapi /etc/botcuan/.env dulu sebelum menjalankan pasang."
            exit 1
        }
        cp "$INIT_SRC" "$INIT_DST"
        chmod 755 "$INIT_DST"
        "$INIT_DST" enable
        "$INIT_DST" restart
        sleep 2
        "$0" status
        ;;
    start|stop|restart)
        if [ -x "$INIT_DST" ]; then
            "$INIT_DST" "$cmd"
        else
            echo "Service belum dipasang. Jalankan: $0 pasang"
            exit 1
        fi
        ;;
    status)
        PID="$(get_pid)"
        if [ -n "${PID:-}" ]; then
            RSS="$(awk '/VmRSS:/ {print $2 " " $3}' "/proc/$PID/status" 2>/dev/null)"
            echo "Status   : AKTIF (PID $PID, RAM: ${RSS:-N/A})"
        else
            echo "Status   : MATI"
        fi
        echo "Isi $BASE:"
        ls -la "$BASE"
        ;;
    log)
        logread | grep '\[botcuan\]' | tail -n 30
        ;;
    hapus-service)
        if [ -x "$INIT_DST" ]; then
            "$INIT_DST" stop
            "$INIT_DST" disable
            rm -f "$INIT_DST"
            echo "Service /etc/init.d/botcuan dicabut bersih. Data /etc/botcuan tetap aman."
        else
            echo "Service memang belum terpasang."
        fi
        ;;
    *)
        echo "Pemakaian: /etc/botcuan/kelola.sh {cek|test|kirim|pasang|start|stop|restart|status|log|hapus-service}"
        ;;
esac
