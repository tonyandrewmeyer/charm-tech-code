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

from __future__ import annotations

import json
import pathlib

import pytest

from charm_tech_code.release_steps import _draft, _run

from .conftest import Project


def _bump(project: Project, version: str) -> None:
    (project.path / 'pyproject.toml').write_text(
        f'[project]\nname = "teapot"\nversion = "{version}"\n'
    )


def test_prepare_works_out_the_version(project: Project):
    outputs = project.step('prepare', tag_prefix='v')
    assert project.status == 0
    assert outputs['version'] == '1.1.0'
    assert outputs['tag'] == 'v1.1.0'
    assert outputs['previous'] == 'v1.0.0'
    assert outputs['size'] == 'minor'
    changes = (project.path / 'CHANGES.md').read_text()
    assert changes.startswith('# 1.1.0 - ')
    assert '* Pour the tea' in changes
    assert changes.index('* Pour the tea') < changes.index('# 1.0.0')
    assert 'feat: pour the tea' in pathlib.Path(outputs['commits']).read_text()


@pytest.mark.parametrize('given', ['1.0.1rc1', 'v1.0.1rc1'])
def test_prepare_uses_the_version_given(project: Project, given: str):
    outputs = project.step('prepare', tag_prefix='v', version=given)
    assert outputs['version'] == '1.0.1rc1'
    assert outputs['size'] == ''


@pytest.mark.parametrize('version', ['1.01.0', '1.1', '1.1.0.dev0', 'two'])
def test_prepare_refuses_a_bad_version(
    project: Project, version: str, capfd: pytest.CaptureFixture[str]
):
    project.step('prepare', tag_prefix='v', version=version)
    assert project.status == 1
    assert '::error::' in capfd.readouterr().out
    assert (project.path / 'CHANGES.md').read_text().startswith('# 1.0.0')


def test_prepare_asks_for_a_version_after_a_prerelease(
    project: Project, capfd: pytest.CaptureFixture[str]
):
    project.git('tag', 'v1.1.0rc1')
    project.commit('fix: warm the pot')
    project.step('prepare', tag_prefix='v')
    assert project.status == 1
    assert 'explicit version' in capfd.readouterr().out
    assert project.step('prepare', tag_prefix='v', version='1.1.0')['previous'] == 'v1.1.0rc1'


def test_prepare_needs_commits(project: Project, capfd: pytest.CaptureFixture[str]):
    project.git('tag', 'v1.1.0')
    project.step('prepare', tag_prefix='v')
    assert project.status == 1
    assert 'nothing to release' in capfd.readouterr().out


def test_prepare_refuses_a_version_tagged_on_another_branch(
    project: Project, capfd: pytest.CaptureFixture[str]
):
    project.git('switch', '--quiet', '--create', '1.1-maintenance')
    project.commit('fix: elsewhere')
    project.git('tag', 'v1.1.0')
    project.git('switch', '--quiet', 'main')
    project.step('prepare', tag_prefix='v')
    assert project.status == 1
    assert "outside main's history" in capfd.readouterr().out


def test_prepare_refuses_a_feature_on_a_maintenance_branch(
    project: Project, capfd: pytest.CaptureFixture[str]
):
    project.step('prepare', tag_prefix='v', branch='1.0-maintenance')
    assert project.status == 1
    assert 'maintenance branch' in capfd.readouterr().out


def test_prepare_breaks_out_cherry_picks_on_a_maintenance_branch(project: Project):
    project.git('tag', 'v1.0.1')
    project.commit('fix: cherry-pick recent fixes (#9)')
    author = {'name': 'Hazel Grouse', 'email': 'hazel@example.com'}
    picks = [
        {'commit': {'author': author, 'message': f'fix: {text}\n\nMore.'}}
        for text in ('seal the lid (#5)', 'mend the spout (#6)')
    ]
    project.answer(
        'api --paginate --slurp repos/canonical/teapot/pulls/9/commits', json.dumps([picks])
    )
    project.step('prepare', tag_prefix='v', branch='1.0-maintenance')
    assert project.status == 0
    changes = (project.path / 'CHANGES.md').read_text()
    assert 'Seal the lid' in changes
    assert 'Mend the spout' in changes


def test_prepare_refuses_a_leftover_branch(project: Project, capfd: pytest.CaptureFixture[str]):
    project.answer('api repos/canonical/teapot/git/ref/heads/release-prep-1.1.0', '{}')
    project.step('prepare', tag_prefix='v')
    assert project.status == 1
    assert 'release-prep-1.1.0 branch already exists' in capfd.readouterr().out
    # A dry run never pushes, so the branch isn't in its way.
    project.step('prepare', tag_prefix='v', dry_run='true')
    assert project.status == 0


def test_prepare_passes_on_the_changelog_options(project: Project, tmp_path: pathlib.Path):
    project.commit('feat: add TEA-001')
    project.commit('fix: let Kettle whistle')
    api = tmp_path / 'api.txt'
    api.write_text('teapot: Kettle\n')
    project.step(
        'prepare',
        tag_prefix='v',
        public_api=str(api),
        feature_section_heading='New rules',
        feature_section_pattern=r'\b[A-Z]+-\d{3}\b',
    )
    changes = (project.path / 'CHANGES.md').read_text()
    assert '## New rules\n\n* Add TEA-001' in changes
    assert 'Let `Kettle` whistle' in changes


def test_prepare_reports_a_missing_file(project: Project, capfd: pytest.CaptureFixture[str]):
    project.step('prepare', tag_prefix='v', public_api='nowhere.txt')
    assert project.status == 1
    assert 'no file at nowhere.txt, which was given as public-api' in capfd.readouterr().out


def test_open_pushes_the_branch_and_opens_the_pull_request(project: Project):
    project.answer('pr create', 'https://github.com/canonical/teapot/pull/42')
    project.answer('pr edit', '')
    project.step('prepare', tag_prefix='v')
    _bump(project, '1.1.0')
    (project.path / 'untracked.txt').write_text('Leave me out.')
    project.step('notes')
    assert project.status == 0
    outputs = project.step(
        'open',
        details='* The version goes to 1.1.0.',
        version_note='Check $HOME too.',
        guide_url='https://example.com/guide',
        draft_workflow='create-draft-release.yaml',
        git_user_name='Teapot [bot]',
        git_user_email='bot@example.com',
    )
    assert project.status == 0
    assert outputs == {
        'number': '42',
        'url': 'https://github.com/canonical/teapot/pull/42',
        'head-branch': 'release-prep-1.1.0',
    }

    log = _run.run(
        *('git', '-C', str(project.remote), 'log', '-1', '--name-only'),
        *('--format=%an <%ae>%n%s', 'release-prep-1.1.0'),
    )
    assert log.split('\n') == [
        'Teapot [bot] <bot@example.com>',
        'chore: prepare release 1.1.0',
        '',
        'CHANGES.md',
        'pyproject.toml',
        '',
    ]

    create, edit = project.gh_calls[-2:]
    assert create['args'][:3] == ['pr', 'create', '--draft']
    assert create['args'][create['args'].index('--base') + 1] == 'main'
    body = edit['body']
    assert 'with **42** as the pull request number' in body
    assert '@PR_NUMBER@' not in body
    assert '* The version goes to 1.1.0.\n\n1.1.0 was worked out' in body
    assert 'Check $HOME too.' in body
    assert 'a line thanking `hazel-grouse` for their contributions' in body
    assert '@hazel-grouse' not in body
    assert '[contributing guide](https://example.com/guide)' in body
    assert '/compare/v1.0.0...main)' in body
    assert 'Publishing creates the `v1.1.0` tag' in body
    assert 'development version' not in body


def test_open_stops_before_pushing_in_a_dry_run(project: Project):
    project.step('prepare', tag_prefix='v', dry_run='true')
    _bump(project, '1.1.0')
    project.step('notes')
    assert project.step('open') == {}
    assert project.status == 0
    assert project.gh_calls == []
    assert '## 1.1.0, from `main`' in project.summary
    assert project.git('branch', '--show-current') == 'main'


def test_open_needs_a_version_change(project: Project, capfd: pytest.CaptureFixture[str]):
    project.step('prepare', tag_prefix='v')
    project.step('notes')
    project.step('open')
    assert project.status == 1
    assert 'Only CHANGES.md has changed' in capfd.readouterr().out


def test_open_needs_prepare(project: Project, capfd: pytest.CaptureFixture[str]):
    project.step('open')
    assert project.status == 1
    assert 'release-prepare' in capfd.readouterr().out


def _merged(project: Project, **changes: object) -> str:
    """Merge a release pull request, as release-open writes it, and return its commit."""
    project.answer('pr create', 'https://github.com/canonical/teapot/pull/42')
    project.answer('pr edit', '')
    project.step('prepare', tag_prefix='v')
    _bump(project, '1.1.0')
    project.step('notes')
    project.step('open', git_user_name='Bot', git_user_email='bot@example.com')
    body = project.gh_calls[-1]['body']
    start, end = body.index('_No title was'), body.index('<!-- release-title:end')
    body = body[:start] + 'a better pour\n' + body[end:]
    target = project.git('rev-parse', 'HEAD')
    pull = {
        'merged': True,
        'merge_commit_sha': target,
        # GitHub's web editor saves a description with these line endings.
        'body': body.replace('\n', '\r\n'),
        'base': {'ref': 'main'},
        **changes,
    }
    project.answer('api repos/canonical/teapot/pulls/42', json.dumps(pull))
    return target


def test_draft_creates_the_release_that_open_described(project: Project):
    target = _merged(project)
    outputs = project.step('read-pull-request', pr='42')
    assert outputs == {'branch': 'main', 'target': target}
    project.answer('release create', 'https://github.com/canonical/teapot/releases/1')
    outputs = project.step(
        'draft',
        pr='42',
        version_file='pyproject.toml',
        tag_prefix='v',
        **outputs,
    )
    assert project.status == 0
    assert outputs == {
        'version': '1.1.0',
        'tag': 'v1.1.0',
        'prerelease': 'false',
        'url': 'https://github.com/canonical/teapot/releases/1',
    }
    create = project.gh_calls[-1]
    args = create['args']
    assert args[:4] == ['release', 'create', 'v1.1.0', '--draft']
    assert args[args.index('--target') + 1] == target
    assert args[args.index('--title') + 1] == '1.1.0: a better pour'
    assert '--prerelease' not in args
    assert '/compare/v1.0.0...v1.1.0' in create['body']
    assert 'Thanks @hazel-grouse' in create['body']
    assert 'Untick' not in project.summary


def test_draft_refuses_a_second_release(project: Project, capfd: pytest.CaptureFixture[str]):
    target = _merged(project)
    project.step('read-pull-request', pr='42')
    project.answer('release view v1.1.0', '')
    inputs = {'version_file': 'pyproject.toml', 'tag_prefix': 'v', 'branch': 'main'}
    project.step('draft', pr='42', target=target, **inputs)
    assert project.status == 1
    assert 'already a release for v1.1.0' in capfd.readouterr().out


def test_draft_refuses_a_merge_that_is_not_a_release(
    project: Project, capfd: pytest.CaptureFixture[str]
):
    _merged(project)
    project.step('read-pull-request', pr='42')
    target = project.commit('docs: describe the spout')
    inputs = {'version_file': 'pyproject.toml', 'tag_prefix': 'v', 'branch': 'main'}
    project.step('draft', pr='42', target=target, **inputs)
    assert project.status == 1
    assert '#42 is not a release' in capfd.readouterr().out


@pytest.mark.parametrize(
    ('changes', 'message'),
    [
        ({'merged': False}, 'is not merged'),
        ({'base': {'ref': 'feature'}}, 'was merged into feature'),
    ],
)
def test_read_pull_request_refuses(
    project: Project,
    changes: dict[str, object],
    message: str,
    capfd: pytest.CaptureFixture[str],
):
    _merged(project, **changes)
    project.step('read-pull-request', pr='42')
    assert project.status == 1
    assert message in capfd.readouterr().out


def test_read_pull_request_needs_a_number(project: Project, capfd: pytest.CaptureFixture[str]):
    project.step('read-pull-request', pr='42/files')
    assert project.status == 1
    assert project.gh_calls == []
    assert 'not a pull request number' in capfd.readouterr().out


@pytest.mark.parametrize(
    ('path', 'text', 'version'),
    [
        ('pyproject.toml', '[project]\nversion = "1.2.3"\n', '1.2.3'),
        ('pyproject.toml', '[project]\ndynamic = ["version"]\n', ''),
        ('ops/version.py', "# Copyright\n\nversion: str = '3.11.0.dev0'\n", '3.11.0.dev0'),
        ('src/hyrum/_version.py', '__version__ = "1.2.0"\n', '1.2.0'),
        ('ops/version.py', "other = '1.2.3'\n", ''),
    ],
)
def test_version_in(path: str, text: str, version: str):
    assert _draft.version_in(text, path) == version
