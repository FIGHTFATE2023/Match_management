"""v4赛事运行：领域算法、存储、命令和Web适配分离。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from .service import EventService

__all__ = ["EventService"]
