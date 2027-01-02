# Parallel release pytest runner

Release gates run the full pytest suite three times: a plain run, a run with the
GPU feed paths pinned, and the latest-import check. This directory describes
an opt-in runner that keeps every test and splits each of those runs into a short
serial phase and a parallel phase.

Nothing changes unless the release pass sets `LW_RELEASE_TEST_WORKERS`.

## Behaviour

`scripts/run_release_pytest.py` takes the same arguments as `python -m pytest`.

| Setting | What runs |
|---|---|
| `LW_RELEASE_TEST_WORKERS` unset | `python -m pytest` with the same arguments, same output, same exit status |
| `LW_RELEASE_PARALLEL=0` | Same serial command, even if `LW_RELEASE_TEST_WORKERS` is set |
| `LW_RELEASE_TEST_WORKERS=N` (N >= 2), xdist installed | Serial-list files first, then the rest with `-n N --dist loadfile` |
| `LW_RELEASE_TEST_WORKERS=N`, xdist missing | Serial command, plus `release-pytest: pytest-xdist is not available; running the original serial command` on stderr |

Serial-list files, which temporarily write into the checkout:

- `tests/test_import_manifest.py`
- `tests/test_no_unknown_prices.py`
- `tests/test_scout_collector.py`
- `tests/test_single_gpu_rank.py`
- `tests/test_sitemap_lastmod.py`

Override the list with `LW_RELEASE_SERIAL_LIST`, a file of paths.

Each invocation creates its own temporary directory and points `TMPDIR` at it.
The runner never sets `PYTEST_ADDOPTS`.

Completeness: the collected node ids must equal the executed node ids, with no
duplicates and no extras. A worker crash, a collection failure, or a pytest exit
status other than 0 or 1 fails the run. Test failures still produce pytest's
`FAILED` lines, so the existing pinned-gate rule (ignore only
`tests/test_server.py::test_user_agent_sent`) still applies to the combined log.

`scripts/check_latest_scout_import.sh` uses the runner only when
`LW_RELEASE_TEST_WORKERS` is set and `LW_RELEASE_PARALLEL` is not `0`.
On success it still prints `LATEST_SCOUT_IMPORT_OK`. With the flag unset, the
pytest line is the original `python3 -m pytest -q tests`.

## Install for release passes

The release manager installs this. Do not install it into the system interpreter
or the interpreter used by scheduled jobs.

1. Create a dedicated virtualenv for release passes.
2. Install the same pytest version the release passes already use, plus:

   ```
   pip install -r requirements-release-xdist.txt
   ```

3. Put that virtualenv's `bin` first on `PATH` only for the release pass.
4. In the release script, replace the plain and pinned pytest commands with
   `python3 scripts/run_release_pytest.py` and the same arguments, and export
   `LW_RELEASE_TEST_WORKERS` for those commands and for
   `scripts/check_latest_scout_import.sh`.

Suggested worker counts while the three pytest gates still start together:
2 for the plain gate, 2 for the pinned gate, 3 for the latest-import gate.
Do not use `-n auto` in all three gates.

Leave the pass rules unchanged:

- plain gate: exit status 0
- pinned gate: no `FAILED` line other than `tests/test_server.py::test_user_agent_sent`
- latest import: `LATEST_SCOUT_IMPORT_OK`

Also treat a `release-pytest: FAIL` line as a failed gate, including on the
pinned gate, whose current check looks mainly for `FAILED` lines.

## Rollback

Set `LW_RELEASE_PARALLEL=0`, or unset `LW_RELEASE_TEST_WORKERS`. Both restore
the original serial pytest command. The dedicated virtualenv can stay unused.
