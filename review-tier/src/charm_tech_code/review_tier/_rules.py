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


"""Which conditions ask for a second approval. Data in, a decision out: no network, no clock."""

from __future__ import annotations

import dataclasses
import fnmatch
import json
import re
import tomllib
from typing import TYPE_CHECKING, Any

from ._config import PATH

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from ._config import Config


@dataclasses.dataclass
class PullRequest:
    """What the rules need to know about a PR.

    `read` returns a file's text at the merge base (`'base'`) or the head
    (`'head'`), or None where the file doesn't exist.
    """

    author: str
    lines_changed: int
    files: list[tuple[str, str | None]]  # (path, previous path if renamed)
    labels_ever: set[str]  # Every label the PR has had, not only the current ones.
    read: Callable[[str, str], str | None]
    # Set when GitHub's list of commits or files stops short of the whole PR.
    incomplete: str | None = None

    def paths(self) -> Iterable[str]:
        """Every path the PR touches, including where a renamed file came from."""
        for path, previous in self.files:
            yield path
            if previous:
                yield previous


@dataclasses.dataclass(frozen=True)
class Decision:
    """How many approvals a PR needs, and why."""

    required: int
    reason: str


def decide(pr: PullRequest, cfg: Config) -> Decision:
    """One approval, unless a condition asks for two.

    Every condition is checked, not only the first that holds, so the output
    says everything that asked for a second approval.
    """
    reasons: list[str] = []
    if cfg.label in pr.labels_ever:
        reasons.append(
            f'The `{cfg.label}` label has been added to this PR (and stays counted if removed).'
        )
    if pr.incomplete:
        reasons.append(f'{pr.incomplete}.')
    for rule in cfg.path_rules:
        hits = [
            path
            for path in sorted(set(pr.paths()))
            if matches(path, rule.paths) and not matches(path, rule.paths_except)
        ]
        if hits:
            reasons.append(f'It changes {rule.reason} (`{rule.name}`): {_list_paths(hits)}.')
    added = added_dependencies(pr, cfg.dependency_files)
    reasons += [f'A new dependency: {why}.' for why in added]
    if (
        cfg.outside_authors
        and pr.author.lower() not in cfg.team
        and pr.lines_changed >= cfg.line_limit
    ):
        reasons.append(
            f'@{pr.author} is not on the team list in `{PATH}`, and {pr.lines_changed} lines'
            f' changed (the limit is {cfg.line_limit}).'
        )
    if reasons:
        return Decision(2, ' '.join(reasons))
    names = ', '.join(f'`{r.name}`' for r in cfg.path_rules) or 'none configured'
    return Decision(
        1,
        f'No second-review condition holds: no changed path is in a path rule ({names}),'
        ' no dependency file adds a package, and the author is on the team list or'
        ' under the line limit.',
    )


def _list_paths(paths: list[str]) -> str:
    shown = ', '.join(f'`{p}`' for p in paths[:5])
    return shown + (f' and {len(paths) - 5} more' if len(paths) > 5 else '')


def added_dependencies(pr: PullRequest, patterns: Iterable[str]) -> list[str]:
    """A description of each package a dependency file gains, by file.

    A version bump of a package that is already there isn't an addition. A
    file the check can't read (an unknown kind, or one that doesn't parse)
    counts as adding a dependency, since nothing shows that it doesn't.
    """
    out: list[str] = []
    for path in sorted({p for p, _ in pr.files}):
        if not matches(path, patterns):
            continue
        base, head = pr.read(path, 'base'), pr.read(path, 'head')
        if head is None:
            continue  # A dependency file that was removed adds nothing.
        try:
            names = package_names(path, base) if base is not None else set()
            new = sorted(package_names(path, head) - names)
        # TOMLDecodeError and JSONDecodeError are both ValueErrors. The others
        # are a file that parses but isn't shaped like a dependency file.
        except (ValueError, AttributeError, TypeError) as e:
            out.append(f'`{path}` changed, and its packages could not be read ({e})')
            continue
        if new:
            out.append(f'`{path}` adds {", ".join(f"`{n}`" for n in new)}')
    return out


_REQUIREMENT = re.compile(r'\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)')


def _normalise(name: str) -> str:
    """A package name as PEP 503 compares it: case and `-_.` runs don't matter."""
    return re.sub(r'[-_.]+', '-', name).lower()


def _requirement_names(requirements: Iterable[Any]) -> set[str]:
    """The package names in a list of PEP 508 strings. Other entries are skipped."""
    names: set[str] = set()
    for r in requirements:
        if isinstance(r, str) and (m := _REQUIREMENT.match(r)):
            names.add(_normalise(m[1]))
    return names


_NPM_KEYS = ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies')


def package_names(path: str, text: str) -> set[str]:
    """Every package a dependency file names.

    The kind of file comes from its name: `uv.lock`, `pyproject.toml`, a
    requirements `.txt` file, `package.json` or `package-lock.json`.

    For `uv.lock` that is every locked package, so a new indirect dependency is
    a new package. For `pyproject.toml` it is the project's dependencies, its
    optional dependencies, its dependency groups, its build requirements and
    uv's `dev-dependencies`. For the npm files it is the declared dependencies,
    or every installed package in the lock. Raises ValueError for a file of
    another kind, or one that doesn't parse.
    """
    name = path.rsplit('/', 1)[-1]
    if name == 'uv.lock':
        return {_normalise(p['name']) for p in tomllib.loads(text).get('package', [])}
    if name == 'pyproject.toml':
        d = tomllib.loads(text)
        project = d.get('project', {})
        lists = [project.get('dependencies', []), d.get('build-system', {}).get('requires', [])]
        lists += project.get('optional-dependencies', {}).values()
        lists += d.get('dependency-groups', {}).values()
        lists.append(d.get('tool', {}).get('uv', {}).get('dev-dependencies', []))
        return {n for items in lists for n in _requirement_names(items)}
    if name == 'package.json':
        d = json.loads(text)
        return {n for key in _NPM_KEYS for n in d.get(key, {})}
    if name == 'package-lock.json':
        # Keys are install paths such as `node_modules/a/node_modules/b`; the
        # package is the last part. The root project is the empty key.
        packages = json.loads(text).get('packages', {})
        return {k.rsplit('node_modules/', 1)[-1] for k in packages if k}
    if name.endswith('.txt'):
        lines = (line.split('#', 1)[0].strip() for line in text.splitlines())
        return _requirement_names(line for line in lines if line and not line.startswith('-'))
    raise ValueError('not a dependency file the check knows how to read')


def matches(path: str, patterns: Iterable[str]) -> str | None:
    """The first glob that matches `path`, or None. `*` matches across `/`."""
    return next((p for p in patterns if fnmatch.fnmatchcase(path, p)), None)


def approvers(reviews: list[dict[str, Any]], author: str, reviewers: frozenset[str]) -> list[str]:
    """The reviewers whose latest decision on the PR is still an approval.

    `reviews` is the REST API's list, which is oldest first. A comment doesn't
    change a reviewer's decision; requesting changes, or having the approval
    dismissed (by hand, or by a push), takes it away. Only the logins in
    `reviewers` (lowercase) count, as anyone can approve a PR on a public
    repository. Bots and the author don't count, and each reviewer counts once.
    """
    latest: dict[str, str] = {}
    for r in reviews:
        user = r.get('user') or {}
        login = user.get('login')
        if (
            not login
            or login == author
            or user.get('type') == 'Bot'
            or login.lower() not in reviewers
        ):
            continue
        if r.get('state') in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'):
            latest[login] = r['state']
    return sorted(login for login, state in latest.items() if state == 'APPROVED')
