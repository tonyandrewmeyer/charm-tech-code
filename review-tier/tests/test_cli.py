# Copyright 2026 Canonical Ltd.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""The console script and the REST client, with the network replaced."""

from __future__ import annotations

import json

import pytest
from conftest import fixture, make_pr

from charm_tech_code.review_tier import _cli, _github


@pytest.fixture
def summary(tmp_path, monkeypatch):
    path = tmp_path / 'summary.md'
    monkeypatch.setenv('GITHUB_STEP_SUMMARY', str(path))
    monkeypatch.setenv('GITHUB_REPOSITORY', 'canonical/charmlint')
    return path


def run(monkeypatch, config, pr, approved):
    monkeypatch.setattr(_github, 'load', lambda gh, number: (pr, config, approved))
    return _cli.main(['2900'])


def test_one_approval(monkeypatch, config, summary, capsys):
    pr = make_pr(['src/charmlint/_linter.py'])
    assert run(monkeypatch, config, pr, ['dwilding']) == 0
    text = summary.read_text()
    assert 'review-tier: No second review needed, 1 approval needed' in text
    assert 'Current approvals: 1 (@dwilding)' in text
    assert '::error' not in capsys.readouterr().out


def test_two_approvals_needed(monkeypatch, config, summary, capsys):
    pr = make_pr(['src/charmlint/_cli.py'])
    assert run(monkeypatch, config, pr, ['dwilding']) == 1
    assert 'review-tier: Second review requested, 2 approvals needed' in summary.read_text()
    out = capsys.readouterr().out
    assert '::error title=review-tier::1 of 2 approvals.' in out
    assert '`src/charmlint/_cli.py`' in out


def test_two_approvals_given(monkeypatch, config, summary, capsys):
    pr = make_pr(['src/charmlint/_cli.py'])
    assert run(monkeypatch, config, pr, ['dwilding', 'tromai']) == 0
    assert 'Current approvals: 2 (@dwilding, @tromai)' in summary.read_text()
    assert '::error' not in capsys.readouterr().out


def test_no_approvals(monkeypatch, config, summary):
    assert run(monkeypatch, config, make_pr(), []) == 1
    assert 'nobody yet' in summary.read_text()


@pytest.mark.parametrize(
    ('commits', 'files', 'expected'),
    [
        (1, 3001, 'GitHub lists only 1 of the 1 commits and 3000 of the 3001 files in this PR'),
        (
            300,
            3000,
            'GitHub lists only 250 of the 300 commits and 3000 of the 3000 files in this PR',
        ),
        (250, 3000, None),
    ],
)
def test_load_incomplete_lists(monkeypatch, commits, files, expected):
    """A PR with more commits or files than GitHub lists is marked incomplete."""
    gh = _github.GitHub('o/r', None)
    pr = {
        'user': {'login': 'tonyandrewmeyer'},
        'labels': [],
        'base': {'ref': 'main', 'sha': 'b' * 40},
        'head': {'ref': 'x', 'sha': 'h' * 40},
        'additions': 1,
        'deletions': 0,
        'commits': commits,
        'changed_files': files,
    }
    lists = {
        'issues/1/timeline': [],
        'pulls/1/commits': [{'sha': f'{i:040}'} for i in range(min(commits, 250))],
        'pulls/1/files': [{'filename': f'tests/{i}.py'} for i in range(3000)],
        'pulls/1/reviews': [],
    }
    monkeypatch.setattr(gh, 'get', lambda path: pr)
    monkeypatch.setattr(gh, 'paged', lambda path: lists[path])
    monkeypatch.setattr(gh, 'file', lambda path, ref: fixture('review-tier-charmlint.toml'))
    request, _, _ = _github.load(gh, 1)
    assert request.incomplete == expected


def test_paged_follows_links(monkeypatch):
    gh = _github.GitHub('canonical/charmlint', 'token')
    pages = {
        'https://api.github.com/repos/canonical/charmlint/x?per_page=100': (
            [1, 2],
            '<https://next.example/page2>; rel="next", <https://last>; rel="last"',
        ),
        'https://next.example/page2': ([3], ''),
    }
    monkeypatch.setattr(
        gh, '_open', lambda url, accept: (json.dumps(pages[url][0]).encode(), pages[url][1])
    )
    assert gh.paged('x') == [1, 2, 3]


def test_load(monkeypatch, config):
    """`load` reads the config from the base branch and the timeline's labels."""
    gh = _github.GitHub('o/r', None)
    pr = {
        'title': 't',
        'user': {'login': 'tonyandrewmeyer'},
        'labels': [{'name': 'docs'}],
        'base': {'ref': 'main', 'sha': 'b' * 40},
        'head': {'ref': 'x', 'sha': 'h' * 40},
        'additions': 3,
        'deletions': 4,
        'commits': 1,
        'changed_files': 1,
    }
    lists = {
        'issues/1/timeline': [
            {'event': 'labeled', 'label': {'name': 'full-review'}},
            {'event': 'unlabeled', 'label': {'name': 'full-review'}},
        ],
        'pulls/1/commits': [
            {'sha': 'c' * 40, 'author': None, 'committer': None, 'commit': {'message': 'm'}}
        ],
        'pulls/1/files': [{'filename': 'tests/a.py', 'previous_filename': 'src/a.py'}],
        'pulls/1/reviews': [
            {'user': {'login': 'dwilding', 'type': 'User'}, 'state': 'APPROVED'},
            {'user': {'login': 'stranger', 'type': 'User'}, 'state': 'APPROVED'},
        ],
    }
    files = []

    def file(path, ref):
        files.append((path, ref))
        return fixture('review-tier-charmlint.toml')

    gets = {
        'pulls/1': pr,
        f'compare/{"b" * 40}...{"h" * 40}': {'merge_base_commit': {'sha': 'm' * 40}},
    }
    monkeypatch.setattr(gh, 'get', lambda path: gets[path])
    monkeypatch.setattr(gh, 'paged', lambda path: lists[path])
    monkeypatch.setattr(gh, 'file', file)
    request, loaded, approved = _github.load(gh, 1)
    assert files == [('.github/review-tier.toml', 'main')]
    assert loaded == config
    assert approved == ['dwilding']
    assert request.labels_ever == {'docs', 'full-review'}
    assert request.lines_changed == 7
    assert request.incomplete is None
    assert request.files == [('tests/a.py', 'src/a.py')]
    # The base side is the merge base, not the base branch's tip, which may have moved on.
    request.read('tests/a.py', 'base')
    request.read('tests/a.py', 'head')
    assert files[1:] == [('tests/a.py', 'm' * 40), ('tests/a.py', 'h' * 40)]
