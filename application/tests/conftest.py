# ==============================================================================
# File: tests/conftest.py
# Description: Cross-platform pytest fixtures and hooks for memory leak detection.
#              Uses Python's built-in `tracemalloc` so memory regression checks
#              run identically on Windows, macOS, and Linux, while safely
#              neutralizing Unix-only `pytest-memray` markers on Windows.
#              Automatically dumps top memory offenders to disk on failure.
# ==============================================================================

import gc
import sys
import tracemalloc
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

DIAGNOSTICS_DIR = Path("memory-diagnostics")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))


# Hook: Registers the `limit_memory` marker as a harmless no-op on Windows
# so test suites decorated for `pytest-memray` do not fail during collection.
def pytest_configure(config: pytest.Config) -> None:
    if sys.platform == "win32":
        config.addinivalue_line(
            "markers",
            "limit_memory(limit): no-op on Windows where memray is unsupported",
        )


# Fixture: `assert_no_memory_leak`
# Description: Measures net Python heap allocation across repeated executions
#              of a target callable. Performs a warmup loop to stabilize lazy
#              imports/caches, forces garbage collection, and writes a detailed
#              allocation report to `memory-diagnostics/` before failing if
#              retained memory exceeds `max_growth_bytes`.
@pytest.fixture
def assert_no_memory_leak() -> Generator[
    Callable[[Callable[[], None], int, int], None], None, None
]:
    def _check(
        fn: Callable[[], None],
        iterations: int = 1000,
        max_growth_bytes: int = 16 * 1024,  # 16 KB tolerance
    ) -> None:
        # Step 1: Warm up caches and lazy imports before taking baseline snapshot
        for _ in range(10):
            fn()

        # Step 2: Force garbage collection and record baseline heap state
        gc.collect()
        tracemalloc.start()
        snapshot_before = tracemalloc.take_snapshot()

        try:
            # Step 3: Execute the target workload repeatedly
            for _ in range(iterations):
                fn()

            # Step 4: Force garbage collection and compare post-run heap against baseline
            gc.collect()
            snapshot_after = tracemalloc.take_snapshot()
            stats = snapshot_after.compare_to(snapshot_before, "lineno")
            net_growth = sum(stat.size_diff for stat in stats if stat.size_diff > 0)

            if net_growth > max_growth_bytes:
                # Step 5: Dump top 15 allocation diffs for CI artifact upload
                DIAGNOSTICS_DIR.mkdir(parents=True, exist_ok=True)
                report_path = DIAGNOSTICS_DIR / f"tracemalloc-{sys.platform}.txt"
                lines = [
                    f"Net heap growth: {net_growth} bytes (limit: {max_growth_bytes} bytes)",
                    f"Iterations: {iterations}",
                    "-" * 80,
                    *[str(stat) for stat in stats[:15]],
                ]
                report_path.write_text("\n".join(lines), encoding="utf-8")

                pytest.fail(
                    f"Potential memory leak detected: {net_growth} bytes allocated across "
                    f"{iterations} iterations (limit: {max_growth_bytes} bytes).\n"
                    f"Diagnostic report saved to {report_path}\n"
                    f"Top offender: {stats[0] if stats else 'N/A'}"
                )
        finally:
            # Step 6: Always stop tracing to prevent profiler overhead in subsequent tests
            tracemalloc.stop()

    yield _check
