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

"""Unit tests for the changelog package.

The specification here is what `canonical/operator`'s `release.py` does, so
the large fixtures follow the shape of two operator releases: the same
ranges, the same pull-request numbers, the same distribution of commit types
and the same shapes of author address. The prose is invented. Nobody's name,
email address or commit subject in this file belongs to a real person or a
real commit, and the fixtures are more fun to read for it.

What the fixtures do preserve, because the tests turn on it, is structure:
the merge order of a range, the eleven `chore` pull requests in 3.8.2 that
must not reach the output, a subject carrying a second colon (`:name:`), one
carrying an apostrophe, backticked code spans, two commits sharing a subject,
and one `Reverts owner/repo#N` body. Invent a fixture that drops one of those
and the test it was there for stops testing anything.

Commit *bodies* are elided. A real `git log` body is the whole pull-request
description, which is kilobytes per commit and none of which is read except a
`Reverts owner/repo#N` line, so the fixtures carry the bodies that matter and
empty strings everywhere else.
"""

from __future__ import annotations

import contextlib
import datetime
import email.message
import io
import json
import pathlib
import urllib.error
from unittest import mock

import pytest

from charm_tech_code.changelog import _cli
from charm_tech_code.changelog._authors import credit_for
from charm_tech_code.changelog._constants import (
    CATEGORIES,
    CATEGORY_HEADINGS,
    CHARM_TECH_TEAM,
    GIT_LOG_FORMAT,
    MINOR_BUMP_CATEGORIES,
)
from charm_tech_code.changelog._format import (
    commit_type_to_category,
    format_changes,
    format_release_notes,
)
from charm_tech_code.changelog._models import Change
from charm_tech_code.changelog._parse import (
    code_spans,
    parse_git_log,
    public_names,
    spell_out,
    unlisted_changes,
)
from charm_tech_code.changelog._version import MINOR, PATCH, infer_bump_size, next_version

# The team that maintains the repository the fixtures come from: emails,
# which is what a git log carries, and handles, which is what release notes
# carry. The people are invented -- the shapes of their addresses are the
# point, not who they are -- but the shapes are ones observed in operator's
# history. Two bot addresses are in here as well, because a bot is not a
# contributor to thank either; nothing in these tests depends on that, since
# every bot commit in the fixtures is a `chore` and dropped before it could
# be credited.
OPERATOR_TEAM = (
    '@focal-fossa',
    '@precise-pangolin',
    '@trusty-tahr',
    '@hardy-heron',
    '@warty-warthog',
    '@maverick-meerkat',
    'focal.fossa@canonical.com',
    'precise.pangolin@canonical.com',
    'trusty.tahr@canonical.com',
    'hardy.heron@canonical.com',
    'charm.tech+prints-charming-bot@canonical.com',
    '49699333+charm-tech-testbot[bot]@users.noreply.github.com',
)

# The repository every fixture here comes from, and so the one the
# pull-request links are built against.
REPO = 'canonical/operator'

FOCAL = ('Focal Fossa', 'focal.fossa@canonical.com')
PRECISE = ('Precise Pangolin', 'precise.pangolin@canonical.com')
TRUSTY = ('Trusty Tahr', 'trusty.tahr@canonical.com')
CHARMBOT = ('charm-tech-testbot[bot]', '49699333+charm-tech-testbot[bot]@users.noreply.github.com')
PRINTS_CHARMING = ('Prints Charming', 'charm.tech+prints-charming-bot@canonical.com')
# Three shapes of contributor from outside the team, all observed in
# operator's history, and the reason `_authors` is not two lines long:
# Ducky Debugger and Sidecar Sid commit under GitHub no-reply addresses, so a
# handle falls out of the email; Bundle Ojoy does not, so there is no handle
# to be had and the name is the credit.
DUCKY = ('Ducky Debugger', '46688206+ducky-debugger@users.noreply.github.com')
SIDECAR = ('Sidecar Sid', '126195429+sidecar-sid@users.noreply.github.com')
BUNDLE = ('Bundle Ojoy', 'bundle@ojoy.example')


def git_log(*commits: tuple[tuple[str, str], str, str]) -> str:
    """Build `GIT_LOG_FORMAT` text out of (author, subject, body) triples.

    This is what `git log --format="$(changelog git-log-format)"` would have
    written, assembled here so that a fixture can be read: the separators are
    control characters, and a checked-in file full of them is not reviewable.
    `test_the_fixture_format_is_the_format_git_is_asked_for` pins the two
    against each other so this cannot drift into testing a private dialect.
    """
    return ''.join(
        f'\x1e{name}\x1f{email}\x1f{subject}\x1f{body}' for (name, email), subject, body in commits
    )


# Twenty-three pull requests in the shape `git log --reverse 3.8.1..3.8.2`
# gives them: author name, author email and squash-commit subject, in merge
# order. The numbers and the order are the range's; the subjects are made up.
# Eleven of these are `chore` and must not reach either output, which is what
# `OPERATOR_3_8_2_CHORE_PRS` below is for.
OPERATOR_3_8_2_COMMITS = (
    (FOCAL, 'chore: adjust versions after release (#2670)', ''),
    (FOCAL, 'docs: give each warning a stable :name: anchor to cling to (#2524)', ''),
    (FOCAL, 'ci: point the DB charm tests at the repo that moved house (#2551)', ''),
    (CHARMBOT, 'chore: bump cryptography from 48.0.1 to 50.0.0 (#2682)', ''),
    (DUCKY, 'fix: stop the framework mistaking two notices for twins (#2684)', ''),
    (CHARMBOT, 'chore: bump the actions group across 1 directory with 8 updates (#2674)', ''),
    (CHARMBOT, 'chore: bump the runtime group across 1 directory with 4 updates (#2691)', ''),
    (FOCAL, 'docs: reword the sentences the spell-checker keeps side-eyeing (#2695)', ''),
    (PRINTS_CHARMING, 'chore: update charm pins (#2582)', ''),
    (
        CHARMBOT,
        'chore: bump the dev-tooling group in /examples/httpbin-demo with 2 updates (#2675)',
        '',
    ),
    (CHARMBOT, 'chore: bump the charm-tech group across 1 directory with 3 updates (#2697)', ''),
    (FOCAL, 'docs: stop dressing cross-references up as quotations (#2666)', ''),
    (PRECISE, 'ci: switch the example charm tests to a `k8s` preset (#2696)', ''),
    (
        FOCAL,
        'docs: make the sample test do something other than pass (#2664)',
        '',
    ),
    (FOCAL, 'ci: crawl back to the upstream concierge presets (#2699)', ''),
    (
        PRECISE,
        'docs: replace `requests` with `urllib` in the tutorial tests (#2687)',
        '',
    ),
    (FOCAL, "fix: don't put words in an unknown status's mouth (#2700)", ''),
    (CHARMBOT, 'chore: bump the dev-tooling group with 4 updates (#2676)', ''),
    (PRINTS_CHARMING, 'chore: update charm pins (#2701)', ''),
    (FOCAL, "chore: adopt ruff 0.16's new lint conventions (#2698)", ''),
    (FOCAL, 'docs: point people at spread without the charmcraft detour (#2706)', ''),
    (TRUSTY, 'docs: move the integration-testing advice into a howto of its own (#2662)', ''),
    (PRECISE, 'chore: update changelog and versions for 3.8.2 release (#2716)', ''),
)

# The PR numbers of the eleven `chore` pull requests in that release. None of
# them may appear anywhere in either rendered output.
OPERATOR_3_8_2_CHORE_PRS = (
    '2670',
    '2682',
    '2674',
    '2691',
    '2582',
    '2675',
    '2697',
    '2676',
    '2701',
    '2698',
    '2716',
)


# Four pull requests from the 3.7.1..3.8.0 range, trimmed to the ones that
# carry a breaking change: a `refactor!`, and three ordinary entries for it
# to be sorted ahead of.
OPERATOR_BREAKING_COMMITS = (
    (FOCAL, 'refactor: swap jsonpatch for a dict-diff we can read (#2578)', ''),
    (
        FOCAL,
        'refactor!: rehome the otlp-json package inside ops-tracing (#2585)',
        '',
    ),
    (FOCAL, 'feat: note which socket Pebble was shouting into (#2555)', ''),
    (FOCAL, 'fix: tear down `Runtime.exec()` when the charm throws a wobbly (#2581)', ''),
)

# Six commits from the 3.7.1..3.8.0 range, in merge order, chosen for what
# they carry rather than trimmed for length: a revert (#2568) together with
# the pull request it reverts (#2538), and one of each shape of outside
# contributor. The revert's body is the one body here that is not elided,
# because the `Reverts owner/repo#N` line in it is what pairs the two.
#
# The revert reverts a `chore`, which the changelog drops anyway, so this
# range exercises the pairing rather than the routing; `TestRevert` covers
# the routing.
OPERATOR_REVERT_RANGE_COMMITS = (
    (SIDECAR, 'fix: treat remote unit zero as a real unit (#2454)', ''),
    (BUNDLE, 'docs: tidy the small snags in the K8s tutorial (#2540)', ''),
    (FOCAL, 'docs: link to the Ubuntu Code of Conduct instead of copying it (#2564)', ''),
    (CHARMBOT, 'chore: bump opentelemetry-api from 1.37.0 to 1.42.1 (#2538)', ''),
    (
        FOCAL,
        'revert: "chore: bump opentelemetry-api from 1.37.0 to 1.42.1" (#2568)',
        'Reverts canonical/operator#2538\n\nTriggers warnings on 3.10.\n',
    ),
    (
        ('Hook Hooligan', 'hook.hooligan@example.com'),
        'docs: say what to call a charm with no workload (#2496)',
        '',
    ),
)

OPERATOR_3_8_2_LOG = git_log(*OPERATOR_3_8_2_COMMITS)
OPERATOR_BREAKING_LOG = git_log(*OPERATOR_BREAKING_COMMITS)
OPERATOR_REVERT_RANGE_LOG = git_log(*OPERATOR_REVERT_RANGE_COMMITS)


class TestWholeRelease:
    """The 3.8.2 fixture, end to end."""

    # A git log carries no compare link, so a caller that wants one supplies
    # it. This is what `changelog release-notes --compare-url` takes.
    compare_url = 'https://github.com/canonical/operator/compare/3.8.1...3.8.2'

    @pytest.fixture
    def categories(self) -> dict[str, list[Change]]:
        return parse_git_log(OPERATOR_3_8_2_LOG, team=OPERATOR_TEAM, repo=REPO)

    def test_categories(self, categories):
        # Twelve of the twenty-three pull requests survive, in merge order.
        # Only #2684 carries a credit: its author is the one contributor in
        # this range who is not on the team.
        assert categories == {
            'breaking': [],
            'feat': [],
            'fix': [
                Change(
                    'Stop the framework mistaking two notices for twins',
                    2684,
                    '@ducky-debugger',
                ),
                Change("Don't put words in an unknown status's mouth", 2700),
            ],
            'docs': [
                Change('Give each warning a stable :name: anchor to cling to', 2524),
                Change('Reword the sentences the spell-checker keeps side-eyeing', 2695),
                Change('Stop dressing cross-references up as quotations', 2666),
                Change('Make the sample test do something other than pass', 2664),
                Change('Replace `requests` with `urllib` in the tutorial tests', 2687),
                Change('Point people at spread without the charmcraft detour', 2706),
                Change(
                    'Move the integration-testing advice into a howto of its own',
                    2662,
                ),
            ],
            'test': [],
            'refactor': [],
            'perf': [],
            'ci': [
                Change('Point the DB charm tests at the repo that moved house', 2551),
                Change('Switch the example charm tests to a `k8s` preset', 2696),
                Change('Crawl back to the upstream concierge presets', 2699),
            ],
            'revert': [],
            'unknown': [],
        }

    def test_chore_is_dropped(self, categories):
        # Eleven of the twenty-three pull requests are `chore`, and none of
        # them reaches the output. Deliberate: dependency bumps, charm-pin
        # updates and the release's own version bump are not changelog
        # material.
        notes = format_release_notes(categories, self.compare_url)
        entry = format_changes(categories, '3.8.2', datetime.date(2026, 8, 31), repo=REPO)
        assert 'chore' not in notes.lower()
        assert 'chore' not in entry.lower()
        for pr in OPERATOR_3_8_2_CHORE_PRS:
            assert pr not in notes, f'chore PR #{pr} leaked into the release notes'
            assert pr not in entry, f'chore PR #{pr} leaked into the changelog entry'

    def test_new_contributors_section_is_dropped(self, categories):
        notes = format_release_notes(categories, self.compare_url)
        assert 'New Contributors' not in notes
        assert 'made their first contribution' not in notes

    def test_changes_entry(self, categories):
        # The 3.8.2 entry, in the layout operator's CHANGES.md uses: section
        # order, bullet order within each section, and the blank lines
        # between them. The summaries are invented but the arrangement is
        # not, and the arrangement is what this asserts.
        #
        # Note that #2684 is credited. `release.py` discarded the author of
        # every entry, so the shipped file credited nobody, and a
        # contributor from outside the team went unthanked -- which is the
        # whole of the argument for doing it here.
        assert (
            format_changes(categories, '3.8.2', datetime.date(2026, 8, 31), repo=REPO)
            == """\
# 3.8.2 - 31 August 2026

## Fixes

* Stop the framework mistaking two notices for twins by @ducky-debugger ([#2684](https://github.com/canonical/operator/pull/2684))
* Don't put words in an unknown status's mouth ([#2700](https://github.com/canonical/operator/pull/2700))

## Documentation

* Give each warning a stable :name: anchor to cling to ([#2524](https://github.com/canonical/operator/pull/2524))
* Reword the sentences the spell-checker keeps side-eyeing ([#2695](https://github.com/canonical/operator/pull/2695))
* Stop dressing cross-references up as quotations ([#2666](https://github.com/canonical/operator/pull/2666))
* Make the sample test do something other than pass ([#2664](https://github.com/canonical/operator/pull/2664))
* Replace `requests` with `urllib` in the tutorial tests ([#2687](https://github.com/canonical/operator/pull/2687))
* Point people at spread without the charmcraft detour ([#2706](https://github.com/canonical/operator/pull/2706))
* Move the integration-testing advice into a howto of its own ([#2662](https://github.com/canonical/operator/pull/2662))

## CI

* Point the DB charm tests at the repo that moved house ([#2551](https://github.com/canonical/operator/pull/2551))
* Switch the example charm tests to a `k8s` preset ([#2696](https://github.com/canonical/operator/pull/2696))
* Crawl back to the upstream concierge presets ([#2699](https://github.com/canonical/operator/pull/2699))

"""
        )

    def test_release_notes(self, categories):
        assert (
            format_release_notes(categories, self.compare_url)
            == """\
## What's Changed

### Fixes
* Stop the framework mistaking two notices for twins by @ducky-debugger in #2684
* Don't put words in an unknown status's mouth in #2700

### Documentation
* Give each warning a stable :name: anchor to cling to in #2524
* Reword the sentences the spell-checker keeps side-eyeing in #2695
* Stop dressing cross-references up as quotations in #2666
* Make the sample test do something other than pass in #2664
* Replace `requests` with `urllib` in the tutorial tests in #2687
* Point people at spread without the charmcraft detour in #2706
* Move the integration-testing advice into a howto of its own in #2662

### CI
* Point the DB charm tests at the repo that moved house in #2551
* Switch the example charm tests to a `k8s` preset in #2696
* Crawl back to the upstream concierge presets in #2699

**Full Changelog**: https://github.com/canonical/operator/compare/3.8.1...3.8.2"""
        )

    def test_the_date_is_the_one_it_is_given(self, categories):
        entry = format_changes(categories, '3.8.2', datetime.date(2020, 1, 2), repo=REPO)
        assert entry.startswith('# 3.8.2 - 02 January 2020\n')


class TestBreakingChange:
    """A `!` moves an entry into its own category."""

    # Supplied by the caller, the way `--compare-url` does: see
    # `TestWholeRelease`.
    compare_url = 'https://github.com/canonical/operator/compare/3.7.1...3.8.0'

    @pytest.fixture
    def categories(self) -> dict[str, list[Change]]:
        return parse_git_log(OPERATOR_BREAKING_LOG, team=OPERATOR_TEAM, repo=REPO)

    def test_breaking_entry_has_no_type_prefix(self, categories):
        assert categories['breaking'] == [
            Change('Rehome the otlp-json package inside ops-tracing', 2585)
        ]

    def test_breaking_entry_is_not_also_in_its_own_type(self, categories):
        # The `!` moves the entry rather than copying it, so #2585 leaves
        # `refactor` and #2578, which has no `!`, is all that is left there.
        assert categories['refactor'] == [
            Change('Swap jsonpatch for a dict-diff we can read', 2578)
        ]

    def test_release_notes_put_breaking_first_with_a_warning(self, categories):
        assert (
            format_release_notes(categories, self.compare_url)
            == """\
## What's Changed

### Breaking Changes
There are breaking changes in this release. Please review them carefully:

* Rehome the otlp-json package inside ops-tracing in #2585

### Features
* Note which socket Pebble was shouting into in #2555

### Fixes
* Tear down `Runtime.exec()` when the charm throws a wobbly in #2581

### Refactoring
* Swap jsonpatch for a dict-diff we can read in #2578

**Full Changelog**: https://github.com/canonical/operator/compare/3.7.1...3.8.0"""
        )

    def test_changes_entry_puts_breaking_first_without_the_warning(self, categories):
        # The warning sentence belongs to the release notes only. A
        # `CHANGES.md` entry is a list, and gets the heading alone.
        assert (
            format_changes(categories, '3.8.0', datetime.date(2026, 6, 30), repo=REPO)
            == """\
# 3.8.0 - 30 June 2026

## Breaking Changes

* Rehome the otlp-json package inside ops-tracing ([#2585](https://github.com/canonical/operator/pull/2585))

## Features

* Note which socket Pebble was shouting into ([#2555](https://github.com/canonical/operator/pull/2555))

## Fixes

* Tear down `Runtime.exec()` when the charm throws a wobbly ([#2581](https://github.com/canonical/operator/pull/2581))

## Refactoring

* Swap jsonpatch for a dict-diff we can read ([#2578](https://github.com/canonical/operator/pull/2578))

"""
        )


class TestFormatReleaseNotes:
    def empty(self) -> dict[str, list[Change]]:
        return {category: [] for category in CATEGORIES}

    def test_empty_release(self):
        assert format_release_notes(self.empty(), None) == "## What's Changed\n"

    def test_categories_render_in_the_declared_order(self):
        categories = self.empty()
        for category in ('revert', 'ci', 'feat', 'fix'):
            categories[category] = [Change(f'A {category} change', 1)]
        headings = [
            line
            for line in format_release_notes(categories, None).splitlines()
            if line.startswith('###')
        ]
        assert headings == ['### Features', '### Fixes', '### CI', '### Reverted']

    def test_the_compare_url_becomes_the_closing_line(self):
        # The caller passes the link; the prefix is the package's, so that
        # notes rendered here read the same as notes rendered by GitHub.
        notes = format_release_notes(self.empty(), 'https://example.com/x')
        assert notes.endswith('**Full Changelog**: https://example.com/x')


class TestFormatChanges:
    def entry(self, change: Change) -> str:
        categories: dict[str, list[Change]] = {category: [] for category in CATEGORIES}
        categories['fix'] = [change]
        return format_changes(categories, '1.2.3', datetime.date(2026, 9, 10), repo=REPO)

    def test_the_pull_request_url_is_rendered_as_a_markdown_link(self):
        # A Markdown link rather than a bare `#2684`: a CHANGES.md is read in
        # an editor, on PyPI and in the docs as well as on GitHub, and only
        # GitHub turns `#2684` into a link.
        assert '* A fix ([#2684](https://github.com/canonical/operator/pull/2684))' in self.entry(
            Change('A fix', 2684)
        )

    def test_a_change_with_no_pr_gets_no_reference(self):
        # A commit pushed straight to the branch has no pull request, and is
        # still a change that shipped. It is listed with nothing after it
        # rather than with a placeholder: a reader can act on "there is no
        # pull request for this", where a question mark only reads as
        # something having gone wrong.
        assert self.entry(Change('A fix')).endswith('* A fix\n\n')

    def test_the_credit_goes_before_the_reference(self):
        # `* <what> by <who> (<where>)`, which is the shape operator's own
        # hand-written entries use: `* Fix typos in code snippets by
        # @ducky-debugger (#1750)`.
        assert (
            '* A fix by @someone ([#2684](https://github.com/canonical/operator/pull/2684))'
            in self.entry(Change('A fix', 2684, '@someone'))
        )

    def test_a_credited_change_with_no_pr_keeps_the_credit(self):
        assert self.entry(Change('A fix', None, 'Bundle Ojoy')).endswith(
            '* A fix by Bundle Ojoy\n\n'
        )

    def test_empty_release(self):
        empty = {category: [] for category in CATEGORIES}
        assert format_changes(empty, '1.2.3', datetime.date(2026, 9, 10), repo=REPO) == (
            '# 1.2.3 - 10 September 2026\n\n'
        )

    def test_the_tag_is_used_verbatim(self):
        empty = {category: [] for category in CATEGORIES}
        assert format_changes(empty, '3.4.0b1', datetime.date(2026, 9, 10), repo=REPO).startswith(
            '# 3.4.0b1 - '
        )


class TestCommitTypeToCategory:
    def test_known_types(self):
        assert commit_type_to_category('feat') == 'Features'
        assert commit_type_to_category('fix') == 'Fixes'
        assert commit_type_to_category('docs') == 'Documentation'
        assert commit_type_to_category('test') == 'Tests'
        assert commit_type_to_category('ci') == 'CI'
        assert commit_type_to_category('perf') == 'Performance'
        assert commit_type_to_category('refactor') == 'Refactoring'
        assert commit_type_to_category('revert') == 'Reverted'
        assert commit_type_to_category('breaking') == 'Breaking Changes'

    def test_unknown_type_is_capitalised(self):
        assert commit_type_to_category('whatever') == 'Whatever'

    def test_chore_has_no_category(self):
        # It has no heading because it is not a category. That it still
        # returns something readable is a property of the fallback, not an
        # invitation to render it.
        assert 'chore' not in CATEGORY_HEADINGS
        assert 'chore' not in CATEGORIES

    def test_every_category_has_a_heading(self):
        # Otherwise a category would render under a capitalised version of
        # its own key, which is only ever right by accident.
        assert set(CATEGORIES) <= set(CATEGORY_HEADINGS)


# The `chore` half of the 3.8.2 fixture on its own: eleven pull requests,
# nothing else. A release with nothing in it but dependency bumps and charm
# pins is not hypothetical, and it is a patch.
OPERATOR_CHORE_ONLY_LOG = git_log(
    *(commit for commit in OPERATOR_3_8_2_COMMITS if commit[1].startswith('chore'))
)

# The one `!` pull request operator has merged into a 3.x release, by itself.
# The rest of the 3.7.1..3.8.0 range is what makes that release obviously a
# minor one; without it, the `!` has to carry the decision alone.
OPERATOR_BREAKING_ONLY_LOG = git_log((
    FOCAL,
    'refactor!: rehome the otlp-json package inside ops-tracing (#2585)',
    '',
))


def categories_of(log: str) -> dict[str, list[Change]]:
    return parse_git_log(log, team=OPERATOR_TEAM, repo=REPO)


class TestBumpSize:
    """The rule -- a `feat` in the range means minor, otherwise patch -- over whole ranges."""

    def test_a_release_with_no_features_is_a_patch(self):
        # 3.8.1 -> 3.8.2: two fixes, seven docs, three CI, eleven chore. It
        # shipped as a patch.
        assert infer_bump_size(categories_of(OPERATOR_3_8_2_LOG)) == PATCH

    def test_a_release_with_a_feature_is_a_minor(self):
        # 3.7.1 -> 3.8.0, trimmed: one `feat` (#2555) among four pull
        # requests. It shipped as a minor.
        assert infer_bump_size(categories_of(OPERATOR_BREAKING_LOG)) == MINOR

    def test_a_breaking_change_on_its_own_is_a_minor(self):
        # #2585 is a `refactor!`, so on the plain reading of the rule -- "a
        # `feat` in the range means minor" -- a release containing only it
        # would be a patch, and a breaking change would ship in a patch
        # release. A `!` does not infer a major bump, because we have decided
        # to let a breaking change ride in a minor when the impact has been
        # checked. Riding in a patch is not the same decision, and is not one
        # anyone has made. So a `!` means at least minor.
        assert infer_bump_size(categories_of(OPERATOR_BREAKING_ONLY_LOG)) == MINOR

    def test_a_breaking_feature_is_still_a_minor(self):
        # The regression this guards against: parsing *moves* a `!` entry out
        # of its real type, so a range whose only feature is a `feat!` has an
        # empty `feat` list. A rule that read `feat` alone would call this a
        # patch. operator has not merged a `feat!` into a 3.x release, so this
        # commit is made up rather than lifted.
        categories = categories_of(git_log((FOCAL, 'feat!: replace the framework API (#1)', '')))
        assert categories['feat'] == []
        assert infer_bump_size(categories) == MINOR

    def test_a_release_of_nothing_but_chores_is_a_patch(self):
        assert infer_bump_size(categories_of(OPERATOR_CHORE_ONLY_LOG)) == PATCH

    def test_an_empty_range_is_a_patch(self):
        assert infer_bump_size(categories_of('')) == PATCH

    def test_major_is_never_inferred(self):
        # Even with every category populated, including breaking. A major
        # release is the explicit version input's job.
        categories = {category: [Change(f'A {category} change', 1)] for category in CATEGORIES}
        assert infer_bump_size(categories) == MINOR

    def test_the_minor_categories_are_categories(self):
        # Otherwise this would be a second type list quietly diverging from
        # the first: a renamed category would stop being a minor bump without
        # anything saying so.
        assert set(MINOR_BUMP_CATEGORIES) <= set(CATEGORIES)


class TestNextVersion:
    """Applying a size to a version. Generic semver, and nothing beyond it."""

    def test_a_whole_range(self):
        # The two releases the fixtures above are taken from.
        assert next_version(previous='3.7.1', size=MINOR) == '3.8.0'
        assert next_version(previous='3.8.1', size=PATCH) == '3.8.2'

    def test_a_minor_bump_zeroes_the_patch(self):
        assert next_version(previous='3.8.2', size=MINOR) == '3.9.0'

    def test_components_are_numbers_not_digits(self):
        assert next_version(previous='3.9.9', size=PATCH) == '3.9.10'
        assert next_version(previous='2.23.16', size=PATCH) == '2.23.17'
        assert next_version(previous='3.9.1', size=MINOR) == '3.10.0'

    def test_surrounding_whitespace_is_tolerated(self):
        # `--previous "$(git describe --tags --abbrev=0)"` arrives with a
        # newline on it often enough to be worth not failing over.
        assert next_version(previous=' 3.8.1\n', size=PATCH) == '3.8.2'

    def test_a_dev_version_is_rejected(self):
        # The one that matters. Between releases `ops/version.py` holds
        # something like 3.9.0.dev0, and reaching for it as the previous
        # version is the easy mistake: it is a guess made by the last
        # post-release bump, not a version that was ever released. Bumping it
        # would skip a version, and stripping the suffix silently would
        # release whatever that guess happened to be.
        with pytest.raises(ValueError):
            next_version(previous='3.9.0.dev0', size=MINOR)

    def test_a_pre_release_is_rejected(self):
        for version in ('3.8.0b1', '3.8.0rc1', '3.8.0a1'):
            with pytest.raises(ValueError):
                next_version(previous=version, size=MINOR)

    def test_a_tag_that_is_not_a_version_is_rejected(self):
        for previous in ('v3.8.1', '3.8', '', 'main'):
            with pytest.raises(ValueError):
                next_version(previous=previous, size=PATCH)

    def test_an_unknown_size_is_rejected(self):
        # Including 'major', which is not a size this package produces.
        with pytest.raises(ValueError):
            next_version(previous='3.8.1', size='major')  # type: ignore[arg-type]

    def test_the_error_points_at_the_way_out(self):
        with pytest.raises(ValueError) as excinfo:
            next_version(previous='3.9.0.dev0', size=MINOR)
        assert 'explicitly' in str(excinfo.value)


class TestGitLogParse:
    """The primary input: commit subjects, which is what the convention governs."""

    def parse(self, *commits: tuple[tuple[str, str], str, str]) -> dict[str, list[Change]]:
        return parse_git_log(git_log(*commits), team=OPERATOR_TEAM, repo=REPO)

    def test_the_fixture_format_is_the_format_git_is_asked_for(self):
        # `git_log` writes the separators by hand, so if the package ever
        # changed what it asks `git log` for, these fixtures would go on
        # passing while every real caller broke. The format string is the
        # contract; this is the only place it is checked against the fixtures.
        assert GIT_LOG_FORMAT == '%x1e%an%x1f%ae%x1f%s%x1f%b'

    def test_the_real_release(self):
        categories = parse_git_log(OPERATOR_3_8_2_LOG, team=OPERATOR_TEAM, repo=REPO)
        assert categories['fix'] == [
            Change('Stop the framework mistaking two notices for twins', 2684, '@ducky-debugger'),
            Change("Don't put words in an unknown status's mouth", 2700),
        ]
        assert categories['ci'] == [
            Change('Point the DB charm tests at the repo that moved house', 2551),
            Change('Switch the example charm tests to a `k8s` preset', 2696),
            Change('Crawl back to the upstream concierge presets', 2699),
        ]

    def test_the_pr_number_comes_off_the_subject(self):
        # The `(#N)` a squash merge appends, and the only thing the git log
        # says about the pull request. Over operator's last 300 commits every
        # subject has one.
        categories = self.parse((FOCAL, 'fix: polish the runes (#1234)', ''))
        assert categories['fix'] == [Change('Polish the runes', 1234)]

    def test_a_commit_with_no_pr_number_carries_none(self):
        # A commit pushed straight to the branch. operator has these, from
        # before the squash-merge policy: a subject with no `(#N)` suffix at
        # all. The change is real, so it is carried with nothing in the
        # number rather than with a placeholder that reads like a bug.
        categories = self.parse((FOCAL, 'fix: polish the runes', ''))
        assert categories['fix'] == [Change('Polish the runes', None)]

    def test_a_number_that_is_not_the_suffix_is_not_the_pr(self):
        # Only a trailing `(#N)` counts, so a summary that happens to mention
        # an issue does not get mistaken for one.
        categories = self.parse((FOCAL, 'fix: handle (#5) style input properly (#1234)', ''))
        assert categories['fix'] == [Change('Handle (#5) style input properly', 1234)]

    def test_chore_is_dropped_here_too(self):
        categories = self.parse((FOCAL, 'chore: bump a dependency (#1)', ''))
        assert all(not items for items in categories.values())

    def test_a_breaking_commit_moves_to_breaking(self):
        categories = self.parse((FOCAL, 'refactor!: move the kettle (#2585)', ''))
        assert categories['breaking'] == [Change('Move the kettle', 2585)]
        assert categories['refactor'] == []

    def test_a_scope_is_accepted_and_dropped(self):
        # `canonical/pebble` scopes most of its dependency bumps and a good
        # deal else, so this is a real shape and not a hypothetical one. The
        # scope does not reach the entry: see `COMMIT_SUBJECT_REGEX`.
        categories = self.parse((FOCAL, 'fix(reaper): polish the runes (#1)', ''))
        assert categories['fix'] == [Change('Polish the runes', 1)]

    def test_a_comma_separated_scope_is_one_scope(self):
        # `fix(cmdstate,wsutil):` is a real pebble subject, and the shape most
        # likely to be read as two groups by a regex written for one.
        categories = self.parse((FOCAL, 'fix(cmdstate,wsutil): polish the runes (#1)', ''))
        assert categories['fix'] == [Change('Polish the runes', 1)]

    def test_a_breaking_scoped_commit_is_still_breaking(self):
        categories = self.parse((FOCAL, 'feat(api)!: replace it (#1)', ''))
        assert categories['breaking'] == [Change('Replace it', 1)]

    def test_a_subject_that_is_not_conventional_is_uncategorised(self):
        # A merge commit, or anything from before the convention. These used
        # to be dropped silently; they are surfaced instead, verbatim and with
        # no invented type, so that the human reading the draft can place
        # them. `--no-merges` is now worth more than a recommendation.
        categories = self.parse(
            (FOCAL, "Merge remote-tracking branch 'source/main' into import-ops-scenario", ''),
            (FOCAL, 'Reorganise the scenario files.', ''),
            (FOCAL, 'fix: a genuine bug (#1)', ''),
        )
        assert categories['fix'] == [Change('A genuine bug', 1)]
        assert categories['unknown'] == [
            Change("Merge remote-tracking branch 'source/main' into import-ops-scenario", None),
            Change('Reorganise the scenario files.', None),
        ]
        assert sum(len(items) for items in categories.values()) == 3

    def test_a_security_advisory_merge_is_left_out(self):
        # GitHub's subject for merging an advisory's private fork. The fix in
        # it went out in its own security release, so it is neither listed
        # again nor credited, whoever's address it carries.
        categories = self.parse(
            (('Hazel Grouse', 'hazel@example.com'), 'Merge commit from fork', '* fix: a leak'),
            (FOCAL, 'fix: a genuine bug (#1)', ''),
        )
        assert categories['unknown'] == []
        assert categories['fix'] == [Change('A genuine bug', 1)]

    def test_code_in_a_summary_gets_backticks(self):
        categories = self.parse(
            (FOCAL, "fix: treat an _Abort(0) from the charm's __init__ as success (#1)", ''),
        )
        assert categories['fix'] == [
            Change("Treat an `_Abort(0)` from the charm's `__init__` as success", 1)
        ]

    def test_a_summary_that_starts_with_code_is_not_capitalised(self):
        categories = self.parse((FOCAL, 'fix: _private_thing no longer leaks (#1)', ''))
        assert categories['fix'] == [Change('`_private_thing` no longer leaks', 1)]

    def test_an_unrecognised_commit_type_is_uncategorised_with_its_type(self):
        # `style` is not a category and not in `IGNORED_TYPES`, so it is a
        # surprise: either a typo or a repository without the PR-title check.
        # The type is kept, because it is the thing that has to be fixed.
        categories = self.parse(
            (FOCAL, 'style: reflow the docstrings (#1)', ''),
            (FOCAL, 'fixs: a typo in the type (#2)', ''),
        )
        assert categories['unknown'] == [
            Change('Style: Reflow the docstrings', 1),
            Change('Fixs: A typo in the type', 2),
        ]

    def test_a_chore_is_still_dropped_silently(self):
        # `chore` is a real type that is deliberately not rendered, which is
        # what distinguishes it from the unrecognised ones above.
        categories = self.parse(
            (FOCAL, 'chore: bump the dependencies (#1)', ''),
            (FOCAL, 'fix: a genuine bug (#2)', ''),
        )
        assert categories['unknown'] == []
        assert sum(len(items) for items in categories.values()) == 1

    def test_a_body_does_not_end_a_record(self):
        # The reason the format uses control characters: a commit body is
        # arbitrary text with blank lines in it, so anything line-oriented
        # would lose track of where the next commit starts.
        categories = self.parse(
            (FOCAL, 'fix: the first (#1)', 'A body.\n\nWith a blank line.\n\n* And a bullet.\n'),
            (FOCAL, 'fix: the second (#2)', ''),
        )
        assert categories['fix'] == [Change('The first', 1), Change('The second', 2)]

    def test_an_empty_log_is_every_category_empty(self):
        assert parse_git_log('') == {category: [] for category in CATEGORIES}

    def test_trailing_whitespace_between_records_is_tolerated(self):
        # `git log` output arrives with a newline on the end of it.
        categories = parse_git_log(
            git_log((FOCAL, 'fix: polish the runes (#1)', '')) + '\n', team=OPERATOR_TEAM
        )
        assert categories['fix'] == [Change('Polish the runes', 1)]


class TestCodeSpans:
    """Backticks round the words in a summary that are plainly code."""

    @pytest.mark.parametrize(
        ('summary', 'expected'),
        [
            ('make _CharmSpec covariant', 'make `_CharmSpec` covariant'),
            ('dunder __init__ and __call__', 'dunder `__init__` and `__call__`'),
            ('treat _Abort(0) as success', 'treat `_Abort(0)` as success'),
            ('raise RelationNotFoundError', 'raise `RelationNotFoundError`'),
            ('raise ops.ModelError here', 'raise `ops.ModelError` here'),
            ('a DeprecationWarning for it', 'a `DeprecationWarning` for it'),
            ('call load_config() first', 'call `load_config()` first'),
            # One call inside another, which 3.11.0's review wrapped by hand.
            (
                "accept SQLiteStorage(Path(':memory:')) too",
                "accept `SQLiteStorage(Path(':memory:'))` too",
            ),
            ('read ops._private.yaml', 'read `ops._private.yaml`'),
            # Dotted names and constants, which 3.10.0's titles left bare
            # and its review wrapped by hand.
            (
                'drop typing.cast where narrowing can do the work',
                'drop `typing.cast` where narrowing can do the work',
            ),
            ('ops.hookcmds returns all the data', '`ops.hookcmds` returns all the data'),
            (
                'use CheckLevel.UNSET in testing.CheckInfo',
                'use `CheckLevel.UNSET` in `testing.CheckInfo`',
            ),
            ('update advice about uv.lock', 'update advice about `uv.lock`'),
            ('refactor test_charm.py', 'refactor `test_charm.py`'),
            ('use pytest_jubilant.Juju', 'use `pytest_jubilant.Juju`'),
            ('fix pre-commit.yaml', 'fix `pre-commit.yaml`'),
            ('a public event in ops.testing.', 'a public event in `ops.testing`.'),
            ('drop unused MODEL_SETTINGS', 'drop unused `MODEL_SETTINGS`'),
            # Paths, snake_case names and hook tools, which 3.10.1's titles
            # left bare and its review wrapped by hand.
            (
                'move Pebble layer combining into ops/_private/pebble_layers.py',
                'move Pebble layer combining into `ops/_private/pebble_layers.py`',
            ),
            ('lint docs/custom_conf.py too', 'lint `docs/custom_conf.py` too'),
            ('lint .github/workflows/ci.yaml', 'lint `.github/workflows/ci.yaml`'),
            ('reject trailing input in parse_rfc3339', 'reject trailing input in `parse_rfc3339`'),
            ('skip symlinks in push_path', 'skip symlinks in `push_path`'),
            (
                'allow network-get for container-scoped endpoints',
                'allow `network-get` for container-scoped endpoints',
            ),
            ('produce the YAML in relation-set', 'produce the YAML in `relation-set`'),
            ('use secret-info-get', 'use `secret-info-get`'),
        ],
    )
    def test_code_is_wrapped(self, summary: str, expected: str):
        assert code_spans(summary) == expected

    @pytest.mark.parametrize(
        'summary',
        [
            'raise an Error when the kettle boils',
            'encode dropped counts per OTLP/JSON',
            'link to the docs, e.g. the how-to guides',
            'replace links by canonical.com/juju',
            'switch to https://documentation.ubuntu.com/ops',
            'mention someone@example.com',
            'upgrade the K8s tutorial to api-demo-server 3.0.0',
            'support Python 3.14 (the new one)',
            'record trace data with opentelemetry-sdk 1.45',
            'detect Pydantic dataclasses from before 2.11',
            'let charms set `on` without a type: ignore',
            'accept a file and/or a directory',
            'run the unit-tests with status-quo defaults',
            'link to canonical.com/juju/docs/index.html',
            'see https://github.com/canonical/operator/blob/main/ops/model.py',
            'add a relation-getter helper',
        ],
    )
    def test_words_are_left_alone(self, summary: str):
        assert code_spans(summary) == summary

    def test_existing_backticks_are_not_doubled(self):
        summary = 'raise `RelationNotFoundError` from `_Abort(0)` and _Other'
        assert code_spans(summary) == 'raise `RelationNotFoundError` from `_Abort(0)` and `_Other`'

    def test_running_it_twice_changes_nothing(self):
        once = code_spans("treat an _Abort(0) from the charm's __init__ as ModelError")
        assert code_spans(once) == once

    def test_a_name_that_starts_a_summary_is_not_capitalised(self):
        # 3.10.0's changelog had "Fix: Ops.hookcmds returns all the data".
        log = git_log((FOCAL, 'fix!: ops.hookcmds returns all the data (#1)', ''))
        [change] = parse_git_log(log, team=OPERATOR_TEAM)['breaking']
        assert change.description == '`ops.hookcmds` returns all the data'


class TestPublicNames:
    """Backticks round the names a package exports."""

    API = (
        'ops: Handle, JujuVersion, StoredList, main\nops.testing: Context, SQLiteStorage, errors\n'
    )

    def describe(self, summary: str) -> str:
        log = git_log((FOCAL, f'fix: {summary} (#1)', ''))
        categories = parse_git_log(log, team=OPERATOR_TEAM, names=public_names(self.API))
        return categories['fix'][0].description

    def test_the_module_names_are_not_exports(self):
        assert public_names(self.API) == {
            'Handle',
            'JujuVersion',
            'StoredList',
            'main',
            'Context',
            'SQLiteStorage',
            'errors',
        }

    @pytest.mark.parametrize(
        ('summary', 'expected'),
        [
            (
                'compare the whole JujuVersion in feature gates',
                'Compare the whole `JujuVersion` in feature gates',
            ),
            ('JujuVersion compares equal', '`JujuVersion` compares equal'),
            ('unwrap values added to a StoredList', 'Unwrap values added to a `StoredList`'),
            ('close SQLiteStorage.', 'Close `SQLiteStorage`.'),
            ('compare a Handle with other types', 'Compare a `Handle` with other types'),
        ],
    )
    def test_a_name_is_wrapped(self, summary: str, expected: str):
        assert self.describe(summary) == expected

    @pytest.mark.parametrize(
        ('summary', 'expected'),
        [
            # A capitalised first word is more likely to be a verb.
            ('Handle a missing tracing provider', 'Handle a missing tracing provider'),
            ('handle errors in main', 'Handle errors in main'),
            ('rename StoredListing', 'Rename StoredListing'),
            ('keep `a JujuVersion` as it is', 'Keep `a JujuVersion` as it is'),
        ],
    )
    def test_words_are_left_alone(self, summary: str, expected: str):
        assert self.describe(summary) == expected

    def test_no_names_changes_nothing(self):
        log = git_log((FOCAL, 'fix: compare a Handle (#1)', ''))
        assert parse_git_log(log)['fix'][0].description == 'Compare a Handle'

    def test_the_cli_reads_the_names(self, tmp_path):
        path = tmp_path / 'public-api.txt'
        path.write_text(self.API)
        log = git_log((FOCAL, 'fix: compare a Handle (#1)', ''))
        argv = ['changes-entry', '--repo', REPO, '--tag', '1.0.0', '--public-api', str(path)]
        out = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO(log)), contextlib.redirect_stdout(out):
            assert _cli.main(argv) == 0
        assert '* Compare a `Handle` by' in out.getvalue()

    def test_a_missing_file_is_an_error(self, tmp_path):
        argv = ['release-notes', '--public-api', str(tmp_path / 'nope.txt')]
        err = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO('')), contextlib.redirect_stderr(err):
            assert _cli.main(argv) == 2
        assert '--public-api' in err.getvalue()


class TestChangelogNone:
    """A `Changelog: none` line in the body leaves a change out."""

    @pytest.mark.parametrize(
        'body',
        [
            'Groundwork for later.\n\nChangelog: none\n',
            'Groundwork for later.\r\n\r\nChangelog: none\r\n\r\nFixes #2\r\n',
            'changelog: None',
        ],
    )
    def test_the_change_is_left_out(self, body: str):
        log = git_log((FOCAL, 'feat: run events in a worker (#1)', body))
        categories = parse_git_log(log, team=OPERATOR_TEAM)
        assert not any(categories.values())
        # Nobody can use it yet, so it is no reason for a minor release.
        assert infer_bump_size(categories) == 'patch'
        assert unlisted_changes(log) == ['feat: run events in a worker (#1)']

    def test_mentioning_it_in_a_sentence_does_nothing(self):
        body = 'Adds support for a `Changelog: none` line.'
        log = git_log((FOCAL, 'feat: leave changes out (#1)', body))
        assert parse_git_log(log)['feat']
        assert unlisted_changes(log) == []

    def test_a_breaking_change_is_always_listed(self):
        log = git_log((FOCAL, 'feat!: replace it (#1)', 'Changelog: none'))
        assert parse_git_log(log)['breaking']
        assert unlisted_changes(log) == []

    def test_a_revert_still_cancels_with_it(self):
        log = git_log(
            (FOCAL, 'feat: run events in a worker (#1)', 'Changelog: none'),
            (FOCAL, 'revert: "feat: run events in a worker" (#2)', 'Reverts #1'),
        )
        assert not any(parse_git_log(log).values())

    def test_the_cli_says_what_was_left_out(self):
        log = git_log((FOCAL, 'feat: run events in a worker (#1)', 'Changelog: none'))
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch('sys.stdin', io.StringIO(log)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            assert _cli.main(['changes-entry', '--repo', REPO, '--tag', '1.0.0']) == 0
        assert 'worker' not in out.getvalue()
        assert 'feat: run events in a worker (#1)' in err.getvalue()


class TestFeatureSection:
    """A repository's own section for some of its features."""

    LOG = git_log(
        (FOCAL, 'feat: add SECURITY-009 (secret-in-log) (#1)', ''),
        (FOCAL, 'feat: add a github output format (#2)', ''),
        (FOCAL, 'fix: stop SECURITY-001 flagging tests (#3)', ''),
    )
    SECTION = ('--feature-section', 'New rules', r'\b[A-Z]+-\d{3}\b')

    def run_cli(self, *argv: str, log: str = LOG) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch('sys.stdin', io.StringIO(log)),
            mock.patch.object(_cli, 'CHARM_TECH_TEAM', OPERATOR_TEAM),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            returncode = _cli.main(argv)
        return returncode, out.getvalue(), err.getvalue()

    def test_the_matching_features_get_their_own_section(self):
        _, out, _ = self.run_cli('release-notes', *self.SECTION)
        assert (
            '### Features\n* Add a github output format in #2\n\n'
            '### New rules\n* Add SECURITY-009 (secret-in-log) in #1\n\n'
            '### Fixes\n* Stop SECURITY-001 flagging tests in #3\n'
        ) in out

    def test_the_changes_entry_has_it_too(self):
        _, out, _ = self.run_cli('changes-entry', '--repo', 'a/b', '--tag', '1.0.0', *self.SECTION)
        assert out.index('## Features\n') < out.index('## New rules\n') < out.index('## Fixes\n')

    def test_a_section_with_nothing_in_it_has_no_heading(self):
        only_rules = git_log((FOCAL, 'feat: add SECURITY-009 (#1)', ''))
        _, out, _ = self.run_cli('release-notes', *self.SECTION, log=only_rules)
        assert '### New rules' in out
        assert '### Features' not in out
        no_rules = git_log((FOCAL, 'feat: add a format (#1)', ''))
        _, out, _ = self.run_cli('release-notes', *self.SECTION, log=no_rules)
        assert '### New rules' not in out

    def test_a_bad_pattern_is_an_error(self):
        returncode, out, err = self.run_cli('release-notes', '--feature-section', 'Rules', '(')
        assert (returncode, out) == (2, '')
        assert '--feature-section' in err


class TestSpellOut:
    """Abbreviations a title can keep but a changelog line spells out."""

    @pytest.mark.parametrize(
        ('summary', 'expected'),
        [
            ('fix small issues in K8s tutorial', 'fix small issues in Kubernetes tutorial'),
            ('fix the k8s tutorial', 'fix the Kubernetes tutorial'),
            ('update example charm deps', 'update example charm dependencies'),
            ('pin a dep', 'pin a dependency'),
            ('link guides, e.g. the how-to', 'link guides, for example the how-to'),
            ('K8s charms, e.g. the example', 'Kubernetes charms, for example the example'),
        ],
    )
    def test_an_abbreviation_is_spelled_out(self, summary: str, expected: str):
        assert spell_out(summary) == expected

    @pytest.mark.parametrize(
        'summary',
        [
            'tidy `pebble` and `k8s` imports',
            'drop the `deps()` helper',
            'support MicroK8s',
            'add the juju-k8s preset',
            'read deps.txt',
            'link to example.com/k8s',
            'mention k8s/charm',
            'say what that is, i.e. the store',
        ],
    )
    def test_words_are_left_alone(self, summary: str):
        assert spell_out(summary) == summary

    def test_a_changelog_line_spells_out_abbreviations(self):
        log = git_log((FOCAL, 'docs: fix small issues in K8s tutorial (#1)', ''))
        [change] = parse_git_log(log, team=OPERATOR_TEAM)['docs']
        assert change.description == 'Fix small issues in Kubernetes tutorial'

    def test_code_is_not_spelled_out(self):
        log = git_log((FOCAL, 'fix: drop deps() helper (#1)', ''))
        [change] = parse_git_log(log, team=OPERATOR_TEAM)['fix']
        assert change.description == 'Drop `deps()` helper'


class TestAuthorCredit:
    """Who gets named in a bullet, for each shape of address a git log carries."""

    def parse(self, author: tuple[str, str], team=OPERATOR_TEAM) -> list[Change]:
        return parse_git_log(git_log((author, 'fix: polish the runes (#1)', '')), team=team)['fix']

    def test_a_team_member_is_not_credited(self):
        # By email, which is all a git log gives for someone who commits
        # under a real address.
        assert self.parse(FOCAL) == [Change('Polish the runes', 1)]

    def test_an_outside_contributor_is_credited_by_handle(self):
        # `46688206+ducky-debugger@users.noreply.github.com` -> `@ducky-debugger`. This is
        # GitHub's default commit address for an account with a private
        # email, so it is the usual case for a drive-by contributor.
        assert self.parse(DUCKY) == [Change('Polish the runes', 1, '@ducky-debugger')]

    def test_the_older_no_reply_form_works_too(self):
        assert self.parse(('Someone', 'someone@users.noreply.github.com')) == [
            Change('Polish the runes', 1, '@someone')
        ]

    def test_an_outside_contributor_with_no_handle_is_credited_by_name(self):
        # Bundle Ojoy's #2540 is a real documentation fix in 3.8.0, committed from
        # a personal address. There is no handle to be had, and the two
        # alternatives -- dropping them, or rendering an `@` in front of
        # something that is not a handle -- are both worse than the name.
        assert self.parse(BUNDLE) == [Change('Polish the runes', 1, 'Bundle Ojoy')]

    def test_another_canonical_team_is_still_outside_this_one(self):
        # "External to the Charm Tech team" is not "external to Canonical".
        # A contributor from another team has an @canonical.com address, no
        # derivable handle, and every bit as much claim to the credit.
        assert self.parse(('Some One', 'some.one@canonical.com')) == [
            Change('Polish the runes', 1, 'Some One')
        ]

    def test_a_team_member_is_matched_by_handle_as_well_as_by_email(self):
        # Someone on the team who commits from a no-reply address is matched
        # on the handle the email yields, so a team list of handles alone
        # still works.
        assert self.parse(
            ('Focal Fossa', '12345+focal-fossa@users.noreply.github.com'),
            team=('@focal-fossa',),
        ) == [Change('Polish the runes', 1)]

    def test_matching_ignores_case_and_a_leading_at(self):
        for member in ('FOCAL.FOSSA@CANONICAL.COM', 'focal.fossa@canonical.com'):
            assert self.parse(FOCAL, team=(member,)) == [Change('Polish the runes', 1)], member
        no_reply = ('Focal Fossa', '12345+focal-fossa@users.noreply.github.com')
        for member in ('@FOCAL-FOSSA', 'focal-fossa', '@focal-fossa'):
            assert self.parse(no_reply, team=(member,)) == [Change('Polish the runes', 1)], member

    def test_a_handle_in_the_team_does_not_match_an_author_who_has_no_handle(self):
        # Not a bug, and worth pinning: nothing in a git log connects
        # `focal.fossa@canonical.com` to `@focal-fossa`. A team list of
        # handles alone covers only the members who commit from a GitHub
        # no-reply address, which is why `OPERATOR_TEAM` carries both.
        assert self.parse(FOCAL, team=('@focal-fossa',)) == [
            Change('Polish the runes', 1, 'Focal Fossa')
        ]

    def test_an_empty_team_credits_everyone(self):
        # The safe failure. A repository that has not said who maintains it
        # over-credits, which is visible in the draft release and takes one
        # edit; the other way round, a contributor is silently left out.
        assert self.parse(FOCAL, team=()) == [Change('Polish the runes', 1, 'Focal Fossa')]


class TestLoginCredit:
    """A pull request author's login, when the caller looked it up, decides the credit."""

    def parse(self, author: tuple[str, str], logins: dict[int, str]) -> list[Change]:
        log = git_log((author, 'fix: polish the runes (#1)', ''))
        return parse_git_log(log, team=OPERATOR_TEAM, logins=logins)['fix']

    def test_a_contributor_with_a_real_address_is_credited_by_login(self):
        # 3.10.0 credited two contributors by name, because they commit from
        # a real address, and both had to be changed to a handle by hand.
        assert self.parse(BUNDLE, {1: 'bundle-ojoy'}) == [
            Change('Polish the runes', 1, '@bundle-ojoy')
        ]

    def test_the_login_wins_over_the_no_reply_address(self):
        assert self.parse(DUCKY, {1: 'ducky'}) == [Change('Polish the runes', 1, '@ducky')]

    def test_a_team_member_is_matched_by_login(self):
        # Matched case-insensitively, and whatever address the commit has.
        assert self.parse(BUNDLE, {1: 'Focal-Fossa'}) == [Change('Polish the runes', 1)]

    def test_a_change_with_no_login_falls_back_to_the_commit(self):
        assert self.parse(BUNDLE, {2: 'someone-else'}) == [
            Change('Polish the runes', 1, 'Bundle Ojoy')
        ]

    def test_a_cherry_pick_in_a_batch_is_credited_by_login_too(self):
        log = git_log((FOCAL, 'fix: cherry-pick fixes into the 2.23 branch (#10)', ''))
        backports = {
            10: [
                (*BUNDLE, 'fix: mend the runes (#3)'),
                (*BUNDLE, 'fix: polish the runes (#4)'),
            ]
        }
        [batch] = parse_git_log(
            log, team=OPERATOR_TEAM, backports=backports, logins={3: 'bundle-ojoy'}
        )['fix']
        assert [change.credit for change in batch.includes] == ['@bundle-ojoy', 'Bundle Ojoy']

    def test_a_login_does_not_take_a_team_member_off_the_team(self):
        # The commit's address says Focal is on the team, whatever opened the
        # pull request.
        assert self.parse(FOCAL, {1: 'bundle-ojoy'}) == [Change('Polish the runes', 1)]

    @pytest.mark.parametrize(
        ('name', 'email', 'login'),
        [
            ('Dima Tisnek', 'dima.tisnek@canonical.com', 'dimaqq'),
            ('Tiexin Guo', 'tiexin.guo@canonical.com', 'IronCore864'),
            ('Dima Tisnek', 'dimaqq@example.com', 'dimaqq'),
            ('Tiexin Guo', 'tiexin@example.com', 'IronCore864'),
            ('Ben Hoyt', 'ben.hoyt+prints-charming-bot@canonical.com', 'prints-charming-bot'),
        ],
    )
    def test_former_members_and_bots_are_not_credited_by_login(
        self, name: str, email: str, login: str
    ):
        # Uses the real team, because ranges still being released from carry
        # commits from people who have left it.
        assert credit_for(name, email, CHARM_TECH_TEAM, login=login) is None


class TestGitHubLoginsOption:
    LOG = git_log(
        (FOCAL, 'fix: mend the runes (#1)', ''),
        (BUNDLE, 'fix: polish the runes (#2)', ''),
    )

    def run(self, argv: list[str], fetch: mock.Mock, log: str | None = None) -> tuple[int, str]:
        out = io.StringIO()
        with (
            mock.patch('sys.stdin', io.StringIO(self.LOG if log is None else log)),
            mock.patch.object(_cli, '_fetch_logins', fetch),
            contextlib.redirect_stdout(out),
        ):
            code = _cli.main(argv)
        return code, out.getvalue()

    def test_the_logins_are_looked_up_for_every_pull_request(self):
        fetch = mock.Mock(return_value={2: 'bundle-ojoy'})
        code, out = self.run(['release-notes', '--repo', REPO, '--github-logins'], fetch)
        assert code == 0
        fetch.assert_called_once_with(REPO, {1, 2})
        assert '* Polish the runes by @bundle-ojoy in #2\n' in out

    def test_the_logins_are_looked_up_for_the_pull_requests_in_a_batch(self, tmp_path):
        path = tmp_path / 'backports.json'
        name, email = BUNDLE
        subjects = ['fix: mend the runes (#3)', 'fix: polish the runes (#4)']
        path.write_text(
            json.dumps({
                '10': [{'name': name, 'email': email, 'subject': subject} for subject in subjects]
            })
        )
        log = git_log((FOCAL, 'fix: cherry-pick fixes into the 2.23 branch (#10)', ''))
        fetch = mock.Mock(return_value={3: 'bundle-ojoy'})
        argv = [
            'changes-entry',
            '--repo',
            REPO,
            '--tag',
            '2.23.6',
            '--backports',
            str(path),
            '--github-logins',
        ]
        code, out = self.run(argv, fetch, log=log)
        assert code == 0
        fetch.assert_called_once_with(REPO, {3, 4, 10})
        assert (
            f'* Mend the runes by @bundle-ojoy ([#3](https://github.com/{REPO}/pull/3))\n' in out
        )
        assert (
            f'* Polish the runes by Bundle Ojoy ([#4](https://github.com/{REPO}/pull/4))\n' in out
        )

    def test_without_the_option_nothing_is_looked_up(self):
        fetch = mock.Mock()
        code, out = self.run(['release-notes', '--repo', REPO], fetch)
        assert code == 0
        fetch.assert_not_called()
        assert '* Polish the runes by Bundle Ojoy in #2\n' in out

    def test_the_option_needs_a_repository(self):
        fetch = mock.Mock()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = self.run(['release-notes', '--github-logins'], fetch)
        assert code == 2
        assert '--github-logins needs --repo' in err.getvalue()
        fetch.assert_not_called()


class TestFetchLogins:
    def response(self, body: bytes) -> mock.MagicMock:
        response = mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(body)
        return response

    def test_each_author_is_read_from_the_pull_request(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv('GH_TOKEN', 'sekrit')
        urlopen = mock.Mock(
            side_effect=[
                self.response(b'{"user": {"login": "ducky"}}'),
                self.response(b'{"user": {"login": "bundle-ojoy"}}'),
            ]
        )
        with mock.patch('urllib.request.urlopen', urlopen):
            assert _cli._fetch_logins(REPO, [7, 3]) == {3: 'ducky', 7: 'bundle-ojoy'}
        request = urlopen.call_args_list[0].args[0]
        assert request.full_url == f'https://api.github.com/repos/{REPO}/pulls/3'
        assert request.get_header('Authorization') == 'Bearer sekrit'

    def test_a_failed_lookup_is_reported_and_skipped(self):
        urlopen = mock.Mock(
            side_effect=[OSError('rate limited'), self.response(b'{"user": {"login": "ducky"}}')]
        )
        err = io.StringIO()
        with mock.patch('urllib.request.urlopen', urlopen), contextlib.redirect_stderr(err):
            assert _cli._fetch_logins(REPO, [1, 2]) == {2: 'ducky'}
        assert "couldn't look up the author of #1" in err.getvalue()

    @pytest.mark.parametrize(
        ('code', 'headers', 'reason'),
        [
            (403, {'X-RateLimit-Remaining': '0'}, 'rate limited'),
            (429, {}, 'rate limited'),
            (401, {}, 'the token was rejected'),
        ],
    )
    def test_a_failure_every_lookup_would_repeat_stops_the_lookups(
        self, code: int, headers: dict[str, str], reason: str
    ):
        error = urllib.error.HTTPError(
            f'https://api.github.com/repos/{REPO}/pulls/2',
            code,
            'nope',
            email.message.Message(),
            None,
        )
        for name, value in headers.items():
            error.headers[name] = value
        urlopen = mock.Mock(side_effect=[self.response(b'{"user": {"login": "ducky"}}'), error])
        err = io.StringIO()
        with mock.patch('urllib.request.urlopen', urlopen), contextlib.redirect_stderr(err):
            assert _cli._fetch_logins(REPO, [1, 2, 3, 4]) == {1: 'ducky'}
        assert urlopen.call_count == 2
        assert err.getvalue().count('\n') == 1
        assert f'at #2 ({reason}), so the remaining 3 are credited' in err.getvalue()

    def test_a_forbidden_lookup_with_requests_left_is_skipped(self):
        error = urllib.error.HTTPError(
            f'https://api.github.com/repos/{REPO}/pulls/1',
            403,
            'nope',
            email.message.Message(),
            None,
        )
        urlopen = mock.Mock(side_effect=[error, self.response(b'{"user": {"login": "ducky"}}')])
        err = io.StringIO()
        with mock.patch('urllib.request.urlopen', urlopen), contextlib.redirect_stderr(err):
            assert _cli._fetch_logins(REPO, [1, 2]) == {2: 'ducky'}
        assert "couldn't look up the author of #1" in err.getvalue()


class TestRevert:
    """Reverts.

    Working out whether a revert cancels something needs the revert commit's
    *body*, which is why the parser reads whole log records rather than
    subjects alone.

    The first case follows a range operator really has released: one revert
    of a `chore`, which the changelog drops anyway, so the cancelling happens
    but is not what makes the pair invisible. The rest go further than
    operator's history has: there is no instance in it of a revert of
    something the changelog renders, and none at all of a revert of a
    released feature, so those cases are built here rather than borrowed.
    """

    def parse(self, *commits: tuple[tuple[str, str], str, str]) -> dict[str, list[Change]]:
        return parse_git_log(git_log(*commits), team=OPERATOR_TEAM, repo=REPO)

    def test_a_whole_revert_range(self):
        # Six commits from 3.7.1..3.8.0. #2538 and #2568 cancel,
        # and neither is in the output -- though both are `chore`, so both
        # would have been dropped regardless.
        categories = self.parse(*OPERATOR_REVERT_RANGE_COMMITS)
        assert categories['revert'] == []
        assert categories['fix'] == [
            Change('Treat remote unit zero as a real unit', 2454, '@sidecar-sid')
        ]
        assert categories['docs'] == [
            Change('Tidy the small snags in the Kubernetes tutorial', 2540, 'Bundle Ojoy'),
            Change('Link to the Ubuntu Code of Conduct instead of copying it', 2564),
            Change('Say what to call a charm with no workload', 2496, 'Hook Hooligan'),
        ]

    def test_a_revert_within_the_range_cancels_both_halves(self):
        # Constructed: a revert of a `fix` in the same range, which has no
        # instance in operator's recent history. A change that landed and was
        # taken out again before anything shipped did not happen as far as a
        # reader is concerned, so listing either half would be describing
        # something that never reached anyone.
        categories = self.parse(
            (FOCAL, 'fix: polish the runes (#100)', ''),
            (FOCAL, 'fix: polish the other runes (#101)', ''),
            (FOCAL, 'revert: "fix: polish the runes" (#102)', 'Reverts canonical/operator#100\n'),
        )
        assert categories['fix'] == [Change('Polish the other runes', 101)]
        assert categories['revert'] == []
        assert categories['breaking'] == []

    def test_a_revert_of_something_released_is_called_out(self):
        # Constructed. #99 is not in this range, so it shipped: the reader
        # needs to be told it has been taken back out. It keeps its own
        # `Reverted` heading rather than being filed under the `fix` it
        # undoes, which would read as a new fix rather than as a removal.
        categories = self.parse(
            (FOCAL, 'revert: "fix: polish the runes" (#102)', 'Reverts canonical/operator#99\n'),
        )
        assert categories['revert'] == [Change('"fix: polish the runes"', 102)]
        assert categories['fix'] == []

    def test_a_revert_of_something_released_is_at_least_a_patch(self):
        categories = self.parse(
            (FOCAL, 'revert: "fix: polish the runes" (#102)', 'Reverts canonical/operator#99\n'),
        )
        assert infer_bump_size(categories) == PATCH

    def test_a_revert_of_a_released_feature_is_breaking(self):
        # Constructed, and the decision worth arguing with: taking away a
        # feature people may already be building on is a removal of
        # behaviour, whatever the commit type on the revert says. So it goes
        # to `breaking`, which is both the loudest heading and -- via
        # `MINOR_BUMP_CATEGORIES` -- a minor bump rather than a patch.
        categories = self.parse(
            (
                FOCAL,
                'revert: "feat: add a second kettle" (#102)',
                'Reverts canonical/operator#99\n',
            ),
        )
        assert categories['breaking'] == [Change('Revert: "feat: add a second kettle"', 102)]
        assert categories['revert'] == []
        assert infer_bump_size(categories) == MINOR

    def test_a_revert_of_a_released_breaking_change_is_breaking(self):
        categories = self.parse(
            (FOCAL, 'revert: "refactor!: move it" (#102)', 'Reverts canonical/operator#99\n'),
        )
        assert categories['breaking'] == [Change('Revert: "refactor!: move it"', 102)]

    def test_a_revert_of_a_released_feature_in_range_still_cancels(self):
        # The cancelling comes first: a feature that never shipped cannot be
        # a breaking removal of anything.
        categories = self.parse(
            (FOCAL, 'feat: add a second kettle (#99)', ''),
            (
                FOCAL,
                'revert: "feat: add a second kettle" (#102)',
                'Reverts canonical/operator#99\n',
            ),
        )
        assert categories['breaking'] == []
        assert categories['feat'] == []
        assert infer_bump_size(categories) == PATCH

    def test_an_unquoted_reverts_line_is_read(self):
        # GitHub's Revert button writes `Reverts owner/repo#N`, but a
        # hand-written revert often leaves the owner/repo off.
        categories = self.parse(
            (FOCAL, 'fix: polish the runes (#100)', ''),
            (FOCAL, 'revert: "fix: polish the runes" (#102)', 'Reverts #100\n'),
        )
        assert categories['fix'] == []
        assert categories['revert'] == []

    def test_a_reverts_line_naming_another_repository_is_ignored(self):
        # Otherwise `Reverts some/other#100` would cancel this repository's
        # #100, which has nothing to do with it.
        categories = self.parse(
            (FOCAL, 'fix: polish the runes (#100)', ''),
            (FOCAL, 'revert: "fix: something else" (#102)', 'Reverts some/other#100\n'),
        )
        assert categories['fix'] == [Change('Polish the runes', 100)]
        assert categories['revert'] == [Change('"fix: something else"', 102)]

    def test_a_revert_with_no_reverts_line_is_called_out(self):
        # Nothing says what it undoes, so there is nothing to cancel it
        # against. Showing it is the safe answer: the alternative is hiding a
        # change that shipped.
        categories = self.parse((FOCAL, 'revert: "fix: polish the runes" (#102)', 'No idea.\n'))
        assert categories['revert'] == [Change('"fix: polish the runes"', 102)]

    def test_a_revert_of_a_chore_is_still_dropped_when_called_out(self):
        # `revert` is a category and `chore` is not, so a revert of a chore
        # that is *not* cancelled still appears. That is the right way round:
        # the type of the thing reverted does not decide whether a revert is
        # worth reporting, because the reader is being told about the removal
        # rather than about the original.
        categories = self.parse(
            (FOCAL, 'revert: "chore: bump it" (#102)', 'Reverts canonical/operator#99\n'),
        )
        assert categories['revert'] == [Change('"chore: bump it"', 102)]


class TestConsoleScript:
    """The `changelog` console script: a range on stdin, one answer on stdout."""

    @pytest.fixture(autouse=True)
    def fixture_team(self):
        # The fixtures' invented maintainers stand in for the built-in team,
        # so that the expected output can come from the library with the
        # same team; `TestCharmTechTeam` checks the real one.
        with mock.patch.object(_cli, 'CHARM_TECH_TEAM', OPERATOR_TEAM):
            yield

    def run_cli(self, *argv: str, stdin: str = OPERATOR_3_8_2_LOG) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch('sys.stdin', io.StringIO(stdin)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            returncode = _cli.main(argv)
        return returncode, out.getvalue(), err.getvalue()

    def test_bump_size_prints_one_bare_word(self):
        # `SIZE=$(changelog bump-size < log.txt)` is the whole of the
        # plumbing, so anything else on stdout -- a label, a prefix, JSON --
        # would have to be stripped back off in the workflow.
        assert self.run_cli('bump-size') == (0, 'patch\n', '')
        assert self.run_cli('bump-size', stdin=OPERATOR_BREAKING_LOG) == (0, 'minor\n', '')

    def test_next_version_prints_the_version_and_the_size(self):
        # `key=value` lines, the same as `detect-release` and `post-release`,
        # so the step appends them to `$GITHUB_OUTPUT` as they stand and a
        # maintenance-branch check reads the size from the same call.
        patch = self.run_cli('next-version', '--previous', '3.8.1')
        assert patch == (0, 'version=3.8.2\nsize=patch\n', '')
        minor = self.run_cli('next-version', '--previous', '3.7.1', stdin=OPERATOR_BREAKING_LOG)
        assert minor == (0, 'version=3.8.0\nsize=minor\n', '')

    def test_next_version_fails_rather_than_guessing(self):
        returncode, out, err = self.run_cli('next-version', '--previous', '3.9.0.dev0')
        assert returncode == 2
        # Nothing on stdout: a workflow capturing this into a variable gets
        # an empty one and a non-zero step, not a plausible wrong version.
        assert out == ''
        assert '3.9.0.dev0' in err

    def test_release_notes_is_the_library_output(self):
        categories = parse_git_log(OPERATOR_3_8_2_LOG, team=OPERATOR_TEAM, repo=REPO)
        _, out, _ = self.run_cli('release-notes', '--repo', REPO)
        # No newline is added here, because the library's last line is the
        # blank one after the final category. With a compare link at the end
        # there is no trailing blank line, and `_emit` adds one; the
        # release-notes-input case below is that one.
        assert out == format_release_notes(categories, None)
        assert out.endswith('in #2699\n')

    def test_release_notes_needs_no_repo(self):
        # The bullets end in `#N`, which GitHub links for itself, so unlike
        # `changes-entry` there is nothing here to build out of a repository
        # name.
        returncode, out, _ = self.run_cli('release-notes')
        assert returncode == 0
        assert 'in #2684' in out

    def test_release_notes_takes_a_compare_link_it_cannot_work_out(self):
        # A git log has no equivalent of the line GitHub's generated notes
        # end with, and the tags at either end of the range are the caller's
        # to know, so this is how a workflow keeps the link.
        url = 'https://github.com/canonical/operator/compare/3.8.1...3.8.2'
        _, out, _ = self.run_cli('release-notes', '--repo', REPO, '--compare-url', url)
        assert out.endswith(f'**Full Changelog**: {url}\n')

    def test_release_notes_has_no_compare_link_by_default(self):
        _, out, _ = self.run_cli('release-notes', '--repo', REPO)
        assert 'Full Changelog' not in out

    def test_changes_entry_is_the_library_output_byte_for_byte(self):
        categories = parse_git_log(OPERATOR_3_8_2_LOG, team=OPERATOR_TEAM)
        _, out, _ = self.run_cli(
            'changes-entry',
            '--repo',
            REPO,
            '--tag',
            '3.8.2',
            '--date',
            '2026-08-31',
        )
        # Including the blank line it ends with: this text is prepended to
        # CHANGES.md verbatim, so the trailing layout is part of the answer.
        assert out == format_changes(categories, '3.8.2', datetime.date(2026, 8, 31), repo=REPO)
        assert out.endswith('([#2699](https://github.com/canonical/operator/pull/2699))\n\n')

    def test_changes_entry_needs_a_repo_to_build_links_from(self):
        # A change carries a number, not a URL, so there is nothing to render
        # a link out of without this. Failing is better than printing an
        # entry whose every bullet has quietly lost its link.
        with pytest.raises(SystemExit):
            self.run_cli('changes-entry', '--tag', '3.8.2')

    @pytest.mark.parametrize(
        'command',
        [
            ['bump-size'],
            ['next-version', '--previous', '3.8.1'],
            ['release-notes'],
            ['changes-entry', '--repo', REPO, '--tag', '3.8.2'],
        ],
    )
    def test_there_is_no_team_to_pass(self, command: list[str]):
        # The team is built in, so a `--team` would be a second list to keep
        # in step with it. Refusing one says so, rather than ignoring it.
        with pytest.raises(SystemExit) as exc_info, contextlib.redirect_stderr(io.StringIO()):
            self.run_cli(*command, '--team', '@ducky-debugger')
        assert exc_info.value.code == 2

    def test_changes_entry_defaults_to_today(self):
        with mock.patch.object(_cli, '_today', return_value=datetime.date(2026, 9, 11)):
            _, out, _ = self.run_cli('changes-entry', '--repo', REPO, '--tag', '3.8.2')
        assert out.startswith('# 3.8.2 - 11 September 2026\n')

    def test_git_log_format_prints_the_format_and_reads_nothing(self):
        # The one subcommand that does not touch stdin. It exists so that the
        # separators live in one place: a workflow that retypes them and drops
        # one gets an empty changelog rather than an error.
        assert self.run_cli('git-log-format', stdin='') == (0, GIT_LOG_FORMAT + '\n', '')

    def test_the_clock_is_read_here_and_only_here(self):
        # The `no_clock` fixture is active for this test, as it is for every
        # other, and `_cli` is deliberately outside it. If this starts
        # failing, the boundary has moved: something in the library is
        # reading the clock, or `_today` has been moved in with it.
        assert isinstance(_cli._today(), datetime.date)

    def test_an_unparseable_date_is_rejected(self):
        with pytest.raises(SystemExit):
            self.run_cli('changes-entry', '--repo', REPO, '--tag', '3.8.2', '--date', 'yesterday')

    def test_a_subcommand_is_required(self):
        with pytest.raises(SystemExit):
            self.run_cli()

    def test_the_entry_point_names_something_that_exists(self):
        # A renamed `main` breaks the console script without breaking a
        # single test that calls `_cli.main` directly, so pin the string in
        # pyproject.toml against the module.
        pyproject = (pathlib.Path(__file__).parent.parent / 'pyproject.toml').read_text()
        assert 'changelog = "charm_tech_code.changelog._cli:main"' in pyproject
        assert callable(_cli.main)


class TestCharmTechTeam:
    """The console script with the real, built-in team rather than the fixtures'."""

    def test_a_maintainer_is_not_credited_and_a_contributor_is(self):
        log = git_log(
            (('Tony Meyer', 'tony.meyer@canonical.com'), 'fix: mend the runes (#1)', ''),
            (DUCKY, 'fix: polish the runes (#2)', ''),
        )
        out = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO(log)), contextlib.redirect_stdout(out):
            assert _cli.main(['release-notes']) == 0
        assert '* Mend the runes in #1\n' in out.getvalue()
        assert '* Polish the runes by @ducky-debugger in #2\n' in out.getvalue()


# The 2.23.6 range: one squash-merged batch of cherry-picks, and one backport
# of a single change. The batch's own commits are what the GitHub API lists
# for its pull request, including the commit that adjusted it.
OPERATOR_2_23_6_LOG = git_log(
    (FOCAL, 'refactor: move the otlp-json package to a module (2.23) (#2788)', ''),
    (FOCAL, 'fix: cherry-pick recent fixes from main into the 2.23 branch (#2789)', ''),
)
OPERATOR_2_23_6_BACKPORTS = {
    2788: [(*FOCAL, 'refactor!: move the otlp-json package to a module')],
    2789: [
        (*FOCAL, 'fix: only decode fields used by the data class in Relation.load() (#2636)'),
        (*FOCAL, 'fix: detect pydantic dataclasses from before 2.11 (#2768)'),
        (*DUCKY, 'fix: say which tracing destination rejected the data (#2714)'),
        (*FOCAL, 'fix: import warnings in scenario state for the unknown status backport'),
        (*FOCAL, 'chore: bump the pin the fixes need (#2700)'),
    ],
}


class TestBackports:
    def categories(self, backports=OPERATOR_2_23_6_BACKPORTS):
        return parse_git_log(
            OPERATOR_2_23_6_LOG, team=OPERATOR_TEAM, repo=REPO, backports=backports
        )

    def test_a_batch_lists_the_changes_it_brought_in(self):
        (batch,) = self.categories()['fix']
        assert batch.description == 'Cherry-picked recent fixes from main into the 2.23 branch'
        assert batch.pr_number == 2789
        assert batch.includes == (
            Change('Only decode fields used by the data class in `Relation.load()`', 2636),
            Change('Detect pydantic dataclasses from before 2.11', 2768),
            Change('Say which tracing destination rejected the data', 2714, '@ducky-debugger'),
        )

    def test_a_single_backport_is_listed_as_it_stands(self):
        # #2788's one commit has no `(#N)`, and one would not be enough anyway.
        (refactor,) = self.categories()['refactor']
        assert refactor == Change('Move the otlp-json package to a module (2.23)', 2788)

    def test_without_the_commits_a_batch_is_one_line(self):
        (batch,) = self.categories(backports={})['fix']
        assert batch.includes == ()
        assert batch.description.startswith('Cherry-pick recent')

    def test_the_changes_entry(self):
        entry = format_changes(self.categories(), '2.23.6', datetime.date(2026, 10, 8), repo=REPO)
        url = 'https://github.com/canonical/operator/pull'
        assert entry.startswith(
            '# 2.23.6 - 08 October 2026\n\n'
            '## Fixes\n\n'
            'Cherry-picked recent fixes from main into the 2.23 branch'
            f' ([#2789]({url}/2789)), including:\n\n'
            '* Only decode fields used by the data class in `Relation.load()`'
            f' ([#2636]({url}/2636))\n'
            f'* Detect pydantic dataclasses from before 2.11 ([#2768]({url}/2768))\n'
            '* Say which tracing destination rejected the data by @ducky-debugger'
            f' ([#2714]({url}/2714))\n'
            '\n## Refactoring\n'
        )

    def test_a_batch_goes_after_the_ordinary_bullets(self):
        categories = self.categories()
        categories['fix'].append(Change('An ordinary fix', 2800))
        notes = format_release_notes(categories, None)
        assert '### Fixes\n* An ordinary fix in #2800\n\nCherry-picked recent' in notes
        assert 'branch in #2789, including:\n\n* Only decode' in notes

    def test_the_cli_reads_the_backports_file(self, tmp_path):
        path = tmp_path / 'backports.json'
        path.write_text(
            json.dumps({
                str(number): [
                    {'name': name, 'email': email, 'subject': subject}
                    for name, email, subject in commits
                ]
                for number, commits in OPERATOR_2_23_6_BACKPORTS.items()
            })
        )
        out = io.StringIO()
        with (
            mock.patch('sys.stdin', io.StringIO(OPERATOR_2_23_6_LOG)),
            contextlib.redirect_stdout(out),
        ):
            argv = ['changes-entry', '--repo', REPO, '--tag', '2.23.6', '--backports', str(path)]
            assert _cli.main(argv) == 0
        assert '), including:\n\n* Only decode' in out.getvalue()

    def test_a_malformed_backports_file_is_an_error(self, tmp_path):
        path = tmp_path / 'backports.json'
        path.write_text('{"2789": [{"subject": "no author"}]}')
        err = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO('')), contextlib.redirect_stderr(err):
            argv = ['changes-entry', '--repo', REPO, '--tag', '2.23.6', '--backports', str(path)]
            assert _cli.main(argv) == 2
        assert '--backports' in err.getvalue()
