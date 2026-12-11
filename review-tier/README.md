# review-tier

Decides how many approvals a pull request needs, and fails until it has them.

The repository's ruleset requires one approval and this check as a required status. A PR passes with one approval unless it meets one of the conditions in the configuration that ask for a second review, and then it needs two. The configuration is read from the PR's base branch, never its head, so a PR can't change the rules it's judged by.

## When a PR needs two approvals

A PR needs two approvals if any of these holds:

* **A path rule matches.** Each `[second-review.paths.<name>]` table has a `reason`, a list of `paths` globs and an optional `except` list. `*` matches across `/`, and a rename counts both where the file went and where it came from. A repository can have as many path rules as it likes, such as one for its public API and one for its release workflows and packaging.
* **A dependency file adds a package.** For each file that changed and matches a `dependency-files` glob, the check compares the packages it names at the merge base and at the head. A package that is only in the head is a new dependency. A version bump of a package that is already there isn't, and nor is moving one between dependency groups. The kind of file comes from its name: `uv.lock` (every locked package, so a new indirect dependency counts), `pyproject.toml` (the project's dependencies, optional dependencies, dependency groups, build requirements and uv's `dev-dependencies`), a requirements `.txt` file, `package.json` and `package-lock.json`. A file the check can't read counts as adding a dependency.
* **The author is outside the team and the PR isn't trivial.** The author isn't on `team`, and at least `line-limit` lines changed. Bots aren't on the team list, so this applies to Dependabot's PRs too. Set `outside-authors = false` to turn it off.
* **The `full-review` label has been added** (or the one the configuration's `label` names). Anyone with triage access can add it, and it's sticky: once it has been added, the PR needs two approvals even if it's removed. A security-sensitive change gets two approvals this way, since no path or dependency rule can tell that a change is security-sensitive.
* **GitHub's list of the PR's commits or files is cut short.** The REST API stops at 250 commits and 3000 files, and a PR that size needs two approvals rather than a decision on part of it.

The check tries every condition, and the summary lists each one that holds, naming the paths and packages, so a PR page shows everything that asked for a second approval. Nothing lowers the number below one.

An approval counts if it's from someone on the `reviewers` list in the configuration (the team list, if there's no `reviewers` list), other than the author, and it's still that reviewer's latest decision: requesting changes, or having the approval dismissed, takes it away. Each reviewer counts once.

## Configuration

The configuration is `.github/review-tier.toml` on the base branch:

```toml
line-limit = 300
team = ["benhoyt", "dwilding"]

[second-review]
outside-authors = true  # The default.
dependency-files = ["pyproject.toml", "uv.lock"]

[second-review.paths.public-api]
reason = "the public API"
paths = ["src/pkg/_cli.py", "src/pkg/_config.py"]

[second-review.paths.release]
reason = "a release workflow or packaging"
paths = [".github/workflows/publish.yaml", ".github/release/*"]
except = [".github/release/README.md"]
```

`line-limit`, `team` and the `[second-review]` table are required, and so are `reason` and a non-empty `paths` in each path rule. A missing key, or an unknown key in `[second-review]` or a path rule, is an error that names the key. `tests/fixtures/review-tier-charmlint.toml` is the configuration proposed for `canonical/charmlint`.

## Running it

A workflow along these lines runs the check. Pin `setup-uv` and the `charm-tech-code` commit by SHA.

```yaml
name: Review tier

on:
  pull_request:
    types: [opened, synchronize, reopened, edited, labeled, unlabeled]
  pull_request_review:
    types: [submitted, dismissed]

permissions:
  contents: read
  pull-requests: read

jobs:
  review-tier:
    runs-on: ubuntu-latest
    steps:
      - uses: astral-sh/setup-uv@<40-char-sha>  # vX.Y.Z
      - run: uvx --from "git+https://github.com/canonical/charm-tech-code@<40-char-sha>#subdirectory=review-tier" review-tier "$PR_NUMBER"
        env:
          GITHUB_TOKEN: ${{ github.token }}
          PR_NUMBER: ${{ github.event.pull_request.number }}
```

It reads `GITHUB_REPOSITORY` and `GITHUB_TOKEN` from the environment, and needs only `contents: read` and `pull-requests: read`. It has no secrets and needs no org-read token, so it runs the same on a PR from a fork.

## What the check assumes

The check only decides anything when its workflow runs, and it trusts the ruleset for the rest, so the workflow and the ruleset need to be set up like this:

* The workflow runs on `pull_request` and `pull_request_review`, never `pull_request_target`. The check needs no secrets and no write access, so there's no reason to use `pull_request_target`, which runs with the repository's secrets and, unless `permissions` says otherwise, a token that can write.
* The `pull_request` types include `labeled` and `unlabeled`, so adding the `full-review` label fails the check straight away rather than at the next push, and `edited`, so the check runs again when the PR's base branch changes. The `pull_request_review` types include `submitted` and `dismissed`, so the check notices a new approval, or one taken away.
* The step sets `GITHUB_TOKEN` from `github.token`. Actions doesn't put the token in the environment by default, and without it the check makes unauthenticated API calls, which are limited to 60 an hour for each IP address, and runner addresses are shared.
* The ruleset requires one approval, dismisses stale approvals when new commits are pushed, and requires this check's job (`review-tier` above) to pass. The check counts an approval no matter which commit it was given on, so without dismissal an approval of an earlier, smaller change keeps counting after a push.

## Developing

```shell
uv sync --group unit
uv run pytest
```
