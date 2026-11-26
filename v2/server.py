# -*- coding: utf-8 -*-
"""AI 工作台 v2 入口。启动：python3 server.py   然后打开 http://127.0.0.1:8899"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wb.app import main  # noqa: E402

if __name__ == "__main__":
    main()
