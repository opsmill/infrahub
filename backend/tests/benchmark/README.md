# Performance benchmarks

The tests in this directory use [pytest-codspeed](https://github.com/CodSpeedHQ/pytest-codspeed).
From the repository root, run a benchmark locally with:

```sh
INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v backend/tests/benchmark/test_schemabranch_process.py --dist=no --codspeed
```

Without the CodSpeed runner, `--codspeed` measures wall time locally. CI runs benchmarks through
the CodSpeed action in simulation mode and uploads results for comparison. CI excludes the
`intensive` directory unless the pull request has the `ci/run-intensive-benchmarks` label.
