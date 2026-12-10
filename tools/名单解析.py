"""兼容名单导入工具路径，公共解析器在event_core中维护。"""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from event_core.roster_import import *  # noqa: F401,F403
