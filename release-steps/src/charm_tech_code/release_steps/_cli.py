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

"""The console script: one subcommand for each step of the release actions.

The inputs come from the environment, where `action.yaml` puts them, rather
than from options, so that no input is ever part of a shell script.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence

from ._draft import draft, read_pull_request
from ._notes import notes
from ._open import open_pull_request
from ._prepare import prepare
from ._run import ReleaseError, annotate

_STEPS = {
    'prepare': prepare,
    'notes': notes,
    'open': open_pull_request,
    'read-pull-request': read_pull_request,
    'draft': draft,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Run one step, and turn a failure into an error annotation."""
    parser = argparse.ArgumentParser(prog='release-steps', description=__doc__)
    parser.add_argument('step', choices=_STEPS)
    args = parser.parse_args(argv)
    try:
        _STEPS[args.step]()
    except ReleaseError as exc:
        annotate('error', str(exc))
        return 1
    except subprocess.CalledProcessError as exc:
        command = ' '.join(exc.cmd[:3])
        annotate('error', f'`{command}` failed with exit code {exc.returncode}; see the log.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
