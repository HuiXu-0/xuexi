"""进程内限流（滑动窗口）。

M18 生产保障：防止登录爆破与接口滥用。

**单进程内存实现** —— 本项目是模块化单体，单实例部署够用。
如果将来多实例部署，需要把计数挪到共享存储（Redis / 网关层），
否则每个实例各自计数，实际额度会变成 N 倍。

时钟用 `time.monotonic()`，不受系统时间调整影响。
"""

from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowLimiter:
    """按 key 计数的滑动窗口。线程安全（TestClient / 多线程下都可用）。"""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = 60.0) -> tuple[bool, int]:
        """记一次请求。

        返回 `(是否放行, 被拒时建议等待的秒数)`。
        """
        now = time.monotonic()
        with self._lock:
            q = self._hits.get(key)
            if q is None:
                q = deque()
                self._hits[key] = q
            cutoff = now - window
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                # 最早那次请求滑出窗口后就能放行
                wait = max(1, int(window - (now - q[0])) + 1)
                return False, wait
            q.append(now)
            # 键太多时清掉空桶，避免内存无限增长
            if len(self._hits) > 4096:
                stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True, 0

    def reset(self) -> None:
        """清空所有计数（测试用）。"""
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()
