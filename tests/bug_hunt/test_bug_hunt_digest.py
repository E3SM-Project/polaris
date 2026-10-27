from typing import Any, Dict

from bug_hunt_digest import build_digest, hold_line, rank
from bug_hunt_ledger import Finding, Key, Occurrence


def _finding(
    finding_id,
    priority,
    rows=(),
    created='2026-10-20',
    confidence='measured',
    **fields,
):
    finding = Finding(
        id=finding_id,
        keys=[Key(f'test-{finding_id}', 'run', None)],
        created=created,
        source='coupled',
        owner='omega',
        claim=f'Claim of {finding_id}',
        priority=priority,
        confidence=confidence,
        **fields,
    )
    finding.occurrences = [
        Occurrence(
            test=f'test-{finding_id}',
            row=row,
            source='coupled',
            first_failed='2026-10-07',
        )
        for row in rows
    ]
    return finding


def _findings(*items):
    return {item.id: item for item in items}


def test_rank_by_priority_then_rows_then_age():
    old = _finding('old', 'P2', rows=['a/x'], created='2026-10-01')
    wide = _finding('wide', 'P2', rows=['a/x', 'b/y'], created='2026-10-20')
    young = _finding('young', 'P2', rows=['a/x'], created='2026-10-21')
    urgent = _finding('urgent', 'P1', created='2026-10-25')

    assert [item.id for item in rank([young, old, wide, urgent])] == [
        'urgent',
        'wide',
        'old',
        'young',
    ]


def test_confidence_breaks_ties_before_the_id():
    # findings from one hunt share their age, so their IDs used to decide
    inferred = _finding('a-inferred', 'P3', confidence='inferred')
    measured = _finding('b-measured', 'P3', confidence='measured')

    assert [item.id for item in rank([inferred, measured])] == [
        'b-measured',
        'a-inferred',
    ]


def test_the_limit_holds_but_every_p1_is_shown():
    findings = _findings(
        *[_finding(f'p1-{index}', 'P1') for index in range(3)],
        *[_finding(f'p2-{index}', 'P2') for index in range(4)],
    )
    digest = build_digest(findings, limit=4, day='2026-10-27', header=[])

    assert digest.decisions == ['p1-0', 'p1-1', 'p1-2', 'p2-0']
    assert '3 more at P2' in digest.text


def test_p1_findings_beyond_the_limit_are_still_shown():
    p1 = [_finding(f'p1-{index}', 'P1') for index in range(7)]
    findings = _findings(*p1)
    digest = build_digest(findings, limit=5, day='2026-10-27', header=[])

    assert len(digest.decisions) == 7


def test_findings_of_one_theme_share_one_decision():
    # on 2026-11-12 the digest showed a P4 for a batch and hid its three P3
    # partners among the findings not shown
    findings = _findings(
        _finding('a', 'P2'),
        _finding('b', 'P4', theme='vertical advection', where='VertCoord.cpp'),
        _finding('c', 'P3', theme='vertical advection', where='VertAdv.cpp:9'),
        _finding('d', 'P3', theme='vertical advection', where='VertAdv.cpp'),
        _finding(
            'e', 'P4', theme='vertical advection', confidence='speculative'
        ),
    )
    digest = build_digest(findings, limit=5, day='2026-11-12', header=[])

    assert digest.decisions == ['a']
    assert digest.batched == ['c', 'd', 'b']
    text = digest.text
    assert (
        '2. **Batch: vertical advection in Omega.** Starts "Clean-up: '
        'vertical advection" in E3SM-Project/Omega. All 3 are in '
        '`VertAdv.cpp`, `VertCoord.cpp`.'
    ) in text
    assert '   - **Claim of c.** P3, measured. (c)' in text
    assert '     - In `VertAdv.cpp:9`.' in text
    assert '   - **Claim of b.** P4, measured. (b)' in text
    assert 'Proposed: **batch all**' in text
    assert 'For clean-up batches' not in text
    assert '1 speculative' in text


def test_a_batch_counts_as_one_decision():
    findings = _findings(
        _finding('a', 'P2'),
        _finding('b', 'P2'),
        *[_finding(f'p3-{index}', 'P3', theme='frazil') for index in range(4)],
        _finding('c', 'P3', created='2026-10-21'),
    )
    digest = build_digest(findings, limit=3, day='2026-11-12', header=[])

    assert digest.decisions == ['a', 'b']
    assert digest.batched == [f'p3-{index}' for index in range(4)]
    assert '1 more at P3' in digest.text


def test_a_batch_ranks_by_its_most_pressing_finding():
    findings = _findings(
        _finding('p3', 'P3', rows=['a/x']),
        _finding('p4-old', 'P4', theme='frazil', created='2026-10-01'),
        _finding('p3-themed', 'P3', theme='frazil', rows=['a/x', 'b/y']),
    )
    digest = build_digest(findings, limit=5, day='2026-11-12', header=[])

    assert digest.batched == ['p3-themed', 'p4-old']
    assert digest.decisions == ['p3']
    assert digest.text.index('Batch: frazil') < digest.text.index(
        'Claim of p3.'
    )


def test_a_finding_with_no_partner_is_an_issue_of_its_own():
    findings = _findings(
        _finding('a', 'P4', theme='vertical advection', proposed='batch'),
        _finding('b', 'P3', theme='frazil'),
        _finding('c', 'P2', theme='frazil'),
    )
    digest = build_digest(findings, limit=5, day='2026-11-12', header=[])

    # a P2 is never batched, so the P3 in its theme has no partner
    assert digest.batched == []
    assert digest.decisions == ['c', 'b', 'a']
    assert (
        'Proposed: **file (an issue in E3SM-Project/Omega, `priority: '
        'low`), since nothing else in vertical advection is waiting**'
    ) in digest.text


def test_a_finding_whose_partner_is_an_open_batch_joins_it():
    in_batch = _finding('old', 'P3', theme='frazil')
    in_batch.status = 'batched'
    in_batch.links = ['E3SM-Project/Omega#662']
    findings = _findings(in_batch, _finding('new', 'P3', theme='frazil'))
    digest = build_digest(findings, limit=5, day='2026-11-12', header=[])

    assert digest.batched == ['new']
    assert (
        '1. **Batch: frazil in Omega.** Joins "Clean-up: frazil", '
        'E3SM-Project/Omega#662.'
    ) in digest.text


def test_untriaged_and_decided_findings_are_left_out():
    findings = _findings(
        _finding('new', None),
        _finding('filed', 'P1', status='tracked'),
        _finding('open', 'P3', proposed='batch', theme='logging'),
    )
    digest = build_digest(findings, limit=5, day='2026-10-27', header=['H.'])

    assert digest.decisions == ['open']
    assert digest.untriaged == ['new']
    assert digest.text.startswith('## Bug hunt 2026-10-27\n\nH.\n')
    # a P3 with no partner in its theme is an issue of its own
    assert 'since nothing else in logging is waiting**.' in digest.text
    assert '1 not yet triaged; 1 tracked bugs unchanged.' in digest.text


def test_a_decision_says_where_and_since_when():
    finding = _finding(
        'x',
        'P1',
        rows=['chrysalis/intel', 'pm-cpu/gnu'],
        merged_between=['E3SM-Project/Omega#512'],
        dig='a debug build, about a node-hour',
        severity='S1',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert (
        '1. **Claim of x.**\n'
        '   P1, omega, measured; S1, wrong or lost results. (x)\n'
        '   - Fails on chrysalis/intel, pm-cpu/gnu since 2026-10-07. Merged '
        'in between: E3SM-Project/Omega#512.\n'
        '   - Proposed: **file (an issue in E3SM-Project/Omega, `priority: '
        'high`)**. Or: batch, log, dismiss, dig (a debug build, about a '
        'node-hour).\n'
    ) in digest.text


def test_a_decision_shows_the_case_for_it():
    evidence = (
        'The count is restored as the fill value,\n'
        'so the mean is wrong.\n'
        '\n'
        'TimeMeanOp.h:402\n'
        '   NumAccum = NumAccumData(0);\n'
    )
    finding = _finding(
        'x',
        'P2',
        where='TimeMeanOp.h:402',
        evidence=evidence,
        expected='A fresh averaging period',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert (
        '   - In `TimeMeanOp.h:402`.\n'
        '   - Evidence: The count is restored as the fill value, so the mean '
        'is wrong.\n'
        '   - Expected: A fresh averaging period.\n'
    ) in digest.text
    assert 'NumAccumData' not in digest.text


def test_long_evidence_is_cut_short():
    finding = _finding('x', 'P2', evidence=' '.join(['word'] * 400))
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    line = next(
        line for line in digest.text.splitlines() if 'Evidence:' in line
    )
    assert line.endswith('word ...')
    assert len(line) < 650


def test_a_proposed_dig_states_its_cost():
    finding = _finding('x', 'P2', proposed='dig', dig='one debug build')
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert (
        'Proposed: **dig (one debug build)**. Or: file (an issue in '
        'E3SM-Project/Omega, `priority: medium`), batch,'
    ) in digest.text


def test_an_owner_without_a_repository_is_asked_for_one():
    finding = _finding('x', 'P2')
    finding.owner = 'environment'
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert 'Proposed: **file (in a repository you name)**.' in digest.text


def test_missing_rows_name_the_rows():
    finding = _finding('x', 'P2', rows=['pm-gpu/gnugpu'])
    finding.keys = [Key('ctest nightly', 'missing', 'stopped reporting')]
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert '   - Rows: pm-gpu/gnugpu.\n' in digest.text


def test_changes_to_tracked_bugs_are_listed_once():
    finding = _finding(
        'x',
        'P1',
        name='PEM comparisons on CPUs',
        status='tracked',
        links=['E3SM-Project/Omega#626'],
        changed='now fails on pm-cpu/gnu too',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-27', header=[]
    )

    assert (
        '- PEM comparisons on CPUs (E3SM-Project/Omega#626): now fails on '
        'pm-cpu/gnu too.' in digest.text
    )
    assert '0 tracked bugs unchanged' in digest.text


def test_a_priority_set_by_hand_shows_its_note():
    finding = _finding(
        'hand',
        'P3',
        severity='S1',
        confidence='inferred',
        priority_note='only with a non-default option',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-10-30', header=[]
    )

    assert (
        'Priority set by hand (the rubric gives P2): only with a '
        'non-default option.'
    ) in digest.text


def test_rows_on_hold_are_noted_in_one_line():
    holds: Dict[str, Dict[str, Any]] = {
        'frontier/craygnu': {'reason': 'out of hours.', 'since': '2026-10-30'},
        'frontier/craycray': {'reason': 'out of hours', 'since': '2026-10-30'},
        'pm-gpu/gnugpu': {'reason': 'a new driver', 'since': '2026-10-29'},
        'pm-cpu/gnu': {
            'reason': 'out of hours',
            'since': '2026-10-30',
            'sources': ['coupled'],
        },
    }

    assert hold_line(holds) == (
        'On hold: pm-gpu/gnugpu since 2026-10-29, a new driver; '
        'frontier/craycray, frontier/craygnu, pm-cpu/gnu (coupled) since '
        '2026-10-30, out of hours.'
    )


def test_a_finding_outside_v4_says_what_it_depends_on():
    finding = _finding(
        'langmuir',
        'P3',
        severity='S1',
        confidence='inferred',
        outside_v4='langmuir',
    )
    entries = {
        'langmuir': {
            'description': 'Langmuir turbulence',
            'source': 'E3SM-Project/Omega#652',
            'since': '2026-10-30',
        }
    }
    digest = build_digest(
        _findings(finding),
        limit=5,
        day='2026-10-30',
        header=[],
        outside_v4=entries,
    )

    assert (
        'Outside E3SM v4: Langmuir turbulence (E3SM-Project/Omega#652).'
    ) in digest.text


def test_a_decision_is_headed_by_the_findings_name_and_claim():
    finding = _finding('F-1', 'P2', rows=['a/x'], name='sea ice runs short')
    digest = build_digest(
        _findings(finding), limit=5, day='2026-11-11', header=[]
    )
    assert '1. **sea ice runs short: Claim of F-1.**' in digest.text


def test_a_tracked_finding_closed_upstream_is_listed():
    finding = _finding(
        'F-2',
        'P1',
        name='PEM comparisons on CPUs',
        status='tracked',
        links=['E3SM-Project/Omega#626'],
        closed_upstream='2026-10-27',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-11-11', header=[]
    )
    assert '### Closed upstream, not failing since' in digest.text
    assert (
        '- PEM comparisons on CPUs (E3SM-Project/Omega#626): closed by '
        '2026-10-27. (F-2)' in digest.text
    )
    assert '0 tracked bugs unchanged' in digest.text


def test_an_ended_failure_says_since_when_and_what_merged():
    finding = _finding(
        'F-3',
        'P2',
        rows=['a/x'],
        ended='2026-11-08',
        ended_between=['E3SM-Project/Omega#643'],
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-11-11', header=[]
    )
    assert 'Ended: it passes since 2026-11-08' in digest.text
    assert 'Merged before it passed: E3SM-Project/Omega#643.' in digest.text


def test_a_dig_that_waits_is_counted_not_asked():
    finding = _finding(
        'F-4',
        'P1',
        rows=['a/x'],
        status='digging',
        waiting_for="Perlmutter's maintenance to end",
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-11-11', header=[]
    )
    assert digest.decisions == []
    assert "1 dig waiting for Perlmutter's maintenance to end." in digest.text


def test_a_finding_this_hunt_did_not_check_says_so():
    checked = _finding('F-5', 'P1', rows=['a/x'], checked='2026-11-11')
    stale = _finding('F-6', 'P1', rows=['a/x'], checked='2026-11-02')
    never = _finding('F-7', 'P1', rows=['a/x'])
    digest = build_digest(
        _findings(checked, stale, never),
        limit=5,
        day='2026-11-11',
        header=[],
        checked={'F-5'},
    )
    text = digest.text
    checked_part = text[text.index('(F-5)') : text.index('(F-6)')]
    assert 'Not checked this hunt' not in checked_part
    assert 'Not checked this hunt; last checked 2026-11-02.' in text
    assert 'Not checked this hunt, and no check is recorded.' in text


def test_a_dig_this_hunt_did_not_check_is_named_not_counted():
    # a dig can sit waiting long after what it waits for has resolved
    stale = _finding(
        'F-8',
        'P2',
        rows=['a/x'],
        name='Frontier nightlies stopped reporting',
        status='digging',
        waiting_for='an answer from the cron owner',
        checked='2026-11-12',
    )
    digest = build_digest(
        _findings(stale), limit=5, day='2026-11-30', header=[], checked=set()
    )
    assert '1 dig waiting for' not in digest.text
    assert (
        '"Frontier nightlies stopped reporting" waits for an answer from '
        'the cron owner, but not checked this hunt; last checked 2026-11-12.'
    ) in digest.text


def test_only_checked_tracked_bugs_count_as_unchanged():
    seen = _finding('F-9', 'P2', status='tracked')
    unseen = _finding('F-10', 'P2', status='tracked')
    digest = build_digest(
        _findings(seen, unseen),
        limit=5,
        day='2026-11-30',
        header=[],
        checked={'F-9'},
    )
    assert (
        '1 tracked bugs unchanged; 1 tracked bugs not rechecked this hunt.'
    ) in digest.text


def test_batches_ready_to_close_are_listed():
    digest = build_digest(
        {},
        limit=5,
        day='2026-11-11',
        header=[],
        ready_to_close=['E3SM-Project/polaris#964'],
    )
    assert '### Batches ready to close' in digest.text
    assert '- E3SM-Project/polaris#964' in digest.text


def test_a_batched_finding_whose_line_is_done_is_closed_upstream():
    finding = _finding(
        'F-5',
        'P3',
        name='ice-shelf 2D tasks break without the FAnSSIE branch',
        status='batched',
        links=['E3SM-Project/polaris#964'],
        closed_upstream='2026-11-12',
    )
    digest = build_digest(
        _findings(finding), limit=5, day='2026-11-12', header=[]
    )
    assert '### Closed upstream, not failing since' in digest.text
    assert 'ice-shelf 2D tasks break without the FAnSSIE branch' in (
        digest.text
    )
