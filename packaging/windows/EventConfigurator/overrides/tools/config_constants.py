"""桌面配置器自用的路径与模板常量。

这些符号原先散落在 backend/rules 包（一套半途而废的旧重构，运行端从未使用）。
这里只保留配置器真正用到的部分，保持外部引用契约不变：

  * CONFIG_PATH —— config/event.json，测试通过 mock.patch 覆盖它；
  * DEFAULT_RULE_KEY / INDEPENDENT_RULE_KEY —— 模板标识，草稿里以 tpl_key 保存。

本模块只依赖标准库，不碰数据库、不依赖 Flask。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
from app_paths import data_directory
CONFIG_DIR = data_directory("Configurator") / "config"
CONFIG_PATH = CONFIG_DIR / "event.json"

DEFAULT_RULE_KEY = "legacy-chase"
INDEPENDENT_RULE_KEY = "legacy-independent"
