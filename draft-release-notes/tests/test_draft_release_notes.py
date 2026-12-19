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


"""Unit tests for draft-release-notes."""

from __future__ import annotations

import http.client
import io
import json
import pathlib
import re
import threading
import urllib.error
import urllib.request
from unittest import mock

import pytest

from charm_tech_code.draft_release_notes import _cli
from charm_tech_code.draft_release_notes._draft import (
    commit_digest,
    doc_page_url,
    placeholder,
    second_draft,
    split_title,
    system_prompt,
    tidy,
    title_placeholder,
    user_prompt,
)
from charm_tech_code.draft_release_notes._openrouter import error_detail

CHANGELOG = """# 3.8.3 - 22 September 2026

## Fixes

* Stop the kettle reporting itself boiled while cold ([#101](https://example.com/101))
"""


class _Response(io.BytesIO):
    """Stands in for what `urlopen` returns: a readable context manager."""


class _Dropped(_Response):
    """A response whose connection drops partway through the body."""

    def read(self, *args: object) -> bytes:
        raise http.client.IncompleteRead(b'{"choi')


def answering(content: object) -> mock.Mock:
    """Return a stand-in for `urlopen` whose response body is `content`, as JSON."""
    return mock.Mock(return_value=_Response(json.dumps(content).encode()))


def model_says(text: str) -> mock.Mock:
    return answering({'choices': [{'message': {'content': text}}]})


def drafts(
    first: str | bytes | Exception | _Response, second: str | bytes | Exception | _Response
) -> mock.Mock:
    """Return a stand-in for `urlopen` that gives the first draft and the second their own answers.

    The first draft is asked for on the main thread and the second on another,
    which is how the two calls, identical otherwise, are told apart. A `str` is
    the model's answer, `bytes` are the whole response body, and a `_Response`
    is the response itself.
    """

    def respond(*args: object, **kwargs: object) -> _Response:
        outcome = first if threading.current_thread() is threading.main_thread() else second
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, _Response):
            return outcome
        if isinstance(outcome, bytes):
            return _Response(outcome)
        body = {'choices': [{'message': {'content': outcome}}]}
        return _Response(json.dumps(body).encode())

    return mock.Mock(side_effect=respond)


class TestSystemPrompt:
    def test_ships_with_the_package_and_names_the_release(self):
        prompt = system_prompt('canonical/operator', '3.8.3')
        assert prompt.startswith('You are drafting release notes for canonical/operator 3.8.3.')
        assert '<repo>' not in prompt
        assert '<version>' not in prompt

    def test_carries_no_maintainer_notes(self):
        # Notes for the people editing the prompt belong in the README; the
        # model reads every character of this file.
        prompt = system_prompt('canonical/operator', '3.8.3')
        assert re.findall(r'<!--.*?-->', prompt, re.DOTALL) == []


class TestUserPrompt:
    def test_has_the_release_and_its_changelog(self):
        prompt = user_prompt(
            repo='canonical/operator',
            version='3.8.3',
            previous='3.8.2',
            branch='main',
            changelog=CHANGELOG,
        )
        assert 'Commit range: 3.8.2..main' in prompt
        assert CHANGELOG.strip() in prompt
        assert 'Compare:' not in prompt
        assert 'Exemplar' not in prompt
        assert 'Newest release' not in prompt

    def test_names_the_newest_release_when_given(self):
        # On a maintenance branch, this is how the model knows that "main"
        # is the 3.x series, so the notes can say so in the reader's terms.
        prompt = user_prompt(
            repo='canonical/operator',
            version='2.23.6',
            previous='2.23.5',
            branch='2.23-maintenance',
            changelog=CHANGELOG,
            newest='3.9.0',
        )
        assert (
            'Commit range: 2.23.5..2.23-maintenance\nNewest release in the repository: 3.9.0\n'
            in prompt
        )

    def test_adds_the_compare_link_and_the_exemplars_when_given(self):
        prompt = user_prompt(
            repo='canonical/operator',
            version='3.8.3',
            previous='3.8.2',
            branch='main',
            changelog=CHANGELOG,
            exemplars='## 3.8.1\n\nA good release.\n',
            compare_url='https://example.com/compare',
        )
        assert 'Compare: https://example.com/compare' in prompt
        assert prompt.endswith('# Exemplar releases\n\n## 3.8.1\n\nA good release.\n')

    def test_adds_the_commit_messages_before_the_exemplars(self):
        prompt = user_prompt(
            repo='canonical/operator',
            version='3.8.3',
            previous='3.8.2',
            branch='main',
            changelog=CHANGELOG,
            exemplars='## 3.8.1\n\nA good release.\n',
            commits='## fix: the kettle (#101)\n\nIt was cold.',
        )
        assert '# The commit messages for this release\n\n## fix: the kettle (#101)' in prompt
        assert prompt.index('# The commit messages') < prompt.index('# Exemplar releases')

    def test_adds_the_public_api_after_the_commit_messages(self):
        prompt = user_prompt(
            repo='canonical/operator',
            version='3.10.0',
            previous='3.9.0',
            branch='main',
            changelog=CHANGELOG,
            exemplars='## 3.8.1\n\nA good release.\n',
            commits='## feat: proxy config (#2832)\n\nIt is new.',
            public_api='ops.testing: Context, ProxyConfig, State\n',
        )
        assert '# The public API at this release\n\nops.testing: Context, ProxyConfig' in prompt
        assert prompt.index('# The commit messages') < prompt.index('# The public API')
        assert prompt.index('# The public API') < prompt.index('# Exemplar releases')

    def test_adds_the_facts_after_the_public_api(self):
        prompt = user_prompt(
            repo='canonical/charmlint',
            version='0.6.0',
            previous='0.5.0',
            branch='main',
            changelog=CHANGELOG,
            exemplars='## 0.5.0\n\nA good release.\n',
            public_api='charmlint: lint\n',
            facts='Warnings never change the exit code.\n',
        )
        section = '# Facts about the project at this release\n\nWarnings never change'
        assert section in prompt
        assert prompt.index('# The public API') < prompt.index('# Facts about')
        assert prompt.index('# Facts about') < prompt.index('# Exemplar releases')

    def test_no_facts_is_no_section(self):
        prompt = user_prompt(
            repo='r/r', version='1.0.0', previous='0.9.0', branch='main', changelog='x',
        )  # fmt: skip
        assert '# Facts' not in prompt

    def test_no_public_api_is_no_section(self):
        prompt = user_prompt(
            repo='r/r', version='1.0.0', previous='0.9.0', branch='main', changelog='x',
        )  # fmt: skip
        assert 'public API' not in prompt

    def test_blank_exemplars_are_no_exemplars(self):
        prompt = user_prompt(
            repo='r/r', version='1.0.0', previous='0.9.0', branch='main', changelog='x',
            exemplars='\n\n',
        )  # fmt: skip
        assert 'Exemplar' not in prompt


def commits_log(*commits: tuple[str, str, list[str]]) -> str:
    """Return a `--commits` log, as git writes one, for (subject, body, files) tuples."""
    return ''.join(
        f'\x1e{subject}\x1f{body}\x1f\n\n' + ''.join(f'{f}\n' for f in files)
        for subject, body, files in commits
    )


# What OpenRouter sends when the model spent its tokens on reasoning.
NULL_ANSWER = {'choices': [{'message': {'content': None}}]}

DOCS = 'https://example.com/docs/latest'


class TestCommitDigest:
    def test_keeps_the_subject_body_and_files(self):
        digest = commit_digest(
            commits_log(('feat: whistle (#7)', 'It whistles.\n', ['ops/kettle.py']))
        )
        assert digest == '## feat: whistle (#7)\n\nIt whistles.\n\nFiles: ops/kettle.py'

    def test_leaves_out_what_the_changelog_leaves_out(self):
        digest = commit_digest(
            commits_log(
                ('chore: bump the kettle (#1)', 'Bumps.', ['uv.lock']),
                ('chore(deps): bump the pot (#2)', 'Bumps.', ['uv.lock']),
                ('Merge commit from fork', '* fix: a leak', ['ops/model.py']),
                ('fix: a real fix (#3)', '', ['ops/model.py']),
            )
        )
        assert digest == '## fix: a real fix (#3)\n\nFiles: ops/model.py'

    def test_leaves_out_a_commit_that_asks_not_to_be_in_the_changelog(self):
        digest = commit_digest(
            commits_log(
                ('feat: groundwork (#1)', 'Not public yet.\n\nChangelog: none', []),
                ('feat!: replace it (#2)', 'Changelog: none', []),
            )
        )
        assert 'groundwork' not in digest
        assert '## feat!: replace it (#2)' in digest

    def test_ci_and_test_commits_keep_only_their_subject_and_files(self):
        digest = commit_digest(
            commits_log(
                ('ci: run it nightly (#1)', 'A long story.', ['.github/workflows/a.yaml']),
                ('test(scenario): cover the kettle (#2)', 'Another one.', ['test/test_k.py']),
            )
        )
        assert 'story' not in digest
        assert 'Another' not in digest
        assert 'Files: test/test_k.py' in digest

    def test_drops_the_trailers_and_the_dashes_above_them(self):
        body = 'It whistles.\n\n---------\n\nCo-authored-by: Someone <s@example.com>\n'
        digest = commit_digest(commits_log(('feat: whistle (#7)', body, [])))
        assert digest == '## feat: whistle (#7)\n\nIt whistles.'

    def test_cuts_a_very_long_body_short(self):
        digest = commit_digest(commits_log(('feat: whistle (#7)', 'x' * 10_000, [])))
        assert len(digest) < 4100
        assert digest.endswith('[...]')

    def test_links_the_documentation_pages_a_commit_changed(self):
        digest = commit_digest(
            commits_log((
                'docs: add a how-to guide for brewing (#9)',
                '',
                ['docs/.custom_wordlist.txt', 'docs/howto/index.md', 'docs/howto/brew.md'],
            )),
            docs_url=DOCS,
        )
        assert digest.endswith(f'Documentation pages: {DOCS}/howto/brew/')

    def test_no_docs_url_is_no_links(self):
        digest = commit_digest(
            commits_log(('docs: brew (#9)', '', ['docs/howto/brew.md'])),
        )
        assert 'Documentation pages' not in digest


class TestDocPageUrl:
    @pytest.mark.parametrize(
        ('path', 'expected'),
        [
            ('docs/howto/brew.md', f'{DOCS}/howto/brew/'),
            ('docs/reference/kettle.rst', f'{DOCS}/reference/kettle/'),
            ('docs/howto/index.md', None),
            ('docs/index.md', None),
            ('docs/.custom_wordlist.txt', None),
            ('docs/_templates/page.md', None),
            ('docs/conf.py', None),
            ('ops/model.py', None),
            ('README.md', None),
        ],
    )
    def test_where_a_file_is_published(self, path: str, expected: str | None):
        assert doc_page_url(path, DOCS) == expected

    def test_another_docs_directory(self):
        assert doc_page_url('site/howto/brew.md', DOCS + '/', 'site') == f'{DOCS}/howto/brew/'


class TestTidy:
    def test_unwraps_a_fence_around_the_whole_answer(self):
        assert tidy('```markdown\nSome notes.\n```\n') == 'Some notes.'
        assert tidy('```\nSome notes.\n```') == 'Some notes.'

    def test_leaves_a_fence_inside_the_notes(self):
        notes = 'Use it like this:\n\n```python\nops.main(Charm)\n```\n\nAnd that is all.'
        assert tidy(notes) == notes

    def test_strips_the_markers(self):
        # A marker in the model's answer would truncate the notes when the
        # release body is lifted back out of the pull request description.
        assert tidy('<!-- release-notes:start -->\nNotes.\n<!-- release-notes:end -->') == (
            'Notes.'
        )

    def test_strips_the_title_markers_too(self):
        assert tidy('<!-- release-title:start -->\nNotes.\n<!-- release-title:end -->') == (
            'Notes.'
        )


class TestSplitTitle:
    def test_takes_the_summary_off_the_first_line(self):
        assert split_title('Title: fix the kettle\n\nA routine release.') == (
            'fix the kettle',
            'A routine release.',
        )

    def test_tolerates_bold(self):
        assert split_title('**Title:** fix the kettle\n\nNotes.') == ('fix the kettle', 'Notes.')

    def test_no_title_line_leaves_the_whole_answer_as_the_notes(self):
        assert split_title('A routine release.\n\nMore.') == (None, 'A routine release.\n\nMore.')

    def test_an_empty_title_is_no_title(self):
        assert split_title('Title:\n\nNotes.') == (None, 'Notes.')

    def test_only_the_first_line_counts(self):
        """A "Title:" further down is part of the notes, not a title."""
        answer = 'Notes first.\n\nTitle: not this'
        assert split_title(answer) == (None, answer)


class TestTitlePlaceholder:
    def test_starts_the_way_release_title_recognises(self):
        # The changelog package's `release-title` matches this opening.
        assert title_placeholder('3.8.3', 'no key').startswith(
            '_No title was drafted for 3.8.3: no key.'
        )

    def test_is_one_line(self):
        assert '\n' not in title_placeholder('3.8.3', 'no key')


class TestPlaceholder:
    def test_starts_the_way_the_release_body_recognises(self):
        # The changelog package's `release-body` matches this opening.
        assert placeholder('3.8.3', 'no key').startswith(
            '_No release notes were drafted for 3.8.3: no key._\n'
        )

    def test_is_not_hard_wrapped(self):
        # It is published in a pull request description, where GitHub turns a
        # newline into a line break.
        paragraphs = placeholder('3.8.3', 'no key').strip().split('\n\n')
        assert all('\n' not in paragraph for paragraph in paragraphs)


class TestSecondDraft:
    def test_is_collapsed_with_its_title_and_notes(self):
        block = second_draft('fix the kettle', 'A routine release.\n')
        assert block.startswith(
            '<details><summary>A second draft for comparison, generated by running the same'
            ' prompt again.</summary>\n\n'
        )
        assert '\n\n**Title:** fix the kettle\n\nA routine release.\n\n</details>\n' in block

    def test_leaves_out_a_missing_title(self):
        block = second_draft(None, 'A routine release.')
        assert '**Title:**' not in block
        assert '</summary>\n\nA routine release.\n\n</details>\n' in block

    def test_is_not_hard_wrapped(self):
        paragraphs = second_draft('t', 'n').strip().split('\n\n')
        assert all('\n' not in paragraph for paragraph in paragraphs)


class TestErrorDetail:
    def http_error(self, body: bytes) -> urllib.error.HTTPError:
        return urllib.error.HTTPError(
            'https://example.com', 400, 'Bad Request', {}, io.BytesIO(body)
        )  # type: ignore[arg-type]

    def test_reads_openrouters_message(self):
        body = json.dumps({'error': {'message': 'No such model'}}).encode()
        assert error_detail(self.http_error(body)) == 'No such model'

    def test_falls_back_to_the_raw_body(self):
        assert error_detail(self.http_error(b'<html>proxy says no</html>')) == (
            '<html>proxy says no</html>'
        )

    def test_says_when_there_is_no_body(self):
        assert error_detail(self.http_error(b'')) == 'empty response body'


class TestConsoleScript:
    @pytest.fixture
    def files(self, tmp_path: pathlib.Path) -> dict[str, pathlib.Path]:
        changelog = tmp_path / 'changes-entry.md'
        changelog.write_text(CHANGELOG)
        exemplars = tmp_path / 'exemplars.md'
        exemplars.write_text('## 3.8.1\n\nA good release.\n')
        return {
            'changelog': changelog,
            'exemplars': exemplars,
            'output': tmp_path / 'notes.md',
            'title': tmp_path / 'title.md',
            'second': tmp_path / 'second.md',
        }

    def run(self, files: dict[str, pathlib.Path], *extra: str) -> int:
        return _cli.main([
            '--repo',
            'canonical/operator',
            '--version',
            '3.8.3',
            '--previous',
            '3.8.2',
            '--branch',
            'main',
            '--changelog',
            str(files['changelog']),
            '--exemplars',
            str(files['exemplars']),
            '--compare-url',
            'https://example.com/compare',
            '--output',
            str(files['output']),
            *extra,
        ])

    def test_no_key_writes_the_placeholder_and_succeeds(self, files, capsys):
        assert self.run(files) == 0
        assert (
            files['output']
            .read_text()
            .startswith(
                '_No release notes were drafted for 3.8.3: no OPENROUTER_API_KEY is configured._'
            )
        )
        assert 'placeholder' in capsys.readouterr().err

    def test_no_model_writes_the_placeholder_and_succeeds(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        assert self.run(files) == 0
        assert 'no OPENROUTER_MODEL variable is set' in files['output'].read_text()

    def test_writes_the_tidied_draft(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = model_says('```markdown\nA routine release.\n```')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files) == 0
        assert files['output'].read_text() == 'A routine release.\n'

        request = urlopen.call_args.args[0]
        assert request.get_header('Authorization') == 'Bearer sk-test'
        payload = json.loads(request.data)
        assert payload['model'] == 'some/model'
        system, user = payload['messages']
        assert system['content'].startswith(
            'You are drafting release notes for canonical/operator'
        )
        assert 'Compare: https://example.com/compare' in user['content']
        assert '## 3.8.1' in user['content']

    def test_sends_the_commit_messages_with_their_doc_links(self, files, monkeypatch, tmp_path):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        commits = tmp_path / 'commits.txt'
        commits.write_text(
            commits_log(('docs: a how-to for brewing (#9)', 'Brew.', ['docs/howto/brew.md']))
        )
        urlopen = model_says('A routine release.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--commits', str(commits), '--docs-url', DOCS) == 0
        user = json.loads(urlopen.call_args.args[0].data)['messages'][1]['content']
        assert '## docs: a how-to for brewing (#9)\n\nBrew.' in user
        assert f'Documentation pages: {DOCS}/howto/brew/' in user

    def test_sends_the_public_api(self, files, monkeypatch, tmp_path):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        public_api = tmp_path / 'public-api.txt'
        public_api.write_text('ops.testing: Context, ProxyConfig\n')
        urlopen = model_says('A routine release.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--public-api', str(public_api)) == 0
        user = json.loads(urlopen.call_args.args[0].data)['messages'][1]['content']
        assert '# The public API at this release\n\nops.testing: Context, ProxyConfig' in user

    def test_sends_the_facts(self, files, monkeypatch, tmp_path):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        facts = tmp_path / 'facts.md'
        facts.write_text('Warnings never change the exit code.\n')
        urlopen = model_says('A routine release.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--facts', str(facts)) == 0
        user = json.loads(urlopen.call_args.args[0].data)['messages'][1]['content']
        assert '# Facts about the project at this release\n\nWarnings never change' in user

    def test_a_failed_call_writes_the_placeholder_and_succeeds(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        error = urllib.error.HTTPError(
            'https://example.com',
            400,
            'Bad Request',
            {},  # type: ignore[arg-type]
            io.BytesIO(json.dumps({'error': {'message': 'No such model'}}).encode()),
        )
        with mock.patch.object(urllib.request, 'urlopen', mock.Mock(side_effect=error)):
            assert self.run(files) == 0
        assert 'No such model' in files['output'].read_text()

    def test_an_unreachable_openrouter_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        error = urllib.error.URLError('no route to host')
        with mock.patch.object(urllib.request, 'urlopen', mock.Mock(side_effect=error)):
            assert self.run(files) == 0
        assert 'could not reach OpenRouter' in files['output'].read_text()

    def test_an_unexpected_response_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', answering({'choices': []})):
            assert self.run(files) == 0
        assert 'unexpected response shape' in files['output'].read_text()

    def test_a_response_that_is_not_json_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = mock.Mock(return_value=_Response(b'<html>the proxy says no</html>'))
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files) == 0
        assert 'the response was not JSON' in files['output'].read_text()

    def test_a_dropped_connection_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = mock.Mock(return_value=_Dropped())
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files) == 0
        assert 'the connection to OpenRouter failed' in files['output'].read_text()

    def test_a_null_answer_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', answering(NULL_ANSWER)):
            assert self.run(files) == 0
        assert 'the model answered with no text' in files['output'].read_text()

    def test_only_a_title_writes_the_placeholder_and_says_so(self, files, monkeypatch, capsys):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', model_says('Title: only a title')):
            assert self.run(files, '--title-output', str(files['title'])) == 0
        assert 'the model answered with only a title' in files['output'].read_text()
        assert files['title'].read_text() == 'only a title\n'
        assert 'the model answered with only a title: writing the placeholder' in (
            capsys.readouterr().err
        )

    def test_an_empty_answer_writes_the_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', model_says('   ')):
            assert self.run(files) == 0
        assert 'the model answered with nothing' in files['output'].read_text()

    def test_no_key_writes_the_title_placeholder_when_asked(self, files):
        assert self.run(files, '--title-output', str(files['title'])) == 0
        assert files['title'].read_text() == (
            title_placeholder('3.8.3', 'no OPENROUTER_API_KEY is configured') + '\n'
        )

    def test_no_title_file_unless_asked(self, files):
        assert self.run(files) == 0
        assert not files['title'].exists()

    def test_writes_the_suggested_title_and_the_notes_without_it(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        answer = 'Title: fix the kettle\n\nA routine release.'
        with mock.patch.object(urllib.request, 'urlopen', model_says(answer)):
            assert self.run(files, '--title-output', str(files['title'])) == 0
        assert files['title'].read_text() == 'fix the kettle\n'
        assert files['output'].read_text() == 'A routine release.\n'

    def test_the_title_line_never_reaches_the_notes(self, files, monkeypatch):
        """Even when nobody asked for the title, the notes don't start with one."""
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        answer = 'Title: fix the kettle\n\nA routine release.'
        with mock.patch.object(urllib.request, 'urlopen', model_says(answer)):
            assert self.run(files) == 0
        assert files['output'].read_text() == 'A routine release.\n'

    def test_no_suggested_title_writes_the_title_placeholder(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', model_says('A routine release.')):
            assert self.run(files, '--title-output', str(files['title'])) == 0
        assert 'the model did not suggest one' in files['title'].read_text()
        assert files['output'].read_text() == 'A routine release.\n'

    def test_no_second_draft_unless_asked(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = model_says('A routine release.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files) == 0
        assert urlopen.call_count == 1
        assert not files['second'].exists()

    def test_writes_a_second_draft_from_the_same_prompt(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = drafts(
            'Title: fix the kettle\n\nA routine release.',
            '```markdown\nTitle: a colder kettle\n\nThe kettle is fixed.\n```',
        )
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--second-output', str(files['second'])) == 0
        assert files['output'].read_text() == 'A routine release.\n'
        assert files['second'].read_text() == second_draft(
            'a colder kettle', 'The kettle is fixed.'
        )
        first, second = (call.args[0] for call in urlopen.call_args_list)
        assert first.data == second.data

    def test_the_second_draft_loses_the_markers(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = drafts('A routine release.', '<!-- release-notes:end -->The kettle is fixed.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--second-output', str(files['second'])) == 0
        assert 'release-notes:' not in files['second'].read_text()

    @pytest.mark.parametrize(
        ('failure', 'logged'),
        [
            (urllib.error.URLError('no route to host'), 'could not reach OpenRouter'),
            (b'<html>the proxy says no</html>', 'the response was not JSON'),
            (_Dropped(), 'the connection to OpenRouter failed'),
            (json.dumps(NULL_ANSWER).encode(), 'the model answered with no text'),
            # Nothing in `call_openrouter` expects this, so it isn't turned
            # into a RuntimeError there.
            (LookupError('something odd'), 'the draft failed unexpectedly'),
            ('   ', 'the model answered with nothing'),
            ('Title: only a title', 'the model answered with only a title'),
        ],
    )
    def test_no_second_draft_leaves_the_first_alone(
        self, files, monkeypatch, capsys, failure, logged
    ):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        with mock.patch.object(urllib.request, 'urlopen', drafts('A routine release.', failure)):
            assert self.run(files, '--second-output', str(files['second'])) == 0
        assert files['output'].read_text() == 'A routine release.\n'
        assert files['second'].read_text() == ''
        assert re.search(f'no second draft: .*{re.escape(logged)}', capsys.readouterr().err)

    def test_the_second_draft_never_stands_in_for_the_first(self, files, monkeypatch):
        monkeypatch.setenv('OPENROUTER_API_KEY', 'sk-test')
        monkeypatch.setenv('OPENROUTER_MODEL', 'some/model')
        urlopen = drafts(urllib.error.URLError('no route to host'), 'The kettle is fixed.')
        with mock.patch.object(urllib.request, 'urlopen', urlopen):
            assert self.run(files, '--second-output', str(files['second'])) == 0
        assert 'could not reach OpenRouter' in files['output'].read_text()
        assert files['second'].read_text() == second_draft(None, 'The kettle is fixed.')

    def test_no_key_writes_an_empty_second_draft(self, files):
        assert self.run(files, '--second-output', str(files['second'])) == 0
        assert files['second'].read_text() == ''
