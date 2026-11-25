#!/bin/bash
# AI湯守 デモ起動スクリプト(ダブルクリックで起動)
cd "$(dirname "$0")" || exit 1
echo "AI湯守 デモを起動します。このウィンドウは閉じないでください。"
( sleep 2; open "http://127.0.0.1:8765/" ) &
python3 server.py
echo
echo "停止しました。このウィンドウは閉じて構いません。"
read -r -p "Enterキーで閉じる"
