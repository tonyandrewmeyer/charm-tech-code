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

"""Commit the release, and open its pull request."""

from __future__ import annotations

import subprocess

from ._body import pull_request_body, run_summary
from ._release import Release
from ._run import (
    ReleaseError,
    add_summary,
    annotate,
    read_input,
    repository,
    repository_url,
    run,
    set_outputs,
    working_directory,
)


def open_pull_request() -> None:
    """Write the description and, unless this is a dry run, open the pull request."""
    release = Release.load()
    changed = run('git', 'diff', '--name-only', 'HEAD').split('\n')
    if not set(changed) - {'CHANGES.md', ''}:
        # Merging the pull request without this would leave release-draft with
        # no version change to recognise the release by.
        raise ReleaseError(
            'Only CHANGES.md has changed. Update the version between the release-prepare and'
            ' release-open actions.'
        )

    directory = working_directory()
    text = {
        'title': (directory / 'title.md').read_text(),
        'notes': (directory / 'notes.md').read_text(),
        'second_draft': (directory / 'second-draft.md').read_text(),
        'changes_entry': (directory / 'changes-entry.md').read_text(),
    }
    body = pull_request_body(
        release,
        **text,
        repo_url=repository_url(),
        details=read_input('DETAILS'),
        version_note=read_input('VERSION_NOTE'),
        guide_url=read_input('GUIDE_URL'),
        draft_workflow=read_input('DRAFT_WORKFLOW'),
        post_release=read_input('POST_RELEASE') == 'true',
    )
    body_path = directory / 'pull-request.md'
    body_path.write_text(body)
    add_summary(run_summary(release, **text))
    if release.dry_run:
        print('This is a dry run, so nothing is pushed.')
        return

    _push(release)
    # It is a draft so that whoever ran this can resolve the Unsure notes and
    # tidy the title and notes before asking anyone else to look.
    url = run(
        *('gh', 'pr', 'create', '--draft'),
        *('--repo', repository()),
        *('--base', release.branch),
        *('--head', release.head_branch),
        *('--title', f'chore: update changelog and version for {release.version} release'),
        *('--body-file', str(body_path)),
    ).strip()
    print(f'Opened {url}')
    add_summary(f'\n### Pull request\n\n{url}\n')
    number = url.rpartition('/')[2]
    set_outputs(number=number, url=url, head_branch=release.head_branch)

    # The next steps name this pull request's number, since it is the input to
    # the next workflow.
    body_path.write_text(body.replace('@PR_NUMBER@', number))
    try:
        run('gh', 'pr', 'edit', url, '--body-file', str(body_path))
    except subprocess.CalledProcessError:
        annotate(
            'warning',
            f"Couldn't put {number} into the next steps; use this pull request's own number.",
        )


def _push(release: Release) -> None:
    name, email = read_input('GIT_USER_NAME'), read_input('GIT_USER_EMAIL')
    identity = {
        'GIT_AUTHOR_NAME': name,
        'GIT_AUTHOR_EMAIL': email,
        'GIT_COMMITTER_NAME': name,
        'GIT_COMMITTER_EMAIL': email,
    }
    run('git', 'switch', '--quiet', '--create', release.head_branch)
    # This is every tracked file that the steps before this one changed, and
    # nothing else.
    run('git', 'add', '--update')
    message = f'chore: prepare release {release.version}'
    run('git', 'commit', '--quiet', '--message', message, env=identity)
    # The checkout doesn't keep its credentials, so git asks gh, which has the
    # token in its environment. The token is never in a command line or a file.
    # The empty helper stops git from asking any others first.
    credentials = {
        'GIT_TERMINAL_PROMPT': '0',
        'GIT_CONFIG_COUNT': '2',
        'GIT_CONFIG_KEY_0': 'credential.helper',
        'GIT_CONFIG_VALUE_0': '',
        'GIT_CONFIG_KEY_1': 'credential.helper',
        'GIT_CONFIG_VALUE_1': '!gh auth git-credential',
    }
    run(
        *('git', 'push', '--quiet', repository_url()),
        f'HEAD:refs/heads/{release.head_branch}',
        env=credentials,
    )
