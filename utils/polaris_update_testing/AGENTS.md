# Testing a Polaris version update: instructions for agents

These instructions are for an agent that a developer (the *requester*) has
asked to test a Polaris pull request that updates Polaris to a new version
and its Spack environments, such as E3SM-Project/polaris#835, with this
utility.  Read the Polaris `AGENTS.md` at the root of this checkout as well;
it still applies.

The workflow is that of the Omega PR testing utility, so these sections of
[its AGENTS.md](../omega/pr_testing/AGENTS.md) apply here as they are:
Rules, Before you start, Running commands on a machine, Testing on a
machine itself and When something fails.  Read them first.  Where they say
`omega_pr_test.py`, use this utility's script, and where they say the
Omega PR, read the Polaris PR.  This file gives what is different.

Below, `polaris_update_test.py` means
`./utils/polaris_update_testing/polaris_update_test.py`.

## What is different

- **Rows.** The rows are every machine, compiler and MPI library the PR's
  `docs/developers_guide/supported_machines.yaml` lists, for MPAS-Ocean
  (`mpaso_pr`), for Omega (the CTests and `omega_pr`) and for MALI
  (`mali_pr`), and a FAnSSIE row (`fanssie_pr`), which the table does
  not list, for each MALI row with an MPAS-Ocean row for the same
  compiler and MPI library.  A FAnSSIE row builds MPAS-Ocean and MALI from
  the checkout's FAnSSIE submodule.  A load script can test an MPAS-Ocean
  and an Omega row.  MALI and FAnSSIE rows need Spack environments with
  Albany, and are tested with the Albany load script,
  `load_polaris_albany_<machine>_<compiler>_<mpi>.sh`, in the same
  checkout.
- **The fork** is the requester's Polaris fork, `polaris_fork` in the
  settings.
- **There is no lint step.**  Polaris's own CI checks the PR.
- **Deploying is outward-facing.**  `deploy --run` builds Spack
  environments.  Without `--spack-path`, it builds the shared environments
  that every Polaris user on the machine loads.  Ask the requester before
  each machine's `deploy --run`, and say which kind you will deploy.
- **Each report is for one kind of Spack environment**, shared or test,
  which `setup` and `report` read from the loaded load script.

## The PR's mache

A version update often moves to a new mache.  If the requester asks you
to make that change in the PR's branch, follow
[Updating Polaris to a new mache](../../docs/developers_guide/updating_spack/testing/updating_mache.md#updating-polaris-to-a-new-mache).
The steps are:

1. In the PR's branch, run
   `./deploy.py --bootstrap-only --mache-version <version>`.
2. Do what it prints: `pixi shell -m deploy_tmp/bootstrap_pixi/pixi.toml`,
   then `mache deploy update --software polaris --mache-version <version>`
   in that shell, then `exit`.  This replaces the files mache owns,
   `deploy.py` and `deploy/cli_spec.json`.
3. Set `mache` under `[pixi]` in `deploy/pins.cfg` to the new version, and
   update the other pins the PR changes.  `./deploy.py` refuses to run if
   the pin and `deploy/cli_spec.json` name different versions of mache.
4. Read the release notes and PRs of each mache release since the old
   pin, for what that page's step 5 lists, and tell the requester what
   you find, above all caveats and changes that need Spack environments
   rebuilt.
5. Show the requester the diff before committing it.

### A new mache that pixi cannot find yet

For an hour or more after a mache release reaches conda-forge, step 1 can
fail with "No candidates were found for mache".  anaconda.org lists the
release, and its `.conda` file downloads, but pixi solves from the
channel's sharded index,
`https://conda.anaconda.org/conda-forge/noarch/repodata_shards.msgpack.zst`.
That file maps each package name to a shard of its own.  Pixi sees the
release only once conda-forge rebuilds the index after the upload.  The
`created_at` inside the index says when it was built.  To check, run:

```bash
pixi search -c conda-forge 'mache==<version>'
```

It prints "No packages found" until the index has the release.

While you wait, you can do steps 1 and 2 from the release's tag, whose
templates are the release's:

```bash
./deploy.py --bootstrap-only --mache-fork E3SM-Project/mache \
    --mache-branch <version>
pixi run -m deploy_tmp/bootstrap_pixi/pixi.toml \
    mache deploy update --software polaris --mache-version <version>
```

Then go on with step 3.  Wait for pixi to find the release before you
deploy, or tell the requester, and deploy only test environments, from
the tag, as below.

### An unreleased mache

To deploy test environments with a mache branch that is not released yet,
the requester names its fork and branch.  Add them to `deploy`:

```bash
polaris_update_test.py deploy --fork <fork> --branch <branch> \
    --spack-path <test path on scratch> \
    --mache-fork <org>/mache --mache-branch <mache branch>
```

`./deploy.py` installs mache from a clone of the branch.  The report then
says the mache came "from a branch".  In the notes, name the fork and
branch, and the commit if the requester gave one.  Deploy the shared
environments only with a released mache, unless the requester says
otherwise.

## Initiator

1. Pin what to test:
   ```bash
   polaris_update_test.py init --pr <number> --baseline main
   ```
   Leave off `--baseline main` only if the requester asks for no
   baseline.  The baseline is the current `main` of E3SM-Project/polaris,
   run with its own shared environments.  If the Omega the PR pins needs
   a fix still in review on some machine, the requester may ask for
   `--merge-omega-pr <number>`.  For a change to E3SM master that Omega
   has not merged yet, they may ask for `--merge-e3sm-pr <number>`, which
   is merged after any Omega PRs.  The merge is pushed to their E3SM fork
   (`fork` in the settings), and every machine's Omega rows build it.
   MPAS-Ocean rows build the E3SM the PR pins, whatever is merged.

   If `main` cannot run some rows, the requester may name an older commit
   of `main` as their baseline.  Leave those rows out of the first
   manifest with `--rows`, and pin them in a second one:
   ```bash
   polaris_update_test.py init --pr <number> --baseline <commit> \
       --rows <machine>/<compiler>/<model>,...
   ```
   Its test branch and run directory end in the baseline's short hash, so
   the two manifests do not collide.  The report says which baseline each
   machine was compared against.
2. Show the requester the summary.  With permission, run the push command
   that `init` printed.
3. List each machine's rows, with its ssh host and Polaris checkout:
   ```bash
   polaris_update_test.py status --pr <number> --fork <fork> --branch <branch>
   ```
   For a machine with no `[machines]` line, such as Frontier, give the
   requester the prompt `init` printed for an agent there, as it is (see
   [Handoff](#handoff)).  Test the other rows yourself over ssh.

## Before testing on a machine

1. Work in a checkout of the PR's branch on the machine, which you can
   fetch as `refs/pull/<number>/head` from E3SM-Project/polaris.  Make it
   yourself, never using an existing checkout of the PR's branch, where
   someone may be developing.  Make it as a worktree beside the checkout
   on the `[machines]` line, on a throw-away branch named
   `polaris-pr-test/<number>`, at the PR's head.  It is yours to update or
   remove.  If one is left from an earlier test, remove it and its branch
   and make it again, rather than moving it, which leaves its submodules
   behind; `./deploy.py` builds JIGSAW from the `jigsaw-python` checkout
   as it is.  If it does not have this utility yet, merge the branch you
   have the utility from into the throw-away branch.  Never commit to the
   PR's own branch, and never push the throw-away branch.
2. With a baseline, you need the checkout of `main` that `polaris_main`
   names in the machine's settings, at the `main` that `init` pinned, with
   a load script for each of the machine's compilers that uses `main`'s
   shared environments.  Fast-forward it if it is behind, then run
   `git submodule update --init jigsaw-python`, and run
   `./deploy.py --compiler ...` there, with no Spack flags, if a load
   script is missing or `jigsaw-python` moved.  `setup` refuses a
   checkout whose `jigsaw-python` is not at its pin.  For MALI and FAnSSIE
   rows, it also needs its Albany load script: run `./deploy.py
   --compiler ... --with-albany` there too.  A `main` from before Albany load scripts had
   their own names has none; ask the requester for a baseline load script
   or permission to use `--no-baseline`.  If the prompt says the baseline is another commit,
   not `main`, make a worktree of that checkout at the commit instead,
   deploy it the same way, and pass `setup` its load script with
   `--baseline-load-script`.
3. Check `~/.config/polaris_pr_test.cfg` on the machine as the Omega
   utility's AGENTS.md says, including that `omega_repo` is on the same
   filesystem as `work_base`.
4. For MPAS-Ocean rows, the build initializes each checkout's
   E3SM-Project submodule, for MALI rows its MALI-Dev submodule and for
   FAnSSIE rows its FAnSSIE submodule, which `setup` initializes, and git
   keeps that clone, a gigabyte or more,
   in the Polaris clone the checkout belongs to.  So the PR's checkout and
   the one in `polaris_main` must belong to a Polaris clone on the same
   filesystem as `work_base` (scratch), not one in the home directory, or
   `setup` refuses.  A checkout whose submodule is already initialized is
   fine where it is.  If one is not, make the checkouts from a clone of
   E3SM-Project/polaris beside `work_base`, and tell the requester.

## Deploying

The requester tells you whether to deploy test environments, shared ones
or none, if they are already deployed.  The PR's checkout has no load
script yet, so source one from another checkout, such as the one on the
`[machines]` line; `deploy` runs `./deploy.py` in a clean login shell.
Source it from inside its own checkout, then change to the PR's: a load
script refuses to load in a checkout of another Polaris version.  Don't
`set -u` in a script that sources one, since its activation scripts read
unset variables.  In the PR's checkout, see what `deploy` would run:

```bash
polaris_update_test.py deploy --fork <fork> --branch <branch> \
    [--spack-path <test path on scratch>]
```

For the PR's MALI and FAnSSIE rows on the machine, `deploy` then runs
`./deploy.py --with-albany` in the same checkout, for the pairs the PR's
`deploy/albany_supported.txt` lists; it refuses a MALI or FAnSSIE row the
list leaves out, so tell the requester.  If the requester named a mache branch, add
`--mache-fork` and
`--mache-branch` (see [An unreleased mache](#an-unreleased-mache)).  With
permission, run it again with `--run`, under `nohup`, with its output in a
log under the machine's `work_base`.  It takes hours.  On Perlmutter,
one `deploy` deploys pm-cpu and then pm-gpu.  When it finishes, it says
whether each row has a load script that uses the new environments.  If
one does not, tell the requester.

### pm-gpu's environments with Albany

A login node runs out of memory building Albany for pm-gpu's GPUs, so
`deploy --run` does not build them there.  Until they are built, it
prints the `./deploy.py` command for them instead.  With permission:

1. Make a second checkout of the PR head on scratch, with
   `git worktree add --detach`, so the job does not change the PR's
   checkout while you work in it.
2. Write a batch script for one GPU node (`-C gpu`, the `regular` queue,
   the machine's GPU account, 5 hours) that exports `PIXI_HOME`,
   `PIXI_CACHE_DIR` and `RATTLER_CACHE_DIR` under `$PSCRATCH`, since
   compute nodes cannot lock files on CFS, then runs the printed command
   in the second checkout, with its output in a log under `work_base`,
   and ends with `echo DONE_EXIT=$?`.
3. Submit it, and poll that job ID until the log has its marker.
4. In the PR's checkout, run `deploy --run` again, without `--recreate`.
   It finds Albany built, so `./deploy.py` only writes the load script.

## Testing a machine's rows

Ask the requester up front for permission to submit, so that each row can
be submitted as soon as it is set up.

1. For each of the machine's compilers, in a clean shell with the PR
   checkout's load script for that compiler sourced:
   ```bash
   polaris_update_test.py setup --fork <fork> --branch <branch> --submit
   ```
   This sets up every row the load script tests, with its baseline from
   the checkout in `polaris_main`, using its load script for the same
   compiler, or for a compiler the PR renames, such as Aurora's
   `oneapi-ifx`, which becomes `intel`, its load script under the old
   name.  `--baseline-load-script` names another.  If `main` cannot run a
   row, ask the requester; with their permission, use
   `--no-baseline "<why>"` instead, a lowercase clause the report prints
   after "because".
   The suites' steps run at the same time with `polaris parallel`.  If
   the requester asks for them to run one at a time, with
   `polaris serial`, add `--serial`.
   The `setup`s for different compilers may run at the same time.
   MPAS-Ocean builds inside the checkout's E3SM-Project submodule, so a
   second MPAS-Ocean build waits for the first, and says so.
   For MALI and FAnSSIE rows, run `setup` again with the Albany load
   script sourced; MALI builds take turns in the MALI-Dev submodule, and
   FAnSSIE builds in the FAnSSIE submodule, the same way.  A FAnSSIE
   submodule checked out away from its pin is refused rather than moved.
2. When all of the machine's jobs have finished, write its comment, in a
   shell with one of the PR checkout's load scripts sourced:
   ```bash
   polaris_update_test.py report --fork <fork> --branch <branch> \
       --agent "<name>"
   ```
   Then read it, add notes, copy it to the requester's computer and post
   it, as the Omega utility's AGENTS.md says under Testing a row.  Post it
   with `polaris_update_test.py post --pr <number> <file>`.
3. Once it is posted, ask to clean up the machine, as the Omega utility's
   AGENTS.md says under Cleaning up.  This utility has no `cleanup` of
   its own; from the checkout on the `[machines]` line, run the Omega
   utility's, which also lists the throw-away `polaris-pr-test/<number>`
   worktrees, several gigabytes each and often in the home directory:
   ```bash
   ./utils/omega/pr_testing/omega_pr_test.py cleanup
   ```
   Remove it, with `--delete`, only with the requester's permission.

If a row cannot be run, add `--not-run "<reason>"` to `report`, which
reports the rows without results as not run.  Never use it for jobs that
are still running.  If none of a machine's rows can be run, report them
from the requester's computer, naming the kind of environment:

```bash
polaris_update_test.py report --fork <fork> --branch <branch> \
    --machine <machine> --spack shared --not-run "<reason>" \
    --agent "<name>"
```

## Handoff

The prompt `init` prints is the whole handoff for an agent on a machine
itself, such as Frontier.  It reads:

```
Test Polaris PR <number> from branch <branch> on <Polaris fork>, following
utils/polaris_update_testing/AGENTS.md.
```

With a baseline, it goes on:

```
The baseline runs from a second checkout of main on E3SM-Project/polaris.
```

With Claude Code's Remote Control on in both sessions, the initiator can
send this prompt, and later updates, to the agent on the machine itself,
and that agent can report back.  See [Talking with the
tester](../omega/pr_testing/AGENTS.md#talking-with-the-tester) in the
Omega utility's AGENTS.md, which applies here too.

The requester also tells that agent which kind of environment to deploy,
if any.

## When something fails

- **A deployment fails.**  Read its log, and see
  [Troubleshooting](../../docs/developers_guide/updating_spack/testing/troubleshooting.md).
  Tell the requester rather than deploying again with other options.
- **A row has no load script after deploying.**  Tell the requester.
- **Tasks differ from the baseline.**  The environments, the submodule
  updates and Polaris changes in the PR can each cause differences.  The
  report names the commits on both sides.  Say which tasks differ and what
  you think caused it.
- Otherwise, see the Omega utility's AGENTS.md.

`status --pr <number>` lists which rows have been reported, for each kind
of environment.
