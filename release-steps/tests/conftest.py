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

"""A repository to release, with a stand-in for GitHub.

The git in these tests is real, and so are the changelog and notes tools. Only
`gh` is replaced, by a script that records how it was called.
"""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import sys

import pytest

from charm_tech_code.release_steps import _cli, _run

_GH = """#!{python}
import json, os, pathlib, sys

state = pathlib.Path(os.environ['GH_STATE'])
args = sys.argv[1:]
body = None
for option in ('--body-file', '--notes-file'):
    if option in args:
        body = pathlib.Path(args[args.index(option) + 1]).read_text()
with open(state / 'calls.jsonl', 'a') as f:
    f.write(json.dumps({{'args': args, 'body': body}}) + chr(10))
answers = json.loads((state / 'answers.json').read_text())
for start, answer in answers.items():
    if ' '.join(args).startswith(start):
        print(answer)
        sys.exit(0)
sys.exit(1)
"""


@dataclasses.dataclass
class Project:
    """The repository being released, and what the steps did to it."""

    path: pathlib.Path
    remote: pathlib.Path
    state: pathlib.Path
    monkeypatch: pytest.MonkeyPatch
    status: int | None = None

    def git(self, *args: str) -> str:
        return _run.run('git', '-C', str(self.path), *args).strip()

    def commit(self, message: str, **files: str) -> str:
        for name, text in files.items():
            (self.path / name.replace('__', '.')).write_text(text)
        self.git('add', '--all')
        self.git('commit', '--quiet', '--allow-empty', '--message', message)
        return self.git('rev-parse', 'HEAD')

    def answer(self, start: str, text: str) -> None:
        """Have `gh` succeed with this text when its arguments start like this."""
        path = self.state / 'answers.json'
        path.write_text(json.dumps({**json.loads(path.read_text()), start: text}))

    @property
    def gh_calls(self) -> list[dict]:
        path = self.state / 'calls.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()]

    def step(self, name: str, **inputs: str) -> dict[str, str]:
        """Run a step with these inputs, and return the outputs it set."""
        output = self.state / 'output'
        output.write_text('')
        with self.monkeypatch.context() as patch:
            for key, value in inputs.items():
                patch.setenv(f'INPUT_{key.upper()}', value)
            self.status = _cli.main([name])
        return dict(line.split('=', 1) for line in output.read_text().splitlines())

    @property
    def summary(self) -> str:
        return (self.state / 'summary').read_text()


@pytest.fixture
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Project:
    """A repository with a v1.0.0 tag, a feature and a fix since, and a remote."""
    for name in ('bin', 'state', 'temp', 'checkout'):
        (tmp_path / name).mkdir()
    remote = tmp_path / 'canonical' / 'teapot'
    _run.run('git', 'init', '--quiet', '--bare', str(remote))
    gh = tmp_path / 'bin' / 'gh'
    gh.write_text(_GH.format(python=sys.executable))
    gh.chmod(0o755)
    state = tmp_path / 'state'
    (state / 'answers.json').write_text('{}')
    (state / 'calls.jsonl').write_text('')
    for name, value in {
        'PATH': f'{gh.parent}{os.pathsep}{os.environ["PATH"]}',
        'GH_STATE': str(state),
        'GITHUB_OUTPUT': str(state / 'output'),
        'GITHUB_STEP_SUMMARY': str(state / 'summary'),
        'GITHUB_REPOSITORY': 'canonical/teapot',
        'GITHUB_SERVER_URL': f'file://{tmp_path}',
        'RUNNER_TEMP': str(tmp_path / 'temp'),
        # The developer's own git settings, such as signing, stay out of it.
        'GIT_CONFIG_GLOBAL': os.devnull,
        'GIT_CONFIG_SYSTEM': os.devnull,
        'GIT_AUTHOR_NAME': 'Hazel Grouse',
        'GIT_AUTHOR_EMAIL': '1+hazel-grouse@users.noreply.github.com',
        'GIT_COMMITTER_NAME': 'Hazel Grouse',
        'GIT_COMMITTER_EMAIL': '1+hazel-grouse@users.noreply.github.com',
    }.items():
        monkeypatch.setenv(name, value)
    for name in ('OPENROUTER_API_KEY', 'OPENROUTER_MODEL', 'GH_TOKEN', 'GITHUB_TOKEN'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path / 'checkout')

    # Looking up logins is the changelog tool's only use of the network.
    real_tool = _run.tool

    def offline_tool(name: str, *args: str, stdin: str | None = None) -> str:
        return real_tool(name, *(a for a in args if a != '--github-logins'), stdin=stdin)

    for module in ('_prepare', '_notes', '_draft'):
        monkeypatch.setattr(f'charm_tech_code.release_steps.{module}.tool', offline_tool)

    project = Project(tmp_path / 'checkout', remote, state, monkeypatch)
    project.git('init', '--quiet', '--initial-branch', 'main')
    project.commit(
        'chore: start',
        CHANGES__md='# 1.0.0 - 1 January 2026\n\n## Features\n\n* Boil water\n\n',
        pyproject__toml='[project]\nname = "teapot"\nversion = "1.0.0"\n',
    )
    project.git('tag', 'v1.0.0')
    project.commit('feat: pour the tea (#2)')
    project.commit('fix: stop the drips (#3)')
    return project
