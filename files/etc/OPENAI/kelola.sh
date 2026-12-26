#!/bin/sh
ENV_FILE="/etc/OPENAI/.env"
BOT_PY="/etc/OPENAI/bot.py"
SVC="/etc/init.d/openai-bot"

case "$1" in
    cek)
        python3 -m py_compile "$BOT_PY" && echo "Sintaks Python   : OK" || exit 1
        python3 "$BOT_PY" --check
        ;;
    start)
        "$SVC" enable >/dev/null 2>&1
        "$SVC" start
        sleep 2
        "$0" status
        ;;
    stop)
        "$SVC" stop
        sleep 1
        "$0" status
        ;;
    restart)
        "$SVC" enable >/dev/null 2>&1
        "$SVC" restart
        sleep 2
        "$0" status
        ;;
    status)
        if pgrep -f "$BOT_PY" >/dev/null 2>&1; then
            echo "STATUS: AKTIF (PID: $(pgrep -f "$BOT_PY" | tr '\n' ' '))"
        else
            echo "STATUS: MATI"
        fi
        ;;
    log)
        logread | grep "openai-bot" | tail -n 40
        ;;
    settoken)
        TOK="$2"
        if [ -z "$TOK" ]; then
            echo "Pakai: /etc/OPENAI/kelola.sh settoken <TOKEN_BOT_BARU>"
            exit 1
        fi
        python3 - "$ENV_FILE" "$TOK" <<'PY'
import os, sys
path, tok = sys.argv[1], sys.argv[2].strip()
lines = []
found = False
with open(path, "r", encoding="utf-8") as f:
    for line in f:
        if line.startswith("OPENAI_BOT_TOKEN="):
            lines.append(f"OPENAI_BOT_TOKEN={tok}\n")
            found = True
        else:
            lines.append(line)
if not found:
    lines.append(f"OPENAI_BOT_TOKEN={tok}\n")
with open(path, "w", encoding="utf-8") as f:
    f.writelines(lines)
os.chmod(path, 0o600)
print("OK: OPENAI_BOT_TOKEN tersimpan.")
PY
        ;;
    *)
        echo "Perintah: cek | start | stop | restart | status | log | settoken <TOKEN>"
        exit 1
        ;;
esac
