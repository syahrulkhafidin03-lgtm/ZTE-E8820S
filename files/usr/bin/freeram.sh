#!/bin/sh
# Script Pembersih RAM & Log

sync
echo 3 > /proc/sys/vm/drop_caches
rm -rf /tmp/log/*
logger "RAM and Logs have been cleared by Maintenance Script (3 AM)"
