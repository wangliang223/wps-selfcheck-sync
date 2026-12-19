#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WPS 自动化同步台账 —— 入口文件
================================
双击或用命令行跑这个文件，核心逻辑在同目录的 qc_sync.py。

    python3 WPS台账自动同步.py          # 跑一轮
    python3 WPS台账自动同步.py --dry    # 只算不写，先看对不对
"""

import os
import sys

# 终端 / 计划任务环境可能不是 UTF-8，不处理会中文报错
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from qc_sync import main

if __name__ == "__main__":
    main()
