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

"""The release being made, and how versions and tags are written."""

from __future__ import annotations

import dataclasses
import json
import re

from ._run import ReleaseError, working_directory

_NUMBER = r'(0|[1-9][0-9]*)'
# Leading zeros are refused, since `uv version` would normalise them away and
# the version would no longer match the tag and the changelog.
_VERSION = re.compile(rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}((a|b|rc){_NUMBER})?')
_FINAL_VERSION = re.compile(rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}')
_TAG_PREFIX = re.compile(r'[A-Za-z0-9._/-]*')


@dataclasses.dataclass(frozen=True)
class Release:
    """What `release-prepare` decided, for `release-open` to use."""

    version: str
    """The version to release, without the tag prefix."""

    previous: str
    """The tag of the release before this one on the branch."""

    branch: str
    """The branch being released."""

    tag_prefix: str
    """What comes before the version in a tag, such as `v`, or nothing."""

    newest: str
    """The highest final version released from any branch, or nothing."""

    size: str
    """`minor` or `patch`, or nothing if the version was given rather than worked out."""

    dry_run: bool
    """Whether to stop short of pushing anything."""

    public_api: str
    """The path of a file that lists what the package exports, or nothing."""

    @property
    def tag(self) -> str:
        """The tag that publishing the release will create."""
        return self.tag_prefix + self.version

    @property
    def head_branch(self) -> str:
        """The branch that the release pull request is opened from."""
        return f'release-prep-{self.version}'

    def save(self) -> None:
        """Leave the release where the later steps of the same job can load it."""
        path = working_directory() / 'release.json'
        path.write_text(json.dumps(dataclasses.asdict(self)))

    @classmethod
    def load(cls) -> Release:
        """Load the release that `release-prepare` saved earlier in the job."""
        path = working_directory() / 'release.json'
        if not path.exists():
            raise ReleaseError('Run the release-prepare action earlier in the same job.')
        return cls(**json.loads(path.read_text()))


def is_version(text: str) -> bool:
    """Return whether this is X.Y.Z or a pre-release of it, with no leading zeros."""
    return bool(_VERSION.fullmatch(text))


def is_final_version(text: str) -> bool:
    """Return whether this is X.Y.Z with no suffix."""
    return bool(_FINAL_VERSION.fullmatch(text))


def check_tag_prefix(prefix: str) -> str:
    """Return the prefix, if it has nothing in it that a tag pattern would expand."""
    if not _TAG_PREFIX.fullmatch(prefix):
        raise ReleaseError(f"{prefix!r} can't be used as a tag prefix.")
    return prefix


def tag_pattern(prefix: str) -> str:
    """Return the glob that matches this repository's release tags."""
    return f'{prefix}[0-9]*.[0-9]*.[0-9]*'
