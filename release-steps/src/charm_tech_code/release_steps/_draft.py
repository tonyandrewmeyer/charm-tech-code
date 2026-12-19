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

"""Turn a merged release pull request into a draft GitHub release."""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import tomllib

from ._release import check_tag_prefix, tag_pattern
from ._run import (
    ReleaseError,
    add_summary,
    annotate,
    read_input,
    repository,
    repository_url,
    run,
    set_outputs,
    succeeds,
    tool,
    working_directory,
)

# A version assigned in a Python file, as `version: str = '1.2.3'` in ops and
# `__version__ = '1.2.3'` elsewhere.
_PYTHON_VERSION = re.compile(
    r"""^(?:version|__version__)(?:\s*:\s*\w+)?\s*=\s*(['"])(?P<version>[^'"]*)\1""",
    re.MULTILINE,
)


def read_pull_request() -> None:
    """Check that the pull request was merged, and save its description."""
    number = _number()
    # This is fresh from the API, so that a re-run after somebody fixed the
    # description picks up the fix.
    pull = json.loads(run('gh', 'api', f'repos/{repository()}/pulls/{number}'))
    if not pull['merged']:
        raise ReleaseError(f'#{number} is not merged. Merge the release pull request first.')
    branch = pull['base']['ref']
    if branch != 'main' and not branch.endswith('-maintenance'):
        raise ReleaseError(
            f'#{number} was merged into {branch}, which is not main or a maintenance branch.'
        )
    target = pull['merge_commit_sha']
    (working_directory() / 'description.md').write_text(pull['body'] or '')
    print(f'The release notes come from #{number}, merged into {branch} as {target}.')
    set_outputs(branch=branch, target=target)


def draft() -> None:
    """Create the draft release for the commit that is checked out."""
    number = _number()
    prefix = check_tag_prefix(read_input('TAG_PREFIX'))
    branch, target = read_input('BRANCH'), read_input('TARGET')
    version, prerelease = _released_version(number)
    tag = prefix + version

    description = (working_directory() / 'description.md').read_text()
    body = _release_body(version, tag, prefix, description)
    body_path = working_directory() / 'release-body.md'
    body_path.write_text(body)
    # This never fails: with no summary to use, the title is the bare version.
    title = tool('changelog', 'release-title', '--version', version, stdin=description).strip()

    # `gh release create` would refuse if this version were published, but would
    # quietly add a second draft beside an existing one.
    if succeeds('gh', 'release', 'view', tag, '--repo', repository()):
        raise ReleaseError(
            f'There is already a release for {tag}. If it needs to be rebuilt, delete it first; if'
            ' it is already published, there is nothing to do here.'
        )
    # The target is the merge's own commit rather than the branch, so that
    # nothing merged after it rides along. GitHub creates the tag there when
    # somebody publishes the draft.
    url = run(
        *('gh', 'release', 'create', tag, '--draft'),
        *('--repo', repository()),
        *('--target', target),
        *('--title', title),
        *('--notes-file', str(body_path)),
        *(('--prerelease',) if prerelease else ()),
    ).strip()
    print(f'Drafted {url}')
    set_outputs(version=version, tag=tag, prerelease=str(prerelease).lower(), url=url)
    add_summary(_summary(number, tag, branch, title, url, body))


def version_in(text: str, path: str) -> str:
    """Return the version that a `pyproject.toml` or a Python file gives, or nothing."""
    if path.endswith('.toml'):
        return tomllib.loads(text).get('project', {}).get('version', '')
    match = _PYTHON_VERSION.search(text)
    return match['version'] if match else ''


def _number() -> str:
    number = read_input('PR')
    if not re.fullmatch(r'[0-9]+', number):
        raise ReleaseError(f'{number!r} is not a pull request number.')
    return number


def _released_version(number: str) -> tuple[str, bool]:
    path = read_input('VERSION_FILE')
    try:
        after = version_in(pathlib.Path(path).read_text(), path)
    except FileNotFoundError:
        raise ReleaseError(f'There is no {path} to read the version from.') from None
    if not after:
        raise ReleaseError(f"Couldn't find a version in {path}.")
    # Our repositories only squash merge, so the first parent is the branch as
    # it was before this pull request.
    before = version_in(run('git', 'show', f'HEAD^1:{path}'), path)
    # This prints nothing, and says why on stderr, when it is not a release.
    detected = tool('changelog', 'detect-release', '--before', before, '--after', after)
    if not detected.strip():
        raise ReleaseError(
            f"#{number} is not a release: it moved the version in {path} from '{before}' to"
            f" '{after}'. A release changes it to a version without .devN."
        )
    fields = dict(line.split('=', 1) for line in detected.splitlines())
    return fields['version'], fields['prerelease'] == 'true'


def _release_body(version: str, tag: str, prefix: str, description: str) -> str:
    options = ['--version', version, '--changes', 'CHANGES.md']
    # The previous release is the last tag in this commit's history: this
    # version's own tag doesn't exist until the draft is published.
    try:
        previous = run(
            'git', 'describe', '--tags', '--abbrev=0', '--match', tag_pattern(prefix), 'HEAD'
        ).strip()
    except subprocess.CalledProcessError:
        annotate(
            'warning',
            f'No earlier release tag to compare {tag} with; the body has no "All commits" link.',
        )
    else:
        options += ['--compare-url', f'{repository_url()}/compare/{previous}...{tag}']
    return tool('changelog', 'release-body', *options, stdin=description)


def _summary(number: str, tag: str, branch: str, title: str, url: str, body: str) -> str:
    explanation = (
        f'Title and notes from #{number}, changelog from `CHANGES.md`. Nothing is published and'
        f' the `{tag}` tag does not exist yet: publishing the draft is a human step, and it is'
        ' what creates the tag.'
    )
    # GitHub ticks "Set as the latest release" on every draft, and ignores what
    # the draft was created with, so this is a reminder rather than something
    # the draft can carry.
    if branch != 'main':
        explanation += (
            '\n\n**Untick "Set as the latest release" before publishing.** This is a release from'
            f' `{branch}`, and GitHub ticks the box on every draft. If it is missed, mark the'
            ' newest release as the latest again by hand.'
        )
    return f"""\
## Draft release: {title}

{url}

{explanation}

<details><summary>Release body</summary>

{body}
</details>
"""
