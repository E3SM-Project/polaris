from typing import Any, Dict, List

import pr_test_github
import pr_test_report
import pytest

REPO = 'E3SM-Project/Omega'
PREFIX = 'omega-pr-test'
POSTED = 'https://github.com/E3SM-Project/Omega/pull/5#new'


@pytest.fixture
def github(monkeypatch):
    """A PR's comments, and the comments posted or updated on it"""
    calls: Dict[str, List[Any]] = {
        'comments': [],
        'posted': [],
        'updated': [],
    }

    def post_comment(repo, number, body_file):
        calls['posted'].append(number)
        return POSTED

    def update_comment(repo, comment_id, body_file):
        calls['updated'].append(comment_id)
        return f'{POSTED}-{comment_id}'

    monkeypatch.setattr(pr_test_github, 'gh_usable', lambda: True)
    monkeypatch.setattr(pr_test_github, 'get_user', lambda: 'me')
    monkeypatch.setattr(
        pr_test_github, 'get_comments', lambda repo, number: calls['comments']
    )
    monkeypatch.setattr(pr_test_github, 'post_comment', post_comment)
    monkeypatch.setattr(pr_test_github, 'update_comment', update_comment)
    return calls


def test_post_without_an_earlier_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel'))
    github['comments'] = [
        _comment(1, 'me', 'Looks good to me'),
        _comment(2, 'me', _body(5, 'pm-cpu/gnu', 'pm-gpu/gnugpu')),
        _comment(3, 'me', _body(6, 'chrysalis/intel')),
        _comment(4, 'you', _body(5, 'chrysalis/intel')),
    ]

    assert pr_test_report.post_file(REPO, 5, path, PREFIX) == (POSTED, False)
    assert github['posted'] == [5]
    assert github['updated'] == []


def test_post_stops_at_the_machine_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel'))
    earlier = _body(5, 'chrysalis/gnu', 'chrysalis/intel')
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel')),
        _comment(2, 'me', _body(5, 'lint')),
        _comment(3, 'me', earlier),
    ]

    with pytest.raises(pr_test_report.EarlierCommentError, match='--update'):
        pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert (tmp_path / 'report.earlier.md').read_text() == earlier
    assert github['posted'] == []
    assert github['updated'] == []


def test_post_updates_the_machine_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel')),
        _comment(2, 'me', _body(5, 'lint')),
        _comment(3, 'me', _body(5, 'chrysalis/gnu', 'chrysalis/intel')),
    ]

    assert pr_test_report.post_file(REPO, 5, path, PREFIX, update=True) == (
        f'{POSTED}-3',
        True,
    )
    assert github['posted'] == []
    assert github['updated'] == [3]


def test_post_updates_the_lint_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'lint'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel')),
        _comment(2, 'me', _body(5, 'lint')),
    ]

    assert pr_test_report.post_file(REPO, 5, path, PREFIX, update=True) == (
        f'{POSTED}-2',
        True,
    )


def test_get_marker_machines():
    marker = pr_test_report.parse_marker(
        _body(5, 'pm-cpu/gnu', 'pm-gpu/gnugpu'), PREFIX
    )
    assert marker is not None
    assert pr_test_report.get_marker_machines(marker) == {'pm-cpu', 'pm-gpu'}


def _body(pr, *rows):
    entries = [
        {'row': row, 'status': 'complete', 'result': 'pass'} for row in rows
    ]
    marker = pr_test_report.make_marker(PREFIX, pr=pr, rows=entries)
    return f'## Testing\n{marker}\n'


def _comment(comment_id, user, body):
    return {'id': comment_id, 'user': user, 'body': body, 'url': ''}


def _write(tmp_path, body):
    path = tmp_path / 'report.md'
    path.write_text(body)
    return str(path)
