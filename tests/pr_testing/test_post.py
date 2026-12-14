from typing import Any, Dict

import pr_test_github
import pr_test_report
import pytest

REPO = 'E3SM-Project/Omega'
PREFIX = 'omega-pr-test'
POSTED = 'https://github.com/E3SM-Project/Omega/pull/5#new'


@pytest.fixture
def github(monkeypatch):
    """A PR's comments, and the comments posted or updated on it"""
    calls: Dict[str, Any] = {
        'comments': [],
        'posted': [],
        'updated': [],
        'bodies': {},
        'refuse': [],
    }

    def post_comment(repo, number, body_file):
        calls['posted'].append(number)
        return POSTED

    def update_comment(repo, comment_id, body_file):
        if comment_id in calls['refuse']:
            raise pr_test_github.GitHubError('not allowed')
        calls['updated'].append(comment_id)
        with open(body_file, encoding='utf-8') as f:
            calls['bodies'][comment_id] = f.read()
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

    result = pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert (result.url, result.updated) == (POSTED, False)
    assert github['posted'] == [5]
    assert github['updated'] == []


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


def test_post_a_new_head_marks_earlier_comments(github, tmp_path):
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
    assert github['updated'] == [1, 3]
    assert result.outdated == ['url-1', 'url-3']
    assert result.kept == ['url-4']
    assert result.not_marked == []
    body = github['bodies'][3]
    marker = pr_test_report.parse_marker(body, PREFIX)
    assert marker is not None and marker['pr_head'] == 'old'
    assert body.index('-->') < body.index('**Outdated:**')
    assert '**Outdated:** these results are for old.' in body
    assert f'[newer results]({POSTED}) for new.' in body
    assert '<details>' in body and 'Earlier details' in body


def test_post_a_new_head_reports_comments_it_cannot_mark(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel', head='new'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel', head='old')),
    ]
    github['refuse'] = [1]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX)
    assert github['posted'] == [5]
    assert result.outdated == []
    assert len(result.not_marked) == 1
    assert result.not_marked[0].startswith('url-1: ')
    assert 'Could not mark as outdated: url-1' in result.describe()


def test_post_update_replaces_a_comment_for_an_earlier_head(github, tmp_path):
    path = _write(tmp_path, _body(5, 'chrysalis/intel', head='new'))
    github['comments'] = [
        _comment(1, 'me', _body(5, 'chrysalis/intel', head='old')),
    ]

    result = pr_test_report.post_file(REPO, 5, path, PREFIX, update=True)
    assert (result.url, result.updated) == (f'{POSTED}-1', True)
    assert github['posted'] == []
    assert github['updated'] == [1]
    assert '**Outdated:**' not in github['bodies'][1]


def test_mark_outdated_twice_links_the_newest_comment():
    body = _body(5, 'chrysalis/intel', head='first')
    second = pr_test_report.parse_marker(
        _body(5, 'chrysalis/intel', head='second'), PREFIX
    )
    third = pr_test_report.parse_marker(
        _body(5, 'chrysalis/intel', head='third'), PREFIX
    )
    assert second is not None and third is not None
    once = pr_test_report.mark_outdated(body, PREFIX, 'first', second, 'u2')
    twice = pr_test_report.mark_outdated(once, PREFIX, 'first', third, 'u3')
    assert twice.count('**Outdated:**') == 1
    assert twice.count('<details>') == 1
    assert '[newer results](u3) for third.' in twice
    assert 'u2' not in twice
    assert 'Earlier details' in twice


def test_commit_ref():
    sha = '0123456789abcdef0123456789abcdef01234567'
    assert pr_test_report.commit_ref(sha) == sha
    assert pr_test_report.commit_ref(sha, 'E3SM-Project/E3SM') == (
        f'[`0123456`](https://github.com/E3SM-Project/E3SM/commit/{sha})'
    )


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
    return f'## Testing\n{marker}\n\nEarlier details\n'


def _comment(comment_id, user, body):
    return {
        'id': comment_id,
        'user': user,
        'body': body,
        'url': f'url-{comment_id}',
    }


def _write(tmp_path, body):
    path = tmp_path / 'report.md'
    path.write_text(body)
    return str(path)
