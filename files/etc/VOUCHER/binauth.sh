#!/bin/sh
METHOD="$1"
MAC="$2"
USERNAME="$3"
case "$METHOD" in
    auth_client)
        RES=$(/usr/bin/python3 /etc/VOUCHER/server.py --binauth "$MAC" "$USERNAME")
        if [ $? -eq 0 ] && [ -n "$RES" ]; then
            echo "$RES"
            exit 0
        fi
        exit 1
        ;;
    *)
        /bin/sh /etc/VOUCHER/limiter.sh >/dev/null 2>&1 &
        exit 0
        ;;
esac
