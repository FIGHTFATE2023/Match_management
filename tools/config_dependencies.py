"""兼容原有工具导入路径；实现统一由event_core维护。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from event_core.dependencies import *  # noqa: F401,F403
