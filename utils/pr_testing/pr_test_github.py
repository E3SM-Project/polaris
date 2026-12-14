"""
GitHub queries for the PR testing utilities.  They use the ``gh`` CLI
when it is installed and logged in, and otherwise GitHub's REST API, which
needs no login for a public repository.  Only posting or updating a
comment needs ``gh``.
"""

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from functools import lru_cache
from typing import Any, Dict, List, Optional

API_URL = 'https://api.github.com'

_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')

_FORK_OWNER = re.compile(r'github\.com[:/]([^/]+)/')

_MINIMIZE_COMMENT = (
    'mutation($id: ID!) { minimizeComment(input: {subjectId: $id, '
    'classifier: OUTDATED}) { minimizedComment { isMinimized } } }'
)


class GitHubError(Exception):
    """A query failed, or a comment cannot be posted without ``gh``"""


def gh(args: List[str]) -> str:
    """
    Run a ``gh`` command and return its output

    Parameters
    ----------
    args : list of str
        The arguments to ``gh``

    Returns
    -------
    output : str
        The command's standard output
    """
    if shutil.which('gh') is None:
        raise GitHubError('The GitHub CLI, gh, is not on PATH.')
    result = subprocess.run(['gh'] + args, capture_output=True, text=True)
    if result.returncode != 0:
        raise GitHubError(f'"gh {" ".join(args)}" failed:\n{result.stderr}')
    return result.stdout


@lru_cache(maxsize=None)
def gh_usable() -> bool:
    """Whether ``gh`` is installed and logged in"""
    if shutil.which('gh') is None:
        return False
    result = subprocess.run(
        ['gh', 'auth', 'status'], capture_output=True, text=True
    )
    return result.returncode == 0


def api_get(path: str) -> List[Any]:
    """
    Get a GitHub REST API path without ``gh``, following pages

    A token in ``GH_TOKEN`` or ``GITHUB_TOKEN`` is used if one is set,
    which raises the rate limit; none is needed for a public repository.

    Parameters
    ----------
    path : str
        The path below the API's URL, with any query

    Returns
    -------
    pages : list
        The decoded JSON of each page, in order
    """
    url: Optional[str] = f'{API_URL}/{path}'
    headers = {'Accept': 'application/vnd.github+json'}
    token = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:
        headers['Authorization'] = f'Bearer {token}'
    pages = []
    while url is not None:
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                pages.append(json.loads(response.read().decode('utf-8')))
                link = response.headers.get('Link', '')
        except urllib.error.HTTPError as exc:
            raise GitHubError(
                f'GitHub API request {url} failed: {exc.code} {exc.reason}.'
                f'  If it is a rate limit, wait or set GH_TOKEN.'
            ) from exc
        except urllib.error.URLError as exc:
            raise GitHubError(
                f'GitHub API request {url} failed: {exc.reason}'
            ) from exc
        match = _NEXT_LINK.search(link)
        url = match.group(1) if match else None
    return pages


def get_pull_request(repo: str, number: int) -> Dict[str, Any]:
    """
    Get a pull request's state, head and base

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    number : int
        The pull request number

    Returns
    -------
    pull_request : dict
        ``state``, ``isDraft``, ``title``, ``url``, ``headRefOid``,
        ``baseRefName`` and ``updatedAt``, an ISO 8601 time
    """
    if gh_usable():
        fields = 'state,isDraft,title,url,headRefOid,baseRefName,updatedAt'
        output = gh(['pr', 'view', str(number), '-R', repo, '--json', fields])
        return json.loads(output)

    (pr,) = api_get(f'repos/{repo}/pulls/{number}')
    if pr['state'] == 'open':
        state = 'OPEN'
    elif pr.get('merged_at'):
        state = 'MERGED'
    else:
        state = 'CLOSED'
    return {
        'state': state,
        'isDraft': pr['draft'],
        'title': pr['title'],
        'url': pr['html_url'],
        'headRefOid': pr['head']['sha'],
        'baseRefName': pr['base']['ref'],
        'updatedAt': pr['updated_at'],
    }


def get_user() -> str:
    """The login of the GitHub user ``gh`` is logged in as"""
    return gh(['api', 'user', '--jq', '.login']).strip()


def get_requester(fork: Optional[str]) -> str:
    """
    The requester's GitHub user: the owner of their fork, or the user
    ``gh`` is logged in as

    Parameters
    ----------
    fork : str, optional
        The URL of the requester's fork

    Returns
    -------
    user : str
        The GitHub user
    """
    match = _FORK_OWNER.search(fork or '')
    if match is not None:
        return match.group(1)
    if gh_usable():
        return get_user()
    raise GitHubError(
        'The requester comes from "fork" in the config file, or from gh '
        'when it is logged in, and neither is available.'
    )


def get_comment_bodies(repo: str, number: int) -> List[str]:
    """The bodies of all comments on a pull request, oldest first"""
    return [
        item['body'] or ''
        for item in _get_items(f'repos/{repo}/issues/{number}/comments')
    ]


def get_open_pull_request_texts(repo: str) -> Dict[int, List[str]]:
    """
    Everything written on each open pull request: its description,
    comments, reviews and review comments

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    Returns
    -------
    texts : dict of int to list of str
        The texts of each open pull request, by number
    """
    texts = {}
    for pr in _get_items(f'repos/{repo}/pulls?state=open'):
        number = pr['number']
        items = [pr]
        for path in [
            f'repos/{repo}/issues/{number}/comments',
            f'repos/{repo}/pulls/{number}/reviews',
            f'repos/{repo}/pulls/{number}/comments',
        ]:
            items.extend(_get_items(path))
        texts[number] = [item['body'] or '' for item in items]
    return texts


def post_comment(repo: str, number: int, body_file: str) -> str:
    """
    Post a comment on a pull request, which needs ``gh``, logged in

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    number : int
        The pull request number

    body_file : str
        A file with the comment's body

    Returns
    -------
    url : str
        The URL of the new comment
    """
    if not gh_usable():
        raise GitHubError(
            f'Posting needs gh, logged in, which is not available here, so '
            f'nothing was posted.  The comment is in {body_file}; post it '
            f'on {repo}#{number} by hand.'
        )
    output = gh(
        [
            'pr',
            'comment',
            str(number),
            '-R',
            repo,
            '--body-file',
            body_file,
        ]
    )
    return output.strip()


def get_comments(repo: str, number: int) -> List[Dict[str, Any]]:
    """
    The comments on a pull request, oldest first

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    number : int
        The pull request number

    Returns
    -------
    comments : list of dict
        Each comment's ``id``, ``node_id`` (its GraphQL ID), ``body``,
        ``url`` and the ``user`` who wrote it
    """
    return [
        {
            'id': item['id'],
            'node_id': item.get('node_id', ''),
            'body': item['body'] or '',
            'url': item.get('html_url', ''),
            'user': (item.get('user') or {}).get('login', ''),
        }
        for item in _get_items(f'repos/{repo}/issues/{number}/comments')
    ]


def update_comment(repo: str, comment_id: int, body_file: str) -> str:
    """
    Replace the body of a comment, which needs ``gh``, logged in as the
    comment's author

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    comment_id : int
        The comment's ID

    body_file : str
        A file with the comment's new body

    Returns
    -------
    url : str
        The URL of the comment
    """
    if not gh_usable():
        raise GitHubError(
            f'Updating a comment needs gh, logged in, which is not '
            f'available here, so nothing was changed.  The comment is in '
            f'{body_file}.'
        )
    output = gh(
        [
            'api',
            '-X',
            'PATCH',
            f'repos/{repo}/issues/comments/{comment_id}',
            '-F',
            f'body=@{body_file}',
            '--jq',
            '.html_url',
        ]
    )
    return output.strip()


def minimize_comment(node_id: str) -> None:
    """
    Hide a comment as outdated, which needs ``gh``, logged in as the
    comment's author or someone with write access.  GitHub collapses it
    behind an "outdated" label, and anyone can still expand it.

    Parameters
    ----------
    node_id : str
        The comment's GraphQL ID, its ``node_id`` in the REST API
    """
    if not gh_usable():
        raise GitHubError(
            'Hiding a comment needs gh, logged in, which is not available '
            'here, so nothing was hidden.'
        )
    gh(
        [
            'api',
            'graphql',
            '-f',
            f'query={_MINIMIZE_COMMENT}',
            '-f',
            f'id={node_id}',
        ]
    )


def get_check_runs(repo: str, sha: str) -> List[Dict[str, Any]]:
    """
    The check runs on a commit

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    sha : str
        The commit

    Returns
    -------
    check_runs : list of dict
        Each run's ``name``, ``status``, ``conclusion``, ``id`` and
        ``html_url``
    """
    keys = ['name', 'status', 'conclusion', 'id', 'html_url']
    if not gh_usable():
        pages = api_get(f'repos/{repo}/commits/{sha}/check-runs?per_page=100')
        return [
            {key: run[key] for key in keys}
            for page in pages
            for run in page['check_runs']
        ]
    output = gh(
        [
            'api',
            '--paginate',
            f'repos/{repo}/commits/{sha}/check-runs',
            '--jq',
            '.check_runs[] | {name, status, conclusion, id, html_url} | @json',
        ]
    )
    return [json.loads(line) for line in output.splitlines() if line]


def get_job_steps(repo: str, job_id: int) -> List[Dict[str, Any]]:
    """
    The steps of a GitHub Actions job, whose id is that of its check run

    Parameters
    ----------
    repo : str
        The repository, such as ``E3SM-Project/Omega``

    job_id : int
        The job

    Returns
    -------
    steps : list of dict
        Each step's ``name`` and ``conclusion``
    """
    if not gh_usable():
        (job,) = api_get(f'repos/{repo}/actions/jobs/{job_id}')
        return [
            {'name': step['name'], 'conclusion': step['conclusion']}
            for step in job['steps']
        ]
    output = gh(
        [
            'api',
            f'repos/{repo}/actions/jobs/{job_id}',
            '--jq',
            '.steps[] | {name, conclusion} | @json',
        ]
    )
    return [json.loads(line) for line in output.splitlines() if line]


def _get_items(path: str) -> List[Dict[str, Any]]:
    """The items of a GitHub API list, from every page"""
    separator = '&' if '?' in path else '?'
    if not gh_usable():
        pages = api_get(f'{path}{separator}per_page=100')
        return [item for page in pages for item in page]
    output = gh(
        [
            'api',
            '--paginate',
            f'{path}{separator}per_page=100',
            '--jq',
            '.[] | @json',
        ]
    )
    return [json.loads(line) for line in output.splitlines() if line]
