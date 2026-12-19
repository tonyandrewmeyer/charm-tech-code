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


"""The changelog format, as constants.

None of this is injectable, and that is the point. The format is the same
across the Charm Tech repositories, and the set of conventional-commit types
is enforced by a shared CI check, so there is no second format for an
adopting repository to supply. The one thing a repository can add is a
section of its own for some of its features (`--feature-section`).
"""

from __future__ import annotations

import re

# How a pull-request link is rebuilt from a number. A change carries its
# *number*, because that is all the git log carries and all a ``CHANGES.md``
# entry renders, so the URL a release body wants is built back up from the
# number and the repository the caller names. That is a string operation,
# which is what keeps the package free of I/O.
PULL_REQUEST_URL_TEMPLATE = 'https://github.com/{repo}/pull/{number}'

# The prefix of the compare line a release body ends with. The link itself
# is the caller's (`--compare-url`); this is the shape GitHub uses, so that
# notes rendered here read the same as notes rendered there.
FULL_CHANGELOG_PREFIX = '**Full Changelog**'

# The prefix of the compare line a release *body* ends with, which is not
# GitHub's. The body already has a `## Changelog` heading, and a "Full
# Changelog" under it reads as a second, longer version of the same list,
# when the link is to the commits.
ALL_COMMITS_PREFIX = '**All commits**'

# The ``git log --format=`` string `parse_git_log` expects, and the two
# control characters it is built out of.
#
# The fields are the *author* name and email, the subject, and the body.
# Author rather than committer: a squash merge records the contributor as
# the author and GitHub itself as the committer, so the committer is never
# the person to credit. There is no SHA, deliberately -- a squashed commit's
# SHA on the default branch has no relation to anything a contributor would
# cite, and the pull-request number in the subject is the key that does.
#
# The separators are ASCII 0x1e (record) and 0x1f (unit), which is what they
# are for. A commit message may contain anything else, newlines and blank
# lines very much included, so a line-oriented or blank-line-delimited format
# would be guessing at where one commit stops and the next starts::
#
#     git log --reverse --no-merges --format="$FORMAT" 3.8.1..3.8.2
#
# ``--reverse`` because a changelog reads oldest first, which is also the
# order GitHub's generated notes come in. ``--no-merges`` because a merge
# commit's subject is not a conventional-commit one; such a subject is
# dropped anyway, so this is tidiness rather than correctness.
GIT_LOG_RECORD_SEPARATOR = '\x1e'
GIT_LOG_FIELD_SEPARATOR = '\x1f'
GIT_LOG_FORMAT = '%x1e%an%x1f%ae%x1f%s%x1f%b'

# A conventional-commit subject, as the shared `check-conventional-pr-title`
# script defines it: a type, an optional scope, an optional ``!``, then the
# summary.
#
# The scope is captured and dropped. `canonical/pebble` uses scopes heavily
# -- 60 of its last 298 conventional subjects carry one, from
# ``chore(deps)`` to ``fix(cmdstate,wsutil)`` -- so this is a choice about
# what a changelog entry should read like, not an observation that nothing
# uses them. A reader of a release's notes wants what changed; which package
# it changed in is in the diff, and prefixing every bullet with it would
# mean a `chore(deps)`-heavy range rendering sixty near-identical prefixes.
# If a repository ever wants them rendered, `Change` is where the scope
# would have to be carried, and this is the only place it is currently
# thrown away.
COMMIT_SUBJECT_REGEX = re.compile(
    r'^(?P<category>[A-Za-z]+)'
    r'(?:\((?P<scope>[^()]+)\))?'
    r'(?P<breaking>!?)'
    r': (?P<summary>.+)$'
)

# The ``(#123)`` that a squash merge appends to the subject, and the only
# place the pull-request number comes from on the git-log path. Over
# `canonical/operator`'s last 300 commits every subject carries one; the
# commits that do not are older, from before the squash-merge policy, and a
# commit pushed straight to the default branch would not have one either.
# Such a change is real and belongs in the changelog, so it is carried with
# no number rather than with a placeholder that hides it.
PR_SUFFIX_REGEX = re.compile(r'\s*\(#(\d+)\)$')

# How many cherry-picked commits make a pull request a batch of backports.
#
# A maintenance branch usually takes its fixes from `main` as one pull
# request: a branch of cherry-picks, conflicts fixed, squash-merged back. The
# squash leaves one subject on the branch ("fix: cherry-pick recent fixes
# from main into the 2.23-maintenance branch (#2789)"), but somebody stuck on
# that series wants to see the fixes themselves, so the pull request's own
# commits are read and listed under it. A cherry-pick keeps its original
# subject, `(#N)` and all, and that suffix is how one is told apart from the
# commits that adjust the batch. One cherry-pick on its own is a backport of
# a single change, which its own subject already describes.
BACKPORT_MINIMUM = 2

# The verbs a batch's subject starts with, and what they become in front of
# its list: the entry is a sentence introducing the changes, so it says what
# was done rather than what to do.
BACKPORT_VERBS_REGEX = re.compile(r'^(Cherry-pick|Backport)(?= )')

# The subject GitHub gives the commit that merges a security advisory's
# temporary private fork. It is not conventional, so it would land under
# `UNKNOWN`, credited to whoever merged it. It is left out instead: an
# advisory's fix goes out in a security release of its own, with an entry
# written by hand (3.8.3, from a branch, then this commit on `main` and in
# 3.9.0's range), so by the time it is in a range here it has been released.
ADVISORY_MERGE_SUBJECT = 'Merge commit from fork'

# Words in a commit summary that are code, and so belong in backticks. PR
# titles often leave them out, and a bare `__init__` or `_a_b` is Markdown
# emphasis rather than a name. Only shapes
# that are not English are matched, so that this never wraps a word that was
# meant as a word:
# * A name with a leading underscore, dotted or not, such as `_CharmSpec`,
#   `__init__` or `ops._private.yaml`.
# * A PascalCase exception or warning name, such as `RelationNotFoundError`.
# * Anything immediately followed by a call's parentheses: `load_config()`,
#   `_Abort(0)`. The parentheses are part of the match, with one call inside
#   them if there is one, as in `SQLiteStorage(Path(':memory:'))`.
# * A dotted name, such as `ops.hookcmds`, `CheckLevel.UNSET`, `uv.lock`,
#   `test_charm.py` or `pre-commit.yaml`. The first part can contain
#   hyphens, so that a hyphenated file name is wrapped whole rather than
#   from its last hyphen.
#   English puts a space after a full stop, so a dot with a letter straight
#   after it is a name. The first part has to be at least two characters,
#   which leaves "e.g" alone, and anything inside a URL (preceded by a
#   slash, a colon or an `@`, or followed by a path) is left alone too. A
#   bare domain such as "juju.is" is still matched, which is rare in a
#   summary and reads fine as code.
# * A CONSTANT_CASE name with at least one underscore, such as
#   `JUJU_VERSION`. An acronym such as OTLP has none, and stays as it is.
# * A path with a slash and a file extension, such as
#   `ops/_private/pebble_layers.py`. It is matched before the shapes above,
#   so it is wrapped whole rather than from its last slash. "and/or" and
#   OTLP/JSON have no extension, and a URL is left alone as before. Its
#   first part has no dot in it, other than a leading one as in `.github`,
#   so that a domain with a path after it, such as canonical.com/juju/x.html,
#   is not taken for one.
# * A snake_case name, such as `parse_rfc3339` or `push_path`. English never
#   joins words with an underscore. It is matched after the shapes above, so
#   that `test_charm.py` and `load_config()` are wrapped whole.
# * A Juju hook tool, such as `network-get` or `relation-set`, from
#   `HOOK_TOOLS`. A hyphenated word can't be told from English by its shape,
#   so only these are wrapped.
# In 3.10.1's review, the last three were wrapped by hand; across operator's
# whole CHANGES.md they match nothing that isn't code.
# Text already in backticks is never looked at; see `_parse.code_spans`.
# Wrapping a name that starts a summary also keeps `_parse._capitalise`
# from turning `ops.hookcmds` into "Ops.hookcmds".
# The commands a charm runs to talk to Juju, which `ops.hookcmds` wraps.
HOOK_TOOLS = (
    'action-fail',
    'action-get',
    'action-log',
    'action-set',
    'application-version-set',
    'close-port',
    'config-get',
    'credential-get',
    'goal-state',
    'is-leader',
    'juju-log',
    'juju-reboot',
    'leader-get',
    'leader-set',
    'network-get',
    'open-port',
    'opened-ports',
    'relation-get',
    'relation-ids',
    'relation-list',
    'relation-model-get',
    'relation-set',
    'resource-get',
    'secret-add',
    'secret-get',
    'secret-grant',
    'secret-ids',
    'secret-info-get',
    'secret-remove',
    'secret-revoke',
    'secret-set',
    'state-delete',
    'state-get',
    'state-set',
    'status-get',
    'status-set',
    'storage-add',
    'storage-get',
    'storage-list',
    'unit-get',
)

CODE_WORD_REGEX = re.compile(
    r'(?<![\w`./@:-])(?:'
    r'\.?[\w-]+(?:/[\w.-]+)*/[\w-]+\.[A-Za-z]\w*\b(?![\w.]*/)'
    r'|(?:[A-Za-z]\w*\.)*_\w+(?:\.\w+)*(?:\([^()\s]*\))?'
    r'|(?:[A-Za-z]\w*\.)*[A-Z][a-z\d]+(?:[A-Z][a-z\d]*)*(?:Error|Exception|Warning)\b'
    r'(?:\([^()\s]*\))?'
    r'|(?:[A-Za-z]\w*\.)*[A-Za-z]\w*\((?:[^()\s]|\([^()\s]*\))*\)'
    r'|[A-Za-z][\w-]*\w(?:\.[A-Za-z_]\w*)+\b(?![\w.]*/)'
    r'|[A-Z][A-Z\d]*(?:_[A-Z\d]+)+\b'
    r'|[a-z][a-z\d]*(?:_[a-z\d]+)+\b'
    r'|(?:' + '|'.join(HOOK_TOOLS) + r')(?![\w-])'
    r')'
)

# A span already in backticks, which `code_spans` steps over.
CODE_SPAN_REGEX = re.compile(r'`[^`]*`')

# Abbreviations that a changelog line spells out, and what it spells them out
# as. A pull request title is short on room and a changelog line isn't, so the
# title can keep the short form. Each is matched as a whole word, outside
# backticks, so `k8s` in a package name in backticks is left alone; see
# `_parse.spell_out`. "i.e." isn't here because "that is" usually needs a
# comma after it, so it can't simply be swapped in.
SPELLED_OUT: dict[str, str] = {
    'K8s': 'Kubernetes',
    'k8s': 'Kubernetes',
    'deps': 'dependencies',
    'dep': 'dependency',
    'e.g.': 'for example',
}

# What GitHub's "Revert" button writes into the body of the revert pull
# request: ``Reverts canonical/operator#2538``. It names the *pull request*
# rather than a commit, which is the robust key under squash merging, since
# the reverted commit's SHA on the default branch is not something anyone
# cites. The owner/repo part is optional because a body written by hand
# often leaves it off.
REVERTS_REGEX = re.compile(
    r'^[ \t]*Reverts[ \t]+(?:(?P<repo>[\w.-]+/[\w.-]+))?#(?P<number>\d+)[ \t]*$',
    flags=re.MULTILINE | re.IGNORECASE,
)

# The line in a pull request's description, and so in the body of its squash
# commit, that leaves the change out of the changelog. It is for a change
# that nobody reading a changelog can use yet, such as the groundwork for a
# feature that isn't public: `feat` is the right type for it, so it can't be a
# `chore`, but listing it tells a reader about something they can't find.
# A carriage return is allowed for because a description edited in a browser
# has them.
CHANGELOG_NONE_REGEX = re.compile(
    r'^[ \t]*Changelog:[ \t]*none[ \t\r]*$', flags=re.MULTILINE | re.IGNORECASE
)

# A GitHub no-reply address, which is the one author email a handle can be
# recovered from: ``46688206+ducky-debugger@users.noreply.github.com`` is
# ``@ducky-debugger``. It is the default for a GitHub account with a private email,
# so it is the common form for exactly the drive-by external contributor
# this is here to credit. The older suffix-free form is accepted too, and so
# is the ``[bot]`` a GitHub App's address carries.
NOREPLY_EMAIL_REGEX = re.compile(
    r'^(?:\d+\+)?(?P<handle>[A-Za-z\d](?:[A-Za-z\d]|-(?=[A-Za-z\d]))*(?:\[bot\])?)'
    r'@users\.noreply\.github\.com$',
    flags=re.IGNORECASE,
)

# The categories a changelog has, in the order they are rendered.
#
# Two of these are meta categories that nothing parses into directly.
#
# `breaking` is filled by a `!` after the real type, which moves the entry
# out of its own category and into this one. It renders first.
#
# `unknown` is filled by anything this package cannot place: a
# conventional-commit type that is neither a category nor one of
# `IGNORED_TYPES`, and a subject that is not conventional at all. It renders
# last, under `UNKNOWN_PREAMBLE`, so that the human reading the draft
# release sees what needs categorising by hand. Silently dropping these is
# what the format used to do, and it makes a typo in a commit type
# indistinguishable from a deliberate omission.
#
# Deliberate omissions are `IGNORED_TYPES`, which is where `chore` lives.
CATEGORIES: tuple[str, ...] = (
    'breaking',
    'feat',
    'fix',
    'docs',
    'test',
    'refactor',
    'perf',
    'ci',
    'revert',
    'unknown',
)

# The meta category breaking changes are collected into.
BREAKING = 'breaking'

# The meta category anything unplaceable is collected into.
UNKNOWN = 'unknown'

# Real conventional-commit types that are deliberately not rendered, as
# distinct from the unrecognised ones that go to `UNKNOWN`.
#
# `chore` is the whole list. It is accepted by the PR-title check, but
# dependency bumps, charm-pin updates and the release's own version-bump
# commit are all `chore`, and none of them is something a reader of a
# changelog is looking for. In a typical operator release that is a third to
# a half of the commits in the range. Dropping them is the intended
# behaviour, not an oversight in the type list, so please do not "fix" it by
# adding a `chore` category.
IGNORED_TYPES: tuple[str, ...] = ('chore',)

# The one real conventional-commit type the bump-size rule cares about.
FEATURE = 'feat'

# The type of a commit that undoes another one.
REVERT = 'revert'

# Reverting one of these is a removal of behaviour people may already be
# relying on, so the revert is routed to `BREAKING` rather than left under
# `REVERT`. Only a revert of something *already released* gets this far: a
# revert of a change in the same range cancels with it and neither appears.
#
# `feat` is the case that matters, and it is the reason this exists at all:
# a released feature that is taken away again is a breaking change by any
# reading, and filing it under `Reverted` would put it below the fold of a
# changelog that the affected reader needs to see the top of. An inner `!`
# is treated the same way, for the same reason and more obviously.
REVERT_OF_BREAKING_TYPES: tuple[str, ...] = (FEATURE,)

# The categories whose presence in a range makes the release a minor one.
# Everything else -- and an empty range -- is a patch.
#
# `feat` is the rule as it is usually stated. `breaking` is here because a
# `!` moves an entry *out* of its real type and into the meta category, so
# a range whose only feature is a `feat!` has an empty `feat` list, and a
# rule that only looked at `feat` would call that release a patch. It is
# also the right answer in its own right: a `!` does not infer a major bump
# (see `BREAKING_PREAMBLE`), but a breaking change riding in a *patch*
# release is a worse bend of the rules than one riding in a minor, which is
# the bend we have actually decided to allow. operator's own 3.8.0 shipped
# a `refactor!` in a minor release.
#
# A major bump is never inferred, from this or anything else. That is what
# the release workflow's explicit version input is for.
MINOR_BUMP_CATEGORIES: tuple[str, ...] = (BREAKING, FEATURE)

# A plain `X.Y.Z` release version, which is the only shape the bump
# arithmetic will touch. Pre-releases, dev versions and anything else are
# the caller's own policy: see `next_version`.
RELEASE_VERSION_REGEX = re.compile(r'(\d+)\.(\d+)\.(\d+)')

# Every version shape a release pipeline handles, taken apart: `X.Y.Z`,
# optionally with an `aN`, `bN` or `rcN` pre-release, and optionally with a
# `.devN` development suffix. The groups are major, minor, patch, pre-release
# and dev. Anything else -- a `v` prefix, a post-release, a local version --
# is refused by the functions that use this rather than guessed at.
PIPELINE_VERSION_REGEX = re.compile(r'^(\d+)\.(\d+)\.(\d+)((?:a|b|rc)\d+)?(\.dev\d+)?$')

# What makes a branch a maintenance branch, such as `2.23-maintenance`. A
# release from one bumps the patch afterwards rather than the minor.
MAINTENANCE_BRANCH_SUFFIX = '-maintenance'

# The markers a release pull request's description wraps its release notes
# in. Each is on a line of its own and appears once; anything outside them is
# for the reviewers of that pull request and goes no further.
RELEASE_NOTES_START_REGEX = re.compile(
    r'^[ \t]*<!--\s*release-notes:start\s*-->[ \t]*$', re.MULTILINE
)
RELEASE_NOTES_END_REGEX = re.compile(r'^[ \t]*<!--\s*release-notes:end\s*-->[ \t]*$', re.MULTILINE)

# How `draft-release-notes` starts the body it writes when no model drafted
# any notes. Only a message hangs off recognising it, so the two drifting
# apart costs nothing worse than a missing line in a log.
RELEASE_NOTES_PLACEHOLDER_REGEX = re.compile(r'^_No release notes were drafted for \S+:')

# The markers the same description wraps the release title's summary in:
# the part after `X.Y.Z: `, which is added when the title is built so that
# nobody types the version by hand.
RELEASE_TITLE_START_REGEX = re.compile(
    r'^[ \t]*<!--\s*release-title:start\s*-->[ \t]*$', re.MULTILINE
)
RELEASE_TITLE_END_REGEX = re.compile(r'^[ \t]*<!--\s*release-title:end\s*-->[ \t]*$', re.MULTILINE)

# How `draft-release-notes` starts the summary it writes when no model
# suggested one. A summary left like that is no summary, so the release is
# titled with the bare version instead.
RELEASE_TITLE_PLACEHOLDER_REGEX = re.compile(r'^_No title was drafted for \S+:')

# A `CHANGES.md` section heading, as `format_changes` writes it:
# `# 3.8.3 - 22 September 2026`.
CHANGES_SECTION_HEADING_REGEX = re.compile(r'^# (?P<version>\S+) - (?P<date>.*)$')

# A handle credit on a `CHANGES.md` entry, as `format_changes` writes it:
# ` by @handle`, then the pull-request link if there is one. A credit by
# name (` by Name`) is not matched, because nothing tells it apart from a
# summary that ends in "by" something: "Deselect the checks by default"
# would thank "default".
CHANGES_CREDIT_REGEX = re.compile(
    r'^\* .* by (?P<handle>@[A-Za-z\d][A-Za-z\d-]*(?:\[bot\])?)'
    r'(?: \(\[#\d+\]\([^)]*\)\))?[ \t]*$',
    re.MULTILINE,
)

# Commit type to the heading it is rendered under. A type with no entry
# here is capitalised instead, which is what makes an unrecognised type
# degrade to something readable rather than to a KeyError.
CATEGORY_HEADINGS = {
    'feat': 'Features',
    'fix': 'Fixes',
    'docs': 'Documentation',
    'test': 'Tests',
    'ci': 'CI',
    'perf': 'Performance',
    'refactor': 'Refactoring',
    'revert': 'Reverted',
    'breaking': 'Breaking Changes',
    'unknown': 'Uncategorised',
}

# The sentence under the release notes' `### Breaking Changes` heading. A
# `!` deliberately does not infer a major version bump -- a breaking change
# sometimes rides in a minor release -- so this calling-out is what the bent
# rule relies on.
BREAKING_PREAMBLE = 'There are breaking changes in this release. Please review them carefully:'

# The sentence under the `Uncategorised` heading. These entries are the ones
# the package could not place, and the draft release is where a human is
# already reading the notes, so this is the cheapest place to ask them to.
UNKNOWN_PREAMBLE = (
    'These changes have a commit type this changelog does not recognise, or '
    'no conventional-commit type at all, and need categorising by hand:'
)

# The authors the `changelog` console script does not credit: the Charm Tech
# team, as emails and GitHub handles. A contributor from outside it is
# credited; someone on it is not, because a maintainer being thanked for
# maintaining the project is noise. "Outside the team" is not "outside
# Canonical": a Canonical colleague from another team is a contributor.
#
# It lives here rather than in each repository because it is the same for
# every repository the team maintains. The git log carries the address, so
# an address is what usually matches, and a handle catches anyone
# committing from a no-reply address.
#
# Leaving someone off over-credits them, which is visible in the draft
# release and takes one edit to fix. Adding someone who should be credited
# is invisible until they notice. So when in doubt, leave them off.
CHARM_TECH_TEAM: tuple[str, ...] = (
    'ben.hoyt@canonical.com',
    'benhoyt',
    'david.wilding@canonical.com',
    'dwilding',
    'harry.pidcock@canonical.com',
    'hpidcock',
    'james.garner@canonical.com',
    'james-garner-canonical',
    'matt.patchava@canonical.com',
    'MattPatchava',
    'tony.meyer@canonical.com',
    'tonyandrewmeyer',
    'trongnhan.mai@canonical.com',
    'tromai',
    # Previously on the team, and in ranges that are still being released from.
    'dima.tisnek@canonical.com',
    'dimaqq',
    'tiexin.guo@canonical.com',
    'IronCore864',
    # Ours, and not people.
    'ben.hoyt+prints-charming-bot@canonical.com',
    'prints-charming-bot',
    'dependabot[bot]',
    'Copilot',
)
