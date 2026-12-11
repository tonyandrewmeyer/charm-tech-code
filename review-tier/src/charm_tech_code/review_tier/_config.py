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

PATH = '.github/review-tier.toml'


@dataclasses.dataclass(frozen=True)
class PathRule:
    """A condition that holds when a changed path matches its globs."""

    name: str
    reason: str  # What the paths are, for the check's output.
    paths: tuple[str, ...]
    paths_except: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Config:
    """Everything a repository says about when a PR needs a second approval."""

    team: frozenset[str]
    reviewers: frozenset[str]  # Whose approvals count.
    line_limit: int
    path_rules: tuple[PathRule, ...]
    # Files whose added packages ask for a second approval. The kind of file
    # (`uv.lock`, `pyproject.toml` or a requirements file) comes from its name.
    dependency_files: tuple[str, ...]
    # Whether a PR from an author not on the team list, at or over the line
    # limit, asks for a second approval.
    outside_authors: bool = True
    label: str = 'full-review'


def parse(text: str) -> Config:
    """Parse the TOML configuration file.

    A missing key is an error, not a default, except for `reviewers`, which is
    the team list if it isn't given, `label`, `dependency-files`,
    `outside-authors` and `except`. An unknown key in `[second-review]` or a
    path rule is an error too.
    """
    try:
        d = tomllib.loads(text)
        table = d['second-review']
        rules: list[PathRule] = []
        for name, rule in table.get('paths', {}).items():
            unknown = set(rule) - {'reason', 'paths', 'except'}
            if unknown:
                raise SystemExit(
                    f'{PATH}: [second-review.paths.{name}] has an unknown key'
                    f' {sorted(unknown)[0]!r}.'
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
            path_rules=tuple(rules),
            dependency_files=tuple(table.get('dependency-files', ())),
            outside_authors=outside,
            label=d.get('label', 'full-review'),
        )
    except KeyError as e:
        raise SystemExit(f'{PATH} is missing the {e.args[0]!r} key.') from None
