# -*- coding: utf-8 -*-
"""测试入口：把工作台复制到临时目录再跑，不碰真实数据。

    python3 tests/run_tests.py
"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def main():
    tmp = tempfile.mkdtemp(prefix="wbtest_")
    for d in ("wb", "templates", "workflows", "tests"):
        shutil.copytree(os.path.join(REPO, d), os.path.join(tmp, d), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(REPO, "config.example.json"), tmp)
    os.makedirs(os.path.join(tmp, "out"))
    os.environ["WB_TEST_ROOT"] = tmp
    sys.path.insert(0, tmp)
    sys.path.insert(0, os.path.join(tmp, "tests"))
    suite = unittest.defaultTestLoader.discover(os.path.join(tmp, "tests"), pattern="test_*.py", top_level_dir=os.path.join(tmp, "tests"))
    r = unittest.TextTestRunner(verbosity=2).run(suite)
    shutil.rmtree(tmp, ignore_errors=True)
    sys.exit(0 if r.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
