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


"""Decide how many approvals a pull request needs, and check it has them.

A pull request is a small change, and needs one approval, if it matches one of
four tiers: team PRs on low-risk paths, Dependabot bumps, automated release
PRs, and prints-charming-bot updates. Anything else needs two. In the
`second-review` mode it runs the other way round: one approval, unless a
configured condition (a path, a new dependency, an outside author, the label)
asks for two. `_tiers` holds
the rules and nothing else: no network, no clock. `_github` is the REST client,
and `_cli` is the console script that joins the two.
"""
