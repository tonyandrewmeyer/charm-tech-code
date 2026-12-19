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

"""Work out which version to release, and write its changelog entry."""

from __future__ import annotations

import datetime
import json
import pathlib
import re
import subprocess
import zoneinfo

from ._release import (
    Release,
    check_tag_prefix,
    is_final_version,
    is_version,
    tag_pattern,
)
from ._run import (
    ReleaseError,
    annotate,
    input_file,
    read_input,
    repository,
    run,
    set_outputs,
    succeeds,
    tool,
    working_directory,
)

# What `draft-release-notes --commits` reads.
_COMMITS_FORMAT = '%x1e%s%x1f%b%x1f'


def prepare() -> None:
    """Pick the version, check that it can be released, and write its entry."""
    branch = read_input('BRANCH') or 'main'
    prefix = check_tag_prefix(read_input('TAG_PREFIX'))
    dry_run = read_input('DRY_RUN') == 'true'
    public_api = input_file('PUBLIC_API')
    maintenance = branch.endswith('-maintenance')

    previous = _previous_tag(branch, prefix)
    print(f'Last tag on {branch}: {previous}')
    log_format = tool('changelog', 'git-log-format').strip()
    commits = f'{previous}..HEAD'
    log = run('git', 'log', '--reverse', '--no-merges', f'--format={log_format}', commits)

    given = read_input('VERSION').removeprefix(prefix)
    if given:
        # An explicit version is used as it stands, with no inference: it is
        # the escape hatch for everything below that would otherwise refuse.
        version, size = given, ''
        if not is_version(version):
            raise ReleaseError(
                f"'{version}' is not X.Y.Z or X.Y.Z{{a,b,rc}}N, without leading zeros."
            )
    else:
        version, size = _next_version(previous, prefix, log)
        print(f'The commits since {previous} are a {size} release.')
        # A feature or a breaking change on a maintenance branch has been put
        # on the wrong branch, and a patch release is not the place to find
        # that out quietly.
        if maintenance and size != 'patch':
            raise ReleaseError(
                f'The commits since {previous} on {branch} are a {size} release: a feature or a'
                ' breaking change has landed on a maintenance branch. Fix that, or pass an'
                ' explicit version if this is really intended.'
            )

    release = Release(
        version=version,
        previous=previous,
        branch=branch,
        tag_prefix=prefix,
        newest=_newest_version(prefix),
        size=size,
        dry_run=dry_run,
        public_api=public_api,
    )
    _check_not_released(release)

    directory = working_directory()
    today = _today()
    entry = _changes_entry(release, log, today)
    print(entry, end='')
    (directory / 'changes-entry.md').write_text(entry)
    _add_to_changes(entry)
    # Under squash merging, the commit messages are the pull request
    # descriptions, which say what a change means rather than only what it is.
    (directory / 'commits.txt').write_text(
        run(
            'git',
            'log',
            '--reverse',
            '--no-merges',
            '--name-only',
            f'--format={_COMMITS_FORMAT}',
            commits,
        )
    )
    release.save()

    count = run('git', 'rev-list', '--count', commits).strip()
    print(f'Releasing {version}, from the {count} commits since {previous}.')
    set_outputs(
        version=version,
        tag=release.tag,
        previous=previous,
        size=size,
        # A repository that dates anything else must use the entry's date.
        date=today.isoformat(),
        commits=str(directory / 'commits.txt'),
    )


def _previous_tag(branch: str, prefix: str) -> str:
    # This is the last tag on the branch, and not the version in a file, which
    # between releases may hold the guess that a post-release bump left behind.
    # The tag is also where the changelog range starts, so the two can't drift
    # apart.
    try:
        return run(
            'git', 'describe', '--tags', '--abbrev=0', '--match', tag_pattern(prefix), 'HEAD'
        ).strip()
    except subprocess.CalledProcessError:
        raise ReleaseError(
            f'No release tag in the history of {branch} to count from. Check out the branch with'
            ' fetch-depth: 0.'
        ) from None


def _next_version(previous: str, prefix: str, log: str) -> tuple[str, str]:
    if not log.strip():
        raise ReleaseError(f'There are no commits since {previous}, so nothing to release.')
    # The tool refuses to count from a pre-release such as 1.1.0b1, since only
    # a person knows whether the next one is b2 or final.
    try:
        answer = tool(
            'changelog', 'next-version', '--previous', previous.removeprefix(prefix), stdin=log
        )
    except subprocess.CalledProcessError:
        raise ReleaseError(
            f'Could not work out the version after {previous}. Run this again with an explicit'
            ' version.'
        ) from None
    fields = dict(line.split('=', 1) for line in answer.splitlines())
    return fields['version'], fields['size']


def _newest_version(prefix: str) -> str:
    tags = run('git', 'tag', '--list', tag_pattern(prefix), '--sort=-v:refname').split()
    versions = (tag.removeprefix(prefix) for tag in tags)
    return next((version for version in versions if is_final_version(version)), '')


def _check_not_released(release: Release) -> None:
    if succeeds('git', 'rev-parse', '-q', '--verify', f'refs/tags/{release.tag}'):
        if not release.size:
            raise ReleaseError(f'{release.tag} is already tagged.')
        # A version that was worked out can only be taken already if its tag is
        # somewhere this branch can't see: ops 3.8.3 was released from
        # 3.8-maintenance, so on main the last tag was still 3.8.2, and a patch
        # release came out as 3.8.3 again. Which version to release next is a
        # person's call.
        raise ReleaseError(
            f'The commits since {release.previous} make this {release.tag}, but that is already'
            f" tagged outside {release.branch}'s history (it was probably released from another"
            ' branch). Run this again with an explicit version.'
        )
    # This is checked here rather than at the push, so that a leftover branch
    # costs nothing: everything after it writes files and pays for a model. A
    # dry run never pushes, so a leftover branch doesn't stop one.
    if not release.dry_run and succeeds(
        'gh', 'api', f'repos/{repository()}/git/ref/heads/{release.head_branch}'
    ):
        raise ReleaseError(
            f'A {release.head_branch} branch already exists. Delete it, or finish the pull request'
            f' that goes with it, before proposing {release.version} again.'
        )


def _changes_entry(release: Release, log: str, today: datetime.date) -> str:
    options = ['--repo', repository(), '--tag', release.version, '--date', today.isoformat()]
    # A git log only has a handle for someone who commits from a no-reply
    # address, so contributors are credited by their pull request's login.
    options.append('--github-logins')
    if release.public_api:
        options += ['--public-api', release.public_api]
    heading, pattern = read_input('FEATURE_SECTION_HEADING'), read_input('FEATURE_SECTION_PATTERN')
    if bool(heading) != bool(pattern):
        raise ReleaseError(
            'Give both feature-section-heading and feature-section-pattern, or neither.'
        )
    if heading:
        options += ['--feature-section', heading, pattern]
    # Only a maintenance branch takes batches of cherry-picks, and it has few
    # enough pull requests that asking about each one costs nothing.
    if release.branch.endswith('-maintenance'):
        options += ['--backports', str(_backports(release))]
    return tool('changelog', 'changes-entry', *options, stdin=log)


def _backports(release: Release) -> pathlib.Path:
    """Fetch the commits of each pull request in the range, for the changelog tool.

    A maintenance branch takes its fixes from main as one squash-merged pull
    request of cherry-picks, which leaves a single subject in the git log. The
    pull request's own commits still have the cherry-picks' subjects, so the
    fixes can be listed individually. A pull request whose commits can't be
    fetched is listed as one line rather than stopping the release.
    """
    subjects = run('git', 'log', '--no-merges', '--format=%s', f'{release.previous}..HEAD')
    commits: dict[str, list[dict[str, str]]] = {}
    for number in sorted(set(re.findall(r'\(#(\d+)\)$', subjects, re.MULTILINE)), key=int):
        endpoint = f'repos/{repository()}/pulls/{number}/commits'
        try:
            pages = json.loads(run('gh', 'api', '--paginate', '--slurp', endpoint))
        except subprocess.CalledProcessError:
            annotate(
                'warning', f"Couldn't fetch the commits of #{number}, so it is listed as one line."
            )
            continue
        commits[number] = [
            {
                'name': commit['commit']['author']['name'],
                'email': commit['commit']['author']['email'],
                'subject': commit['commit']['message'].partition('\n')[0],
            }
            for page in pages
            for commit in page
        ]
    path = working_directory() / 'backports.json'
    path.write_text(json.dumps(commits))
    return path


def _add_to_changes(entry: str) -> None:
    changes = pathlib.Path('CHANGES.md')
    if not changes.is_file():
        raise ReleaseError('There is no CHANGES.md at the root of the checkout to add to.')
    changes.write_text(entry + changes.read_text())


def _today() -> datetime.date:
    # Our releases are run from New Zealand, Australia and China, and in UTC an
    # NZ or Australian morning is still the previous day: ops 2.23.7 was
    # proposed at 11:38 on 7 December in New Zealand, and its entry said 6
    # December. New Zealand's date is also Australia's and China's for all of
    # the working day.
    return datetime.datetime.now(zoneinfo.ZoneInfo('Pacific/Auckland')).date()
