# Lane facts — hindsight and hindsight-backend-spanner

- Python 3.12 is the interpreter of record; Python 3.14 grammar does not apply.
- The inherited kit venv is not this repo's environment. Before syncing, clear
  `UV_PROJECT_ENVIRONMENT`, `UV_NO_SYNC`, `VIRTUAL_ENV` and `PYTHONPATH`.
- saharkit/hindsight: the root is a virtual uv workspace (no `[project]`), so a
  root sync installs nothing. Work in `hindsight-api-slim`: run
  `uv sync --frozen --all-extras --python 3.12 --no-python-downloads` there, then
  `UV_NO_SYNC=1 uv run --python 3.12 ruff check .` and
  `UV_NO_SYNC=1 uv run --python 3.12 pytest tests -m 'not hs_llm_mat and not hs_llm_core and not oracle and not integration and not slow'`
  — the install and the markers of hindsight's own test-api job (#10388). This
  replaces the generic kit rule against syncing a credential-less lane.
- Before Hindsight pytest starts, export `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`,
  `OPENBLAS_NUM_THREADS=1`, `NUMEXPR_NUM_THREADS=1` and `TOKENIZERS_PARALLELISM=false`
  so each xdist worker inherits single-thread native pool limits.
- saharkit/hindsight-backend-spanner: in the checkout root run
  `uv sync --frozen --python 3.12 --no-python-downloads`, then
  `UV_NO_SYNC=1 uv run --python 3.12 ruff check .` and
  `UV_NO_SYNC=1 uv run --python 3.12 pytest`. No poe or kit scripts apply.
- Keep the inherited variables cleared for every subsequent command.
- Never hand-edit `uv.lock`. An offline lane requires a verify image baked from
  that lock; dependency changes require rebuilding the image.
- Until both project files exist, no Python project is a legitimate empty state;
  having only one of `pyproject.toml` and `uv.lock` fails verification.
