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

"""Draft the release notes, with the `draft-release-notes` tool."""

from __future__ import annotations

from ._release import Release
from ._run import input_file, read_input, repository, repository_url, tool, working_directory


def notes() -> None:
    """Write the draft title and notes, or placeholders if there is no model to ask."""
    release = Release.load()
    directory = working_directory()
    options = [
        *('--repo', repository()),
        *('--version', release.version),
        *('--previous', release.previous.removeprefix(release.tag_prefix)),
        *('--branch', release.branch),
        *('--changelog', str(directory / 'changes-entry.md')),
        *('--commits', str(directory / 'commits.txt')),
        *('--compare-url', f'{repository_url()}/compare/{release.previous}...{release.tag}'),
        *('--output', str(directory / 'notes.md')),
        *('--title-output', str(directory / 'title.md')),
        *('--second-output', str(directory / 'second-draft.md')),
    ]
    optional = {
        '--newest-release': release.newest,
        '--public-api': release.public_api,
        '--exemplars': input_file('EXEMPLARS'),
        '--facts': input_file('FACTS'),
        '--docs-url': read_input('DOCS_URL'),
        '--docs-dir': read_input('DOCS_DIR'),
    }
    for option, value in optional.items():
        if value:
            options += [option, value]
    tool('draft-release-notes', *options)
