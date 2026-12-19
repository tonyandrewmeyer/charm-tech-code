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

"""Running other programs, and talking to the workflow run."""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys
from collections.abc import Mapping


class ReleaseError(Exception):
    """The release can't go on, for a reason that the person running it can act on."""


def run(*args: str, stdin: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Run a command and return its stdout, leaving stderr to reach the log."""
    return subprocess.run(
        args,
        input=stdin,
        stdout=subprocess.PIPE,
        text=True,
        check=True,
        env={**os.environ, **env} if env else None,
    ).stdout


def succeeds(*args: str) -> bool:
    """Run a command quietly and say whether it exited zero."""
    return subprocess.run(args, capture_output=True, check=False).returncode == 0


def tool(name: str, *args: str, stdin: str | None = None) -> str:
    """Run one of this repository's other tools, and return its stdout.

    It is the console script installed beside this one, rather than
    `python -m`, which would import from the repository being released first.
    """
    return run(str(pathlib.Path(sys.executable).with_name(name)), *args, stdin=stdin)


def read_input(name: str) -> str:
    """Return an action's input, which `action.yaml` passes as `INPUT_<NAME>`."""
    return os.environ.get(f'INPUT_{name}', '').strip()


def input_file(name: str) -> str:
    """Return an input that is a path, after checking that the file is there."""
    path = read_input(name)
    if path and not pathlib.Path(path).is_file():
        option = name.lower().replace('_', '-')
        raise ReleaseError(f'There is no file at {path}, which was given as {option}.')
    return path


def set_outputs(**outputs: str) -> None:
    """Set step outputs, with underscores in their names turned into hyphens."""
    lines: list[str] = []
    for name, value in outputs.items():
        if '\n' in value or '\r' in value:
            raise ReleaseError(f'The {name} output has a line break in it: {value!r}')
        lines.append(f'{name.replace("_", "-")}={value}\n')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
        f.writelines(lines)


def add_summary(text: str) -> None:
    """Add some Markdown to the run's summary page."""
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
        f.write(text)


def annotate(level: str, message: str) -> None:
    """Show an `error` or `warning` annotation on the workflow run."""
    # These are the characters that a workflow command needs escaped.
    escaped = message.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
    print(f'::{level}::{escaped}', flush=True)


def repository() -> str:
    """Return the repository being released, as `owner/name`."""
    return os.environ['GITHUB_REPOSITORY']


def repository_url() -> str:
    """Return the address of the repository being released."""
    return f'{os.environ["GITHUB_SERVER_URL"]}/{repository()}'


def working_directory() -> pathlib.Path:
    """Return the directory, outside the checkout, where the steps leave their files."""
    path = pathlib.Path(os.environ['RUNNER_TEMP'], 'release')
    path.mkdir(exist_ok=True)
    return path
