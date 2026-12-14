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
        'hidden': [],
        'refuse': [],
    }

    def post_comment(repo, number, body_file):
        calls['posted'].append(number)
        return POSTED

    def update_comment(repo, comment_id, body_file):
        calls['updated'].append(comment_id)
        return f'{POSTED}-{comment_id}'

    def minimize_comment(node_id):
        if node_id in calls['refuse']:
            raise pr_test_github.GitHubError('not allowed')
        calls['hidden'].append(node_id)

    monkeypatch.setattr(pr_test_github, 'gh_usable', lambda: True)
    monkeypatch.setattr(pr_test_github, 'get_user', lambda: 'me')
    monkeypatch.setattr(
        pr_test_github, 'get_comments', lambda repo, number: calls['comments']
    )
    monkeypatch.setattr(pr_test_github, 'post_comment', post_comment)
    monkeypatch.setattr(pr_test_github, 'update_comment', update_comment)
    monkeypatch.setattr(pr_test_github, 'minimize_comment', minimize_comment)
    return calls


def test_post_without_an_earlier_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel'))
    github['comments'] = [
        _comment(1, 'me', 'Looks good to me'),
        _comment(2, 'me', _body(5, 'pm-cpu/gnu', 'pm-gpu/gnugpu')),
        _comment(3, 'me', _body(6, 'chrysalis/intel')),
        _comment(4, 'you', _body(5, 'chrysalis/intel')),
    ]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert (result.url, result.updated) == (POSTED, False)
    assert github['posted'] == [5]
    assert github['updated'] == []
    assert github['hidden'] == []


def test_post_stops_at_the_comment_for_the_same_head(github, tmp_path):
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

    result = pr_test_report.post_file(REPO, 5, path, PREFIX, update=True)
    assert (result.url, result.updated) == (f'{POSTED}-3', True)
    assert github['posted'] == []
    assert github['updated'] == [3]


def test_post_updates_the_lint_comment(github, tmp_path):
    path = _write(tmp_path, _body(5, 'lint'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel')),
        _comment(2, 'me', _body(5, 'lint')),
    ]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX, update=True)
    assert (result.url, result.updated) == (f'{POSTED}-2', True)


def test_post_a_new_head_hides_earlier_comments(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel', head='new'))
    both = _body(5, 'chrysalis/intel', 'pm-cpu/gnu', head='old')
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel', head='first')),
        _comment(2, 'me', _body(5, 'lint', head='old')),
        _comment(3, 'me', _body(5, 'chrysalis/intel', head='old')),
        _comment(4, 'me', both),
        _comment(5, 'you', _body(5, 'chrysalis/intel', head='old')),
        _comment(6, 'me', _body(6, 'chrysalis/intel', head='old')),
    ]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert (result.url, result.updated) == (POSTED, False)
    assert github['posted'] == [5]
    assert github['updated'] == []
    assert github['hidden'] == ['node-1', 'node-3']
    assert result.hidden == ['url-1', 'url-3']
    assert result.kept == ['url-4']
    assert result.not_hidden == []


def test_post_a_new_head_reports_comments_it_cannot_hide(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel', head='new'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel', head='old')),
    ]
    github['refuse'] = ['node-1']

    result = pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert github['posted'] == [5]
    assert result.hidden == []
    assert len(result.not_hidden) == 1
    assert result.not_hidden[0].startswith('url-1: ')
    assert 'Could not hide as outdated: url-1' in result.describe()


def test_post_update_replaces_a_comment_for_an_earlier_head(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel', head='new'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel', head='old')),
    ]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX, update=True)
    assert (result.url, result.updated) == (f'{POSTED}-1', True)
    assert github['posted'] == []
    assert github['hidden'] == []


def test_get_marker_machines():
    marker = pr_test_report.parse_marker(
        _body(5, 'pm-cpu/gnu', 'pm-gpu/gnugpu'), PREFIX
    )
    assert marker is not None
    assert pr_test_report.get_marker_machines(marker) == {'pm-cpu', 'pm-gpu'}


def _body(pr, *rows, head='abc'):
    entries = [
        {'row': row, 'status': 'complete', 'result': 'pass'} for row in rows
    ]
    marker = pr_test_report.make_marker(
        PREFIX, pr=pr, pr_head=head, rows=entries
    )
    return f'## Testing\n{marker}\n'


def _comment(comment_id, user, body):
    return {
        'id': comment_id,
        'node_id': f'node-{comment_id}',
        'user': user,
        'body': body,
        'url': f'url-{comment_id}',
    }


def _write(tmp_path, body):
    path = tmp_path / 'report.md'
    path.write_text(body)
    return str(path)
