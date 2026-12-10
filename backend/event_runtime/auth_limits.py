"""单进程登录限流，按来源与姓名分别计数，不连带锁定其他账号。"""
import threading
import time
from collections import OrderedDict


class LoginThrottle:
    def __init__(self, limit=5, window=60, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self.failures = OrderedDict()
        self.lock = threading.Lock()

    def remaining(self, key):
        with self.lock:
            count, first = self.failures.get(key, (0, 0))
            elapsed = self.clock() - first
            if elapsed >= self.window:
                self.failures.pop(key, None)
                return 0
            return max(1, int(self.window - elapsed) + 1) if count >= self.limit else 0

    def fail(self, key):
        with self.lock:
            count, first = self.failures.get(key, (0, self.clock()))
            if self.clock() - first >= self.window:
                count, first = 0, self.clock()
            self.failures[key] = (count + 1, first)
            self.failures.move_to_end(key)
            while len(self.failures) > 10000:
                self.failures.popitem(last=False)

    def clear(self, key):
        with self.lock:
            self.failures.pop(key, None)
