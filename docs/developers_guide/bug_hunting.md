(dev-bug-hunting)=

# Hunting for bugs

The utility in `utils/bug_hunt` finds bugs in Omega and Polaris, checks them
against the issues and pull requests that already track them, ranks them,
and asks a developer for a few decisions at a time.  It is run by an AI
agent at a developer's request; nothing runs on a schedule.  Its `README.md`
describes the commands, and its `AGENTS.md` holds the instructions agents
follow.

A hunt can read the nightly results on
[CDash](https://my.cdash.org/index.php?project=omega): the CTests and the
`omega_nightly` suite from the cron jobs in `cron-scripts`, and the coupled
`e3sm_omega_developer` tests.  It can also read Polaris and CIME runs on
disk, run tests that do not run regularly, and review Omega and Polaris
code that no review has read yet.  Only `omega_pr` and `omega_nightly` run regularly
with Omega, so the `omega_hunt` and `omega_hunt_long` suites hold tasks that
exercise what those two do not, including tasks that are known to fail.

Each finding is kept in a ledger, a git repository with a YAML file for each
finding.  A failure seen on several machines or nights is one finding, and
each finding has a short name in plain words, such as "coupled answers
change with the processor layout", which is how hunts refer to it.  The
agent links each finding to any issue that tracks it, gives it an owner
(Omega, Polaris, the rest of E3SM or the machine environment) and a priority,
and writes a digest of at most five decisions.  The developer answers each
with one word: `file` it as an issue, `batch` it with similar small bugs in
a clean-up issue, `log` it in the ledger, `dismiss` it, or `dig` further.
Nothing is posted to GitHub without the developer's permission.  A machine
that stops reporting for a reason that is not a bug, such as an allocation
out of compute hours, can be put on hold with `bug_hunt.py hold`, for all
of its builds or only some kinds (`--source`), and the harvest takes it off
hold when it reports again.  The digest calls a finding open only if the
hunt checked it, through the harvest, a refresh of its links or a check the
agent records; otherwise it says when the finding was last checked.  Omega
bugs that matter only for features or options outside E3SM v4, listed with
`bug_hunt.py outside-v4`, rank one level lower.

To start, the developer clones the ledger repository, names it in a
`[bug_hunt]` section of `~/.config/polaris_pr_test.cfg`, and asks an agent
in a Polaris checkout something like:

```
Hunt Omega bugs following utils/bug_hunt/AGENTS.md: harvest since the
last hunt, then triage.
```

Each hunt keeps its own record in the ledger, named by its date and its
number that day, so that two hunts on one day do not mix their decisions;
`bug_hunt.py start` begins one.

Agents doing other work use the same utility to set aside bugs that do not
block their task, with `bug_hunt.py park`, as the Polaris `AGENTS.md` says.
A bug that blocks the task is fixed as part of it.
