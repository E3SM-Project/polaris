# Polaris Agent Instructions

These instructions apply to the whole repository unless a deeper
`AGENTS.md` overrides them.

## Source of truth

- Follow the repo's automated style and lint configuration in
  `pyproject.toml` and `.pre-commit-config.yaml`.
- If an instruction here conflicts with automated tooling, follow the
  automated tooling.

## Environment

- If `pixi-env/` exists, it is the preferred development environment for
  Python, testing, linting, and `pre-commit`. It is created by
  `./deploy.py`.
- AI agents may run `./deploy.py` to create or refresh `pixi-env/` and
  the load scripts, with `--compiler` for the compilers they need. Ask the
  developer before passing `--deploy-spack` or `--spack-path`, which build
  or replace Spack environments that may be shared.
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
- Only fall back to other Python environments if `pixi-env/` does not
  exist or is clearly incomplete.

## Rerunning Polaris steps

- A step that finishes writes `polaris_step_complete.log` in its work
  directory, and `polaris serial` skips any step that has one, printing
  only `already completed`. Rerunning `polaris setup` into the same work
  directory does not remove it.
- To rerun a step, for example to test a code change against the same
  inputs, delete its `polaris_step_complete.log` first. Otherwise the
  run "succeeds" without running any of the new code.
- Before saying a change is tested, confirm that the new code actually
  ran, for example by finding output it produces in the step's log.
  A task that passes may never have reached it.

## Bugs outside the task

- A bug that blocks the task is fixed as part of it, in a commit or branch
  of its own, and only as far as the task needs. A workaround does not
  make a blocker a non-blocker if the task's goal needs the feature that
  fails.
- Park any other bug, including a review finding the pull request did not
  introduce, with `utils/bug_hunt/bug_hunt.py park`, and go back to the
  task. Do not reproduce it, search for issues or fix it. Name it in one
  line of your report.
- If you cannot tell whether a bug blocks the task, ask.
- `utils/bug_hunt/AGENTS.md` has the commands.

## Python style

- Keep Python lines at 79 characters or fewer whenever possible.
- Use `ruff format` style. Do not preserve manual formatting that Ruff
  would rewrite.
- Keep imports at module scope whenever possible. Avoid local imports
  unless they are needed to prevent circular imports, defer expensive
  dependencies, or avoid optional dependency failures.
- Avoid nested functions whenever possible. Prefer private module-level
  helpers instead.
- Put public functions before private helper functions whenever
  practical.
- Name private helper functions with a leading underscore when that fits
  existing repo conventions.

## Documentation

- When writing documentation for component tasks, follow the relevant
  `template.md` format and its inline instructions whenever a component
  task template is available.
- Prefer starting from the existing template instead of creating task
  documentation pages from scratch.

## Commit messages

- Write for a developer reading `git log` or `git blame` years from now,
  who has not seen the pull request, its discussion or any plan behind it.
- Say what the change does in the code's own terms: "Let the MCT driver
  run a prognostic ocean without an atmosphere", not "WP7: relax driver
  check".
- Do not use pull request or issue numbers, work-package numbers, stage
  letters or design-decision numbers as names for things. A reference may
  appear beside a description, for example a `Fixes #123` line, but the
  message must make sense without following it.

## GitHub pull requests and issues

- Do not hard-wrap. Write each paragraph and each bullet as a single
  line, however long. GitHub wraps them for display, and hard breaks
  make later edits show up as reflowed paragraphs in the diff.
- Start with a paragraph summarizing what the pull request or issue is
  about, then use sections for the detail.
- Follow `.github/pull_request_template.md`: the description goes at
  the top, and use closing keywords for any issue the pull request fixes.
- Never tick checklist boxes on the developer's behalf. Remove a
  checklist line only after the developer agrees that it does not apply.
- Name the repository in every reference to an issue or pull request
  outside Polaris, such as `E3SM-Project/Omega#123`. A bare number links
  to Polaris's own issue or pull request with that number.
- Do not list individual commits in a pull request description. The
  commits are already on the pull request; describe what the change
  accomplishes as a whole instead.
- Do not describe testing in a pull request description. Testing goes
  in its own `Testing` comment on the pull request, which is what the
  template's checklist asks for.
- An issue should say what happens, what was expected instead, and
  enough about the configuration and commands used to reproduce it.

## Writing for human readers

These rules apply to anything a colleague reads: GitHub comments, pull
request descriptions, issues, plans, design notes. Not code comments or
commit messages, where a reader who wants the mechanism is already in the
right place. Per-artifact rules and worked examples are in
`.agents/skills/<artifact>/SKILL.md`, as plain markdown. Agents that do not
load skills by themselves should read the matching one before writing.
(`.claude/skills` is a link to the same directory.)

Assume that the audience or readership is a polaris developer with
familiarity at a high level with the overall structure and intention of the
code base.

Never repeat explanations of existing, unchanged features already explained
in `docs`; instead, provide links to the relevant sections in `docs`.
Explanations are appropriate where there is a change, particularly one of a
conceptual nature. Explanations are also appropriate to highlight nuance
that informs the current discussion.

Write less; do not pack the same content into denser sentences. Keep
headings, tables and links. Colleagues mostly write unstructured prose, and
structure is an improvement on it. The problem is length.

- **Lead with the answer.** The first two sentences say what you found,
  changed, or propose. Setup and reproduction go last.
- **One point per paragraph, and few paragraphs.** Colleagues write one to
  three per comment; recent AI-written ones ran to eighteen. That gap is
  the complaint. Say each thing once.
- **Do not narrate the mechanism.** The chain of calls, and why the fix is
  right, go in the commit message. Here, say what broke and where to look.
- **Cut clauses that qualify rather than inform**, and any sentence whose
  only job is to justify the one before it. One clause per sentence where
  one will do.
- **Use backticks about half as often as feels natural.** They are for what
  a reader would type or grep. Code blocks hold artifacts you did not
  write, never authored prose.
- **One document, one decision.** Anything still relevant after this merges
  is an issue, not a comment.

Sign anything posted to GitHub on someone's behalf: pull request
descriptions, issues and comments. Put the signature at the end of a pull
request description, below a line holding only `---`, and on its own line
at the top of anything else:

```
*Posted by <agent> on @<user>'s behalf*
```

That signature is only accurate when the user gave no significant input on
the content. When the text grew out of the user's own draft or substantial
direction, sign it instead with:

```
*Drafted by @<user> and <agent> together*
```

Name the agent, not the vendor: `Claude Code`, `Codex`, and so on. Add no
other attribution, such as a `Generated with Claude Code` line.

## Supported machines

- `docs/developers_guide/supported_machines.yaml` is the source of the
  supported machine table in the Developer's Guide. Update it whenever
  machines are added or removed, or compilers and MPI libraries are
  added, removed, or renamed.
- Keep it consistent with the machine config files in
  `polaris/machines/`: the `mpi_<compiler>` options under `[deploy]`
  define the valid compiler and MPI combinations, and the
  `<compiler>_<mpi>_target` options under `[build]` define the
  `mpas_target` values (use `null` for Omega-only combinations).
- When a compiler is added or renamed, update every place it appears:
  the machine config file in `polaris/machines/`,
  `supported_machines.yaml`, the machine pages in both the User's and
  Developer's Guides, and any `load_polaris_*.sh` examples in the
  documentation and tutorials.

## Contracts

- Treat `deploy.py` and `deploy/cli_spec.json` as contract files shared
  with the `mache` package.
- Do not modify `deploy.py` or `deploy/cli_spec.json` directly in
  Polaris.
- If a change appears necessary, stop and note that the change must be
  made in `mache` first, then synced back into Polaris using the normal
  upstream update process.

## Validation

- Run pre-commit on changed files is required before finishing; if sandboxed
  execution fails, request escalation and do not close the task until it has
  run or the user declines.
- Prefer fixing lint and formatting issues rather than suppressing them.
