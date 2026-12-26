# Polaris version update testing utility

This utility runs the testing a Polaris version update asks for, such as
E3SM-Project/polaris#835: it deploys the Spack environments, and runs the
MPAS-Ocean `mpaso_pr` suite, the Omega CTests and `omega_pr` suite, the
MALI `mali_pr` suite and the FAnSSIE `fanssie_pr` suite on each supported
machine, compiler and MPI library.  FAnSSIE rows, one for each MALI row
with an MPAS-Ocean row for the same compiler and MPI library, build
MPAS-Ocean and MALI from the FAnSSIE submodule.
It reports each
machine's rows in one `Testing` comment on the Polaris PR, for the test
Spack environments and then for the shared ones.  It can be driven by a
developer or by AI agents, who follow [AGENTS.md](AGENTS.md).  The design
is in `docs/design_docs/polaris_update_testing.md`.

It works like the [Omega PR testing utility](../omega/pr_testing/README.md)
and shares its settings, its setup on your own computer and on each
machine, and its code in [utils/pr_testing](../pr_testing).

## How it works

1. **`init`** (your computer) pins the PR's head, its Omega, E3SM,
   MALI-Dev and FAnSSIE submodules and its rows in a manifest, committed on
   top of the head in a branch on your Polaris fork.  With `--baseline main`, it pins the
   current `main` of E3SM-Project/polaris as the baseline.  With
   `--merge-omega-pr`, it merges an Omega PR, such as a fix still in
   review, into the Omega the PR pins, and pushes the merge to your E3SM
   fork for the Omega rows to build.  `--merge-e3sm-pr` merges an E3SM PR
   into that Omega too, after any Omega PRs, such as a change to E3SM
   master that Omega has yet to merge.  MPAS-Ocean rows always build the
   E3SM the PR pins.
2. **`deploy`** (each machine) shows the `./deploy.py --deploy-spack`
   command for the compilers and MPI libraries of the machine's supported
   rows, with `--spack-path` for test environments, and with
   `--mache-fork` and `--mache-branch` for a mache branch that is not
   released yet.  For MALI and FAnSSIE rows, it then deploys Spack
   environments with Albany in the same checkout, with `--with-albany`.
   `--run` runs it.
   Either way, it checks that each row has a load script that uses the
   environments.
3. **`setup`** (each machine, once per compiler) checks the checkout and
   the loaded load script against the manifest, finds or sets up the
   baseline from a checkout of `main`, and sets up the PR suites and
   CTests for the rows the load script tests: an Albany load script,
   `load_polaris_albany_*.sh`, tests the MALI and FAnSSIE rows and any
   other the MPAS-Ocean and Omega rows.  `--submit` submits the
   jobs.  The PR suites, and baselines it sets up, run their steps at the
   same time with `polaris parallel` unless `--serial` is given, which
   is only for when the maintainer asks for task-serial runs.
4. **`report`** (each machine) writes one comment for the machine's rows
   with the loaded kind of Spack environment.  It names the loaded mache,
   and says if it came from a branch.
5. **`post`** posts a comment that `report` wrote, once someone has read
   it.  `report` never posts by itself.
6. **`status`** lists which rows have been reported, for each kind of
   environment.

## Example

```bash
# on your computer
polaris_update_test.py init --pr 835 --baseline main --push

# on each machine, or over ssh, in a checkout of the PR
polaris_update_test.py deploy --fork git@github.com:me/polaris.git \
    --branch polaris-update-test/835-6db39cb --run
# ...then, with each compiler's load script sourced, and each Albany load
# script for MALI and FAnSSIE rows
# (the baseline runs from the checkout of main that polaris_main names)
polaris_update_test.py setup --fork git@github.com:me/polaris.git \
    --branch polaris-update-test/835-6db39cb --submit
# ...when all of the machine's jobs finish
polaris_update_test.py report --fork git@github.com:me/polaris.git \
    --branch polaris-update-test/835-6db39cb

polaris_update_test.py status --pr 835
```

## Layout

```
<work_base>/
  omega/<sha12>/                  Omega worktrees, shared with Omega PRs
  baselines/                      baselines, reused across PRs
  polaris-pr<N>-<head sha7>/
    deploy_<machine>.log
    deploy_<machine>_albany.log   the environments with Albany
    shared/  test/                one for each kind of Spack environment
      report_<machine>.md         a machine's comment
      <machine>_<compiler>_<model>/
        build/  <suite>/  ctest/  setup.json
```

The test branch, `polaris-update-test/<N>-<head sha7>`, can be deleted
from your fork once the PR merges.
