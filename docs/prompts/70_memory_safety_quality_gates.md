P-070: Cross-platform memory safety quality gates, leak regression tests, and CI workflows

Recorded on 2026-12-30.
Implement Python Middleware Memory Safety & Quality Gates across Linux, macOS, and Windows:
• Enforce static leak-prevention rules via Ruff (SIM115, B006, B019, PLW0603, ASYNC) and refactor identity_devserver.py to remove module-level mutable state.
• Add cross-platform tracemalloc memory leak regression tests (application/tests/test_middleware_memory.py and tests/conftest.py) compatible with scripts/bse_local.py test and pytest.
• Add lint and memray profiling subcommands to scripts/bse_local.py.
• Configure .github/workflows/memory-quality-gate.yml with uv dependency caching across Ubuntu, macOS, and Windows and fail-fast tracemalloc / Memray flamegraph diagnostic artifact uploads.
• Document the memory safety test coverage, local CLI commands, and CI workflow in docs/memory_safety.md, root README.md, and docs/audit_trail/.