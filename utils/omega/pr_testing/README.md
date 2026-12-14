# Omega PR testing utility

This utility runs the testing the Omega pull request template asks for: the
CTests, the Polaris `omega_pr` suite and coupled CIME tests on each
supported machine and compiler, plus linting and the documentation build, reported as `Testing`
comments on the PR.  It can be driven by a developer or by AI agents, who
follow [AGENTS.md](AGENTS.md).

By default, one agent on your own computer does everything, running each
machine's commands over ssh through the connections you open by logging
in.  Frontier does not allow such connections, so an agent on Frontier tests
its rows.  An agent on every machine also works, but is discouraged.

If you use Claude Code, run `/remote-control` in both sessions: the one on
your computer and the one on Frontier.  The two agents can then message
each other, so the agent on your computer can hand off a new test branch
and the agent on Frontier can say when its comment is posted, without you
copying prompts between them.

## How it works

1. **`init`** (your computer) merges the PR into its base branch and pushes
   the result to the requester's fork as a test branch, with a manifest
   that pins the test and baseline commits and the rows to test.  The
   baseline is the Omega commit that Polaris `main` pins.  Any other,
   `develop` included, needs a reason that rests on evidence, not a guess.
   If the PR needs Polaris changes that the baseline Omega cannot run,
   `--polaris-ref` names a Polaris test merge for the PR and
   `--baseline-polaris-ref` the Polaris commit for the baseline.
2. **`lint`** (your computer) checks pre-commit and the docs build.  When
   Omega's CI has passed on the PR head, there is nothing to post, since
   the PR's checks show it.  Otherwise it runs them and writes a comment
   with the result.
3. **`setup`** (each machine) checks the Polaris checkout against the
   manifest, warns if the PR has moved past the head the test branch was
   made from, reuses a matching baseline run if it finds one, and otherwise
   builds and sets one up.  A baseline with its own Polaris commit is found
   or set up from a second checkout: by default the deployed checkout of
   `main` that the settings' `polaris_main` names, or the one whose load
   script `--baseline-load-script` gives.  It then builds and sets up the PR suite,
   prepares the CTests, and builds the coupled CIME tests (by default
   `ERS_D` and `PEM_D` of `T62_oQU240.COMEGA-IAF`, or those
   `--coupled-tests` names, with any testmods last, as in
   `SMS_D_Ld3.T62_oQU240.COMEGA-IAF.omega-daily_output`) with
   `create_test --no-run`, in a clean shell
   with the machine's `load_latest_cime_env.sh` sourced.  It prints the
   jobs, or submits them with `--submit`.  The coupled tests run only on
   the PR, since `ERS` and `PEM` tests compare a run with itself.  The PR suite, and a baseline it sets up, run their steps at
   the same time with `polaris parallel` unless `--serial` is given.
4. **`report`** (each machine) writes one comment for the machine's rows:
   a table with a line for each row, generated from the results; the
   `omega_pr` tasks that failed or differ from the baseline and the CTests
   that failed, if any, each named once with the rows it failed on; and for
   each row a collapsed block with the files Polaris, CTest and CIME
   (`TestStatus`) wrote, pasted unchanged, and the compiler warnings the PR build has that the
   baseline build does not.
5. **`post`** posts a comment that `report` or `lint` wrote, once someone
   has read it.  Neither posts by itself.  A comment written on a machine
   without `gh` is copied unchanged to your computer and posted there.
   Each head of a PR gets its own comment per machine, since GitHub
   notifies no one about edits: for a new head, `post` posts a new
   comment and marks your comments for the machine from earlier heads as
   outdated, with a link to the new one.  If you already have one for the machine for the same head,
   `post` posts nothing and saves it beside the new one.  Combine the
   two, then `post --update` replaces the earlier comment's body.
6. **`status`** lists which rows have been reported and whether they are
   for the PR's current head.  Given the test branch, it lists the rows to
   test from each machine.
7. **`cleanup`** (each machine), the last step of testing there, lists
   the old runs, baselines and Omega worktrees in `work_base`, and the
   throw-away Polaris worktrees testers made beside the checkout, which
   take several gigabytes each, often in your home directory.  It removes
   them with `--delete`, which agents pass only with your permission.
   Whatever a merged or closed PR left goes, however recent; an open PR's
   runs and worktrees stay for a few days after it or they last changed.
   It keeps anything an open Omega or Polaris PR cites, which **`cited`**
   lists on your computer, and anything with a job still queued or
   running.  With `--branches` on your computer, it also deletes the test
   branches of PRs that have merged or closed.

## Setup

On your own computer:

- A Polaris checkout with a load script (`./deploy.py`), a clone of
  E3SM-Project/Omega, and `gh`, logged in.
- `~/.config/polaris_pr_test.cfg`, copied from
  [utils/pr_testing/example.cfg](../../pr_testing/example.cfg), with a
  `[machines]` line for each machine to test over ssh, which
  `status` shows.
- A host alias for each of those machines in `~/.ssh/config`, sharing one
  connection, for example:
  ```
  Host *
      ControlMaster auto
      ControlPath ~/.ssh/connections/%r@%h:%p
  ```
  Log in to each machine with `ssh` and leave the session open while the
  testing runs.  Closing it closes the connection, which interrupts any
  testing on that machine.  To keep the connection open after you log
  out, add `ControlPersist <time>` (such as `12h`), and close it with
  `ssh -O exit <host>` when you are done.

On each machine:

- A Polaris checkout, with a load script for each compiler
  (`./deploy.py`).  A PR that needs Polaris changes needs a second one at
  the baseline's Polaris commit.  Agents make these when they are missing.
- A clone of E3SM-Project/Omega on the same filesystem as `work_base`,
  usually scratch, not in your home directory.  Git keeps each worktree's
  submodule clones in the clone, not the worktree, so a clone in home fills
  its quota, and `setup` refuses to make worktrees from it.
- `~/.config/polaris_pr_test.cfg`, copied from
  [utils/pr_testing/example.cfg](../../pr_testing/example.cfg).

For now, a `~/.config/omega_pr_test.cfg` from before the settings were
shared just needs renaming to `~/.config/polaris_pr_test.cfg`.
- `gh` only on a machine where an agent tests by itself and posts, such as
  Frontier.  Otherwise comments are posted by hand, and everything else
  reads GitHub without logging in.

Source the load script, then run
`./utils/omega/pr_testing/omega_pr_test.py <command> --help` for the
options.

## Example

```bash
# on your computer
omega_pr_test.py init --pr 553 --push
omega_pr_test.py lint --fork git@github.com:me/E3SM.git \
    --branch omega-pr-test/553-54456ec

# on each machine, or over ssh, with each row's load script sourced
omega_pr_test.py setup --fork git@github.com:me/E3SM.git \
    --branch omega-pr-test/553-54456ec --submit
# ...when all of the machine's jobs finish
omega_pr_test.py report --fork git@github.com:me/E3SM.git \
    --branch omega-pr-test/553-54456ec

# on your computer, after copying the comment from the machine
omega_pr_test.py post --pr 553 \
    <work_base>/pr553-54456ec/report_chrysalis.md

omega_pr_test.py status --pr 553

# cleaning up, once a machine's comment is posted: on your computer
omega_pr_test.py cited
omega_pr_test.py cleanup --branches
# copy <work_base>/cited_paths.txt to work_base on each machine, then there
omega_pr_test.py cleanup
# ...and once the lists look right, run each again with --delete
```

## Layout

```
<work_base>/
  omega/<sha12>/                  Omega worktrees, one per commit
  baselines/<machine>_<compiler>_polaris-<sha7>_omega-<sha7>/
    build/  omega_pr/             baselines, reused across PRs
  cited_paths.txt                 paths open PRs cite, for cleanup
  pr<N>-<head sha7>/
    lint/                         lint report (and local logs)
    report_<machine>.md           a machine's comment
    <machine>_<compiler>/
      build/  omega_pr/  ctest/   the PR build, suite and CTest job
      coupled/                    the coupled CIME tests' cases
      setup.json
```

The modules this utility shares with other PR testing utilities are in
[utils/pr_testing](../../pr_testing).

Test branches, `omega-pr-test/<N>-<head sha7>` and its `-baseline`
branch, can be deleted from the fork once the PR merges or closes, which
`cleanup --branches` does.
