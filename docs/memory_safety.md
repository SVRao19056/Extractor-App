# Memory Safety & Quality Gates

This document describes the static analysis rules, cross-platform runtime memory regression tests, and GitHub Actions CI workflows enforced across **Linux, macOS, and Windows**.

## 1. Memory Regression Test Suite

* **[`application/tests/test_middleware_memory.py`](../application/tests/test_middleware_memory.py)** — Cross-platform memory regression suite compatible with both `unittest` (`scripts/bse_local.py test`) and `pytest`:
  * **`assert_no_memory_leak` (`tracemalloc` Harness):** Runs a 10-iteration warmup pass, forces `gc.collect()`, executes repeated request cycles, and fails the build if net Python heap growth exceeds strict byte limits (default `16 KB`; `8 KB` for core middleware cycles). On failure, writes the top 15 allocation traces to `memory-diagnostics/tracemalloc-<platform>.txt`.
  * **`BoundedMiddleware` Verification (`TestMiddlewareMemory.test_middleware_request_cycle_has_no_leak`):** Simulates 2,000 consecutive 4 KB request cycles and verifies that bounded buffers (`collections.deque(maxlen=...)`) and weak-reference listener registries (`weakref.WeakSet`) release all per-request allocations without unbounded heap growth.
* **[`tests/conftest.py`](../tests/conftest.py)** — Provides the reusable `assert_no_memory_leak` `pytest` fixture and registers `@pytest.mark.limit_memory` as a cross-platform marker (enforced via `pytest-memray` on Linux/macOS and safely bypassed on Windows).

## 2. Local Developer Commands

Run all static and runtime checks from the repository root using **[`scripts/bse_local.py`](../scripts/bse_local.py)**:

```bash
# Run static memory-safety rules (SIM115, B006, B019, PLW0603, ASYNC)
python scripts/bse_local.py lint

# Run all unit tests and cross-platform tracemalloc memory regression checks
python scripts/bse_local.py test

# Profile unit tests with Memray and generate an HTML flamegraph (Linux/macOS; falls back to tracemalloc on Windows)
python scripts/bse_local.py memray
```

### Static Rules Enforced by `lint`

| Rule | Description | Leak Vector Prevented |
| :--- | :--- | :--- |
| **`SIM115`** | Open file without context manager | Leaked file descriptors and buffers on exceptions |
| **`B006`** | Mutable default argument (`[]`, `{}`, `set()`) | Unbounded state retained across function calls for process lifetime |
| **`B019`** | `@functools.lru_cache` / `@cache` on methods | Strong references to `self` preventing instance garbage collection |
| **`PLW0603`** | `global` statement mutations | Unbounded module-level state retained across requests |
| **`ASYNC`** | Asyncio resource & blocking I/O checks | Dangling background tasks, unclosed async generators, and event-loop stalls |

## 3. Git Workflows & CI Pipelines

* **[Memory & Code Quality Gates (`.github/workflows/memory-quality-gate.yml`)](../.github/workflows/memory-quality-gate.yml)**
  * **Triggers:** Runs on every `pull_request`, `push` to any branch (`**`), and manual `workflow_dispatch`.
  * **Cross-Platform Matrix:** Tests Python `3.12` and `3.13` across `ubuntu-latest`, `macos-latest`, and `windows-latest` using `astral-sh/setup-uv` with dependency caching.
  * **Blocking Checks:**
    1. `ruff check --select SIM115,B006,B019,PLW0603,ASYNC .` (blocks merges on memory-leak anti-patterns).
    2. `python scripts/bse_local.py test` (blocks merges if any unit test or `tracemalloc` heap ceiling fails).
  * **Fail-Fast Diagnostic Artifacts:** When a test fails in CI, the workflow generates an interactive `memray` HTML flamegraph (on Linux/macOS) and uploads `memory-diagnostics/` (including `tracemalloc` reports across all OSes) as downloadable workflow artifacts for 7 days.
