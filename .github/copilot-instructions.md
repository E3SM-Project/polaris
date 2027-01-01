# Polaris Copilot Instructions

Follow the repository's automated style configuration in
`pyproject.toml` and `.pre-commit-config.yaml`.

- Keep changes consistent with existing Polaris patterns.
- Treat `deploy.py` and `deploy/cli_spec.json` as contract files shared
  with the `mache` package.
- Do not modify `deploy.py` or `deploy/cli_spec.json` directly in
  Polaris.
- If a change appears necessary, stop and note that the change must be
  made in `mache` first, then synced back into Polaris using the normal
  upstream update process.
- For Python, follow the path-specific instructions in
  `.github/instructions/python.instructions.md`.
- For documentation in `docs/`, follow the path-specific instructions in
  `.github/instructions/docs.instructions.md`.
- If `pixi-env/` exists, use it as the default Python environment for
  this repo. It is created by `./deploy.py`.
- You may run `./deploy.py` to create or refresh `pixi-env/` and the
  load scripts. Ask the developer before passing `--deploy-spack` or
  `--spack-path`, which build or replace Spack environments that may be
  shared.
- Run tools with `pixi-env` activated: source a `load_polaris_*.sh` script
  from the repo root if there is one, and otherwise use
  `pixi run --frozen --manifest-path pixi-env/pixi.toml <command>` (for
  example `pytest`, `pre-commit`, `ruff` or `mypy`). Do not call a binary
  under `pixi-env/.pixi/envs/default/bin/` by its path. That does not
  activate the environment, so executables the tests run, such as
  `MpasCellCuller.x`, are not on `PATH` and the tests fail with
  `FileNotFoundError`.
- If `import polaris` fails in the activated environment, the `./deploy.py`
  that made it did not finish, because Polaris is installed after the
  Spack step. Rerun it, or ask the developer if it cannot finish. Do not
  work around it with `python -m pytest` or `PYTHONPATH`.
- `pytest` on its own runs only `tests/`, the tests of the `polaris`
  package. After changing anything outside `polaris/`, such as `utils/`,
  `cron-scripts/` or `deploy/`, or adding a data file to the package, also
  run `pytest repo_tests`.
- Only search for or configure another Python environment if
  `pixi-env/` does not exist or is clearly incomplete.
- Run pre-commit on changed files is required before finishing; if sandboxed
  execution fails, request escalation and do not close the task until it has
  run or the user declines.
- Prefer changes that pass the configured pre-commit hooks without
  adding ignores or suppressions.
