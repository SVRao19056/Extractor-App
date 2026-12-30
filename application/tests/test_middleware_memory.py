"""Cross-platform memory regression test suite for middleware components."""

from collections import deque
from collections.abc import Callable
import gc
from pathlib import Path
import sys
import tracemalloc
import unittest
import weakref

DIAGNOSTICS_DIR = Path("memory-diagnostics")


def assert_no_memory_leak(
    test_case: unittest.TestCase,
    fn: Callable[[], None],
    iterations: int = 1000,
    max_growth_bytes: int = 16 * 1024,
) -> None:
    """Measure net Python heap growth across repeated runs using stdlib tracemalloc."""
    for _ in range(10):
        fn()

    gc.collect()
    tracemalloc.start()
    snapshot_before = tracemalloc.take_snapshot()

    try:
        for _ in range(iterations):
            fn()

        gc.collect()
        snapshot_after = tracemalloc.take_snapshot()
        stats = snapshot_after.compare_to(snapshot_before, "lineno")
        net_growth = sum(stat.size_diff for stat in stats if stat.size_diff > 0)

        if net_growth > max_growth_bytes:
            DIAGNOSTICS_DIR.mkdir(parents=True, exist_ok=True)
            report_path = DIAGNOSTICS_DIR / f"tracemalloc-{sys.platform}.txt"
            lines = [
                f"Net heap growth: {net_growth} bytes (limit: {max_growth_bytes} bytes)",
                f"Iterations: {iterations}",
                "-" * 80,
                *[str(stat) for stat in stats[:15]],
            ]
            report_path.write_text("\n".join(lines), encoding="utf-8")
            test_case.fail(
                f"Potential memory leak detected: {net_growth} bytes allocated across "
                f"{iterations} iterations (limit: {max_growth_bytes} bytes).\n"
                f"Diagnostic report saved to {report_path}\n"
                f"Top offender: {stats[0] if stats else 'N/A'}"
            )
    finally:
        tracemalloc.stop()


class BoundedMiddleware:
    """Reference middleware enforcing bounded state and weak listener references."""

    def __init__(self, max_audit_entries: int = 100) -> None:
        """Initialize bounded audit buffer and weak listener set."""
        self._audit_log: deque[str] = deque(maxlen=max_audit_entries)
        self._listeners: weakref.WeakSet[Callable[[str], None]] = weakref.WeakSet()

    def register_listener(self, callback: Callable[[str], None]) -> None:
        """Register a listener callback without creating a strong reference."""
        self._listeners.add(callback)

    def handle_request(self, request_id: str, payload: bytes) -> int:
        """Process a request payload and notify active weak-referenced listeners."""
        self._audit_log.append(request_id)
        for listener in list(self._listeners):
            listener(request_id)
        return len(payload)


class TestMiddlewareMemory(unittest.TestCase):
    """Memory leak regression tests for middleware request cycles."""

    def test_middleware_request_cycle_has_no_leak(self) -> None:
        """Verify 2,000 request cycles stay below the 8 KB net heap growth ceiling."""
        middleware = BoundedMiddleware(max_audit_entries=50)
        sample_payload = b"x" * 4096

        def run_cycle() -> None:
            """Execute a single middleware request cycle."""
            middleware.handle_request("req-123", sample_payload)

        assert_no_memory_leak(self, run_cycle, iterations=2000, max_growth_bytes=8192)


if __name__ == "__main__":
    unittest.main()
