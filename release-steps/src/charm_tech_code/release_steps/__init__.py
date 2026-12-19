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

"""The steps that every Charm Tech release workflow shares.

The `release-prepare`, `release-open` and `release-draft` actions at the root
of this repository are thin wrappers around the `release-steps` console script.
The changelog and the notes come from the `changelog` and `draft-release-notes`
packages beside this one; this package does the git and GitHub work around them.
"""
