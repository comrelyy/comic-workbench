#!/bin/bash
# Mac：双击启动工作台，然后打开浏览器
cd "$(dirname "$0")"
( sleep 2; open "http://127.0.0.1:8899" ) &
python3 server.py
