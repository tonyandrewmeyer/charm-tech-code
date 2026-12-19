# charm-tech-code

Shared tooling for the Charm Tech repositories (`operator`, `charmlibs`, `jubilant`, `pebble`, `concierge`, and the rest of the estate).

Each tool is its own package in its own top-level directory, with its own `pyproject.toml`, `src/`, `tests/` and lockfile - the same shape `canonical/charmlibs` uses. Adding a tool means adding a directory, not adding to an existing package, so a tool's dependencies are paid only by the workflows that run that tool.

| directory | what it does |
|---|---|
| [`ai-failure-notifier`](ai-failure-notifier) | Triages and enriches the issue opened when a scheduled workflow fails. |
| [`changelog`](changelog) | Turns a range of commits into our changelog format, and makes the version decisions around a release. |
| [`draft-release-notes`](draft-release-notes) | Drafts a release's notes with a model, for a human to edit before publishing. |
| [`release-steps`](release-steps) | The steps that our release workflows share. Used through the `release-prepare`, `release-open` and `release-draft` actions. |

Code here is consumed by workflow YAML in the repository that runs it, pinned by commit SHA:

```yaml
run: uvx --from "git+https://github.com/canonical/charm-tech-code@<40-char-sha>#subdirectory=ai-failure-notifier" ai-failure-notifier
```

The point is that the code lives in one place. A tool used by eleven repositories should be fixed once, not eleven times, and the workflow YAML that differs per repository stays in that repository.

The SHA in the `uvx` line is the version, which is the same trust decision every pinned `uses: actions/checkout@<sha>` line in those repositories already makes.

The release tools are also available as actions, in the `release-prepare`, `release-open` and `release-draft` directories. An action is downloaded with the rest of this repository, so it runs the tools from the commit it is pinned to, and there is nothing else to pin:

```yaml
uses: canonical/charm-tech-code/release-prepare@<40-char-sha>  # v1.0.0
```

## Version tags

Nothing is published, but `main` is tagged so that Dependabot can update the pinned actions. It only updates a SHA in a repository that has version tags, and it doesn't update the `uvx` lines at all.

There is one version for the whole repository, `vX.Y.Z`:

* a major version for a change that a workflow using one of the actions or tools has to be edited for, such as a removed input
* a minor version for a new input, option or tool, or a change to what the tools write
* a patch version for anything else

Tag `main` when it has something the other repositories should pick up:

```shell
gh release create vX.Y.Z --repo canonical/charm-tech-code --target main --generate-notes
```

## Configuration

Ruff's configuration lives in the root `pyproject.toml` and is copied from `canonical/operator`, so that a file can move between the two repositories without being reformatted. Packages deliberately do not carry their own `[tool.ruff]` block: ruff uses the closest configuration it finds rather than merging, so a local one would silently override the shared one.

`preview` is set in configuration rather than passed as `--preview` on the command line, which is how operator's `tox.ini` does it. That way an editor, a hook and CI agree without anyone having to remember the flag. It is load-bearing rather than cosmetic - the preview style hugs brackets inside calls, and without it a good deal of existing code reformats.

## Developing

```shell
cd <package>
uv sync --group unit
uv run pytest
```

Lint and format run from the root, across every package at once:

```shell
uv run --group lint ruff check .
uv run --group lint ruff format --check .
```
