# release-steps

The steps that our release workflows share. Use them through three actions at the root of this repository:

| action | what it does |
|---|---|
| [`release-prepare`](../release-prepare/action.yaml) | Works out the version and writes the `CHANGES.md` entry. |
| [`release-open`](../release-open/action.yaml) | Drafts the notes, commits what changed, and opens the release pull request. |
| [`release-draft`](../release-draft/action.yaml) | Turns the merged release pull request into a draft GitHub release. |

What differs between repositories stays in their own workflows, as ordinary steps between these. That includes updating the version, since each repository keeps it in different files.

The changelog and the notes come from [`changelog`](../changelog) and [`draft-release-notes`](../draft-release-notes), at the same commit as the action.

## Proposing a release

```yaml
on:
  workflow_dispatch:
    inputs:
      version:
        description: The version to release. Leave it empty to work it out from the commits.
        type: string
      dry_run:
        description: Do everything except push the branch and open the pull request.
        default: false
        type: boolean

permissions: {}

jobs:
  propose:
    runs-on: ubuntu-latest
    environment: release-notes  # Required to access secrets.OPENROUTER_API_KEY.
    permissions:
      contents: write  # To push the release-prep branch.
      pull-requests: write  # To open the pull request.
    steps:
      - uses: actions/checkout@<40-char-sha>  # vX.Y.Z
        with:
          ref: main
          fetch-depth: 0  # The release is counted from the last tag.
          persist-credentials: false
      - uses: astral-sh/setup-uv@<40-char-sha>  # vX.Y.Z
        with:
          enable-cache: false
      - uses: canonical/charm-tech-code/release-prepare@<40-char-sha>  # vX.Y.Z
        id: prepare
        with:
          version: ${{ inputs.version }}
          dry-run: ${{ inputs.dry_run }}
          tag-prefix: v
      - name: Update the version
        env:
          VERSION: ${{ steps.prepare.outputs.version }}
        run: uv version --no-sync "$VERSION"
      - uses: canonical/charm-tech-code/release-open@<40-char-sha>  # vX.Y.Z
        with:
          openrouter-api-key: ${{ secrets.OPENROUTER_API_KEY }}
          openrouter-model: ${{ vars.OPENROUTER_MODEL }}
          docs-url: https://example.com/docs
          details: "* The version in `pyproject.toml` and `uv.lock` goes to ${{ steps.prepare.outputs.version }}."
          guide-url: https://github.com/canonical/example/blob/main/CONTRIBUTING.md#releasing
```

Both actions have to be in the same job, because `release-open` uses files that `release-prepare` leaves in `$RUNNER_TEMP/release`.

`release-open` commits every tracked file that changed. It stops if `CHANGES.md` is the only one, because `release-draft` recognises a release by its version change.

The repository has to allow GitHub Actions to create pull requests. The pull request is opened with the workflow's own token, so its checks wait until someone approves them.

To release from a maintenance branch, check it out and pass its name as `branch`. The name has to end in `-maintenance`. A feature or a breaking change there is an error, unless a version is given, and each batch of cherry-picks is listed as the changes in it.

The READMEs of the two tools explain what goes in the files for `public-api`, `facts` and `exemplars`.

## Creating the draft release

```yaml
on:
  workflow_dispatch:
    inputs:
      pr:
        description: The number of the merged release pull request.
        required: true
        type: number

permissions: {}

# A draft doesn't reserve its tag, so two runs could each create one.
concurrency:
  group: create-draft-release-${{ inputs.pr }}
  cancel-in-progress: false

jobs:
  draft:
    runs-on: ubuntu-latest
    permissions:
      contents: write  # To create the draft release.
      pull-requests: read  # To read the merged pull request.
    steps:
      - uses: astral-sh/setup-uv@<40-char-sha>  # vX.Y.Z
        with:
          enable-cache: false
          ignore-empty-workdir: true  # Nothing is checked out yet.
      - uses: canonical/charm-tech-code/release-draft@<40-char-sha>  # vX.Y.Z
        with:
          pr: ${{ inputs.pr }}
          tag-prefix: v
```

It checks out the merge commit itself. The version is read from `pyproject.toml`, or from a Python file given as `version-file`. Publishing the draft is left to a person, and it is what creates the tag.

## Developing

```shell
uv sync --group unit
uv run pytest
```

The tests use real git repositories and the real changelog and notes tools, with a stand-in for `gh`.
