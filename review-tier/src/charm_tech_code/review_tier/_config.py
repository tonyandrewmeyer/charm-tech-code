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


"""The per-repository configuration, read from the base branch."""

from __future__ import annotations

import dataclasses
import tomllib
from typing import Any

PATH = '.github/review-tier.toml'


@dataclasses.dataclass(frozen=True)
class BotBranch:
    """One prints-charming-bot branch: the files it may change, and how."""

    files: frozenset[str]
    lines: str | None = None  # A regex every changed line must match.


@dataclasses.dataclass(frozen=True)
class PathRule:
    """A second-review condition that holds when a changed path matches its globs."""

    name: str
    reason: str  # What the paths are, for the check's output.
    paths: tuple[str, ...]
    paths_except: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class SecondReview:
    """The conditions that ask for a second approval in the `second-review` mode."""

    path_rules: tuple[PathRule, ...]
    # Files whose added packages ask for a second approval. The kind of file
    # (`uv.lock`, `pyproject.toml` or a requirements file) comes from its name.
    dependency_files: tuple[str, ...]
    # Whether a PR from an author not on the team list, at or over the line
    # limit, asks for a second approval.
    outside_authors: bool


MODES = ('small-change', 'second-review')


@dataclasses.dataclass(frozen=True)
class Config:
    """Everything a repository says about its tiers."""

    team: frozenset[str]
    reviewers: frozenset[str]  # Whose approvals count.
    line_limit: int
    allow: tuple[str, ...]
    allow_except: tuple[str, ...]
    release_author: str
    release_branches: tuple[str, ...]
    release_files: frozenset[str]
    release_line_checked: frozenset[str]
    release_lockfile: str
    release_packages: frozenset[str]
    bot_author: str
    bot_branches: dict[str, BotBranch]
    label: str = 'full-review'
    mode: str = 'small-change'
    second_review: SecondReview | None = None


def parse(text: str) -> Config:
    """Parse the TOML configuration file.

    A missing key is an error, not a default, except for `reviewers`, which is
    the team list if it isn't given, `label`, and `mode`, which is
    `small-change` if it isn't given. The `second-review` mode reads its own
    keys, and not the small-change tiers' ones.
    """
    try:
        d = tomllib.loads(text)
        mode = d.get('mode', 'small-change')
        if mode not in MODES:
            raise SystemExit(
                f'{PATH} has an unknown mode {mode!r}: use one of {", ".join(MODES)}.'
            )
        if mode == 'second-review':
            return _parse_second_review(d)
        release, bot = d['release'], d['bot']
        return Config(
            team=frozenset(login.lower() for login in d['team']),
            reviewers=frozenset(login.lower() for login in d.get('reviewers', d['team'])),
            line_limit=int(d['line-limit']),
            allow=tuple(d['low-risk']['allow']),
            allow_except=tuple(d['low-risk']['except']),
            release_author=release['author'],
            release_branches=tuple(release['branches']),
            release_files=frozenset(release['files']),
            release_line_checked=frozenset(release['line-checked']),
            release_lockfile=release['lockfile'],
            release_packages=frozenset(release['packages']),
            bot_author=bot['author'],
            bot_branches={
                name: BotBranch(frozenset(b['files']), b.get('lines'))
                for name, b in bot['branches'].items()
            },
            label=d.get('label', 'full-review'),
        )
    except KeyError as e:
        raise SystemExit(f'{PATH} is missing the {e.args[0]!r} key.') from None


def _parse_second_review(d: dict[str, Any]) -> Config:
    """The `second-review` mode: one approval, or two when a condition holds.

    A `KeyError` is left for `parse` to report.
    """
    table = d['second-review']
    rules: list[PathRule] = []
    for name, rule in table.get('paths', {}).items():
        unknown = set(rule) - {'reason', 'paths', 'except'}
        if unknown:
            raise SystemExit(
                f'{PATH}: [second-review.paths.{name}] has an unknown key {sorted(unknown)[0]!r}.'
            )
        if not rule['paths']:
            raise SystemExit(f'{PATH}: [second-review.paths.{name}] has no paths.')
        rules.append(
            PathRule(name, rule['reason'], tuple(rule['paths']), tuple(rule.get('except', ())))
        )
    unknown = set(table) - {'paths', 'dependency-files', 'outside-authors'}
    if unknown:
        raise SystemExit(f'{PATH}: [second-review] has an unknown key {sorted(unknown)[0]!r}.')
    outside = table.get('outside-authors', True)
    if not isinstance(outside, bool):
        raise SystemExit(f'{PATH}: `outside-authors` must be true or false.')
    team = d['team']
    return Config(
        team=frozenset(login.lower() for login in team),
        reviewers=frozenset(login.lower() for login in d.get('reviewers', team)),
        line_limit=int(d['line-limit']),
        allow=(),
        allow_except=(),
        release_author='',
        release_branches=(),
        release_files=frozenset(),
        release_line_checked=frozenset(),
        release_lockfile='',
        release_packages=frozenset(),
        bot_author='',
        bot_branches={},
        label=d.get('label', 'full-review'),
        mode='second-review',
        second_review=SecondReview(
            path_rules=tuple(rules),
            dependency_files=tuple(table.get('dependency-files', ())),
            outside_authors=outside,
        ),
    )
