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

"""The text of the release pull request. Nothing here does any I/O but read the template."""

from __future__ import annotations

import importlib.resources
import string

from charm_tech_code.changelog._constants import CHANGES_CREDIT_REGEX
from charm_tech_code.changelog._release_body import is_placeholder, is_title_placeholder

from ._release import Release


def pull_request_body(
    release: Release,
    *,
    repo_url: str,
    title: str,
    notes: str,
    second_draft: str,
    changes_entry: str,
    details: str,
    version_note: str,
    guide_url: str,
    draft_workflow: str,
    post_release: bool,
) -> str:
    """Return the release pull request's description.

    It has `@PR_NUMBER@` where the pull request's own number goes, which only
    exists once it has been opened.
    """
    template = importlib.resources.files(__package__).joinpath('pull-request.md').read_text()
    draft_note = 'It creates the draft release.'
    if post_release:
        draft_note = (
            'It creates the draft release and opens the pull request that moves'
            f' `{release.branch}` back to a development version.'
        )
    guide = f'\nThe [contributing guide]({guide_url}) has the details.\n' if guide_url else ''
    return string.Template(template).substitute(
        version=release.version,
        tag=release.tag,
        previous=release.previous,
        branch=release.branch,
        repo_url=repo_url,
        details=f'{details}\n' if details else '',
        version_note=_version_note(release, version_note),
        thanks=_thanks(changes_entry),
        draft_workflow=draft_workflow,
        draft_note=draft_note,
        latest_advice=_latest_advice(release.branch),
        guide=guide,
        title=title.strip() + '\n',
        notes=notes.strip() + '\n',
        first_draft=_first_draft(title, notes),
        second_draft=second_draft,
    )


def run_summary(
    release: Release, *, title: str, notes: str, second_draft: str, changes_entry: str
) -> str:
    """Return what the workflow run's summary page says about the release."""
    return f"""\
## {release.version}, from `{release.branch}`

Counted from the last tag on the branch, `{release.previous}`.

<details><summary>Changelog entry</summary>

{changes_entry}
</details>

### Draft release title

{release.version}: {title.strip()}

### Draft release notes

{notes.strip()}

{second_draft}"""


def _version_note(release: Release, extra: str) -> str:
    if release.size:
        note = (
            f'{release.version} was worked out from the conventional commits: a `feat` (or a `!`)'
            ' makes it a minor release, and anything else a patch release. A breaking change is'
            ' never read as a major release. If the version is wrong, close this, delete the'
            ' branch, and run the workflow again with an explicit version.'
        )
    else:
        note = f'{release.version} was given as an explicit version when the workflow was run.'
    return f'{note}\n\n{extra}' if extra else note


def _thanks(changes_entry: str) -> str:
    # These are the people that `changelog release-body` will thank. They are
    # named without the @, so that nobody is notified about this pull request
    # rather than the release.
    matches = CHANGES_CREDIT_REGEX.finditer(changes_entry)
    names = [f'`{handle}`' for handle in dict.fromkeys(m['handle'][1:] for m in matches)]
    if not names:
        return 'no thanks line, since the entry credits nobody by handle'
    people = names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'
    return f'a line thanking {people} for their contributions'


def _latest_advice(branch: str) -> str:
    # GitHub ticks "Set as the latest release" on every draft, whatever it was
    # created with, so the person publishing has to untick it.
    if branch == 'main':
        return 'Leave "Set as the latest release" ticked.'
    return (
        'Untick "Set as the latest release" first: GitHub ticks it on every draft, and a release'
        f' from `{branch}` is not the latest.'
    )


def _first_draft(title: str, notes: str) -> str:
    """Return the draft as the model wrote it, collapsed, or nothing if there wasn't one.

    The notes are edited in place, so this is what a reviewer compares the
    edits with, and what the prompt is tuned from afterwards.
    """
    if is_placeholder(notes):
        return ''
    heading = '' if is_title_placeholder(title) else f'**Title:** {title.strip()}\n\n'
    return (
        '<details><summary>The first draft, as the model wrote it, to compare the edits'
        f' with.</summary>\n\n{heading}{notes.strip()}\n\n</details>\n\n'
    )
