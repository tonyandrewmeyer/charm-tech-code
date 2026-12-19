<!--
The release-open action fills this in as the description of the release pull
request. The markers are how the release-draft action lifts the title's summary
and the notes back out of the description when it creates the draft release, so
anything written outside them is for reviewers and goes no further. They are
HTML comments, which a reader of the pull request doesn't see, so each pair also
gets a visible heading just outside it.
-->
Prepares the ${version} release from `${branch}`.

* `CHANGES.md` has a new entry for ${version}.
* [Commits since ${previous}](${repo_url}/compare/${previous}...${branch})
${details}
${version_note}

The GitHub release is titled `${version}: ` followed by the summary under "Release title", and its body is the notes under "Release notes". Edit both here: this description is where they are read from. Each is wrapped in hidden markers, which you will see when you edit; keep them.

Under the notes, the release also gets this version's `CHANGES.md` entry, an "All commits" link, and ${thanks}. They are added when the draft release is created, so they aren't below.

## Next steps

This pull request starts as a draft, for whoever ran the workflow to tidy up before anyone else looks at it.

1. Edit the release title and notes below. A model drafted them: resolve every **Unsure:** note in the notes under "Release notes", and cut anything a reader doesn't need. Fix the changelog entry in `CHANGES.md` too, if it needs it.
2. Approve the workflows so that the checks run, with the button near the bottom of the pull request (it was opened with the workflow's own token, so GitHub holds them for approval).
3. Mark the pull request ready for review, and ask for a review.
4. Once it's approved and the checks pass, merge it.
5. Run [Create the draft release](${repo_url}/actions/workflows/${draft_workflow}) with **@PR_NUMBER@** as the pull request number. ${draft_note}
6. Read the draft release, then publish it. ${latest_advice} Publishing creates the `${tag}` tag and uploads to PyPI.
${guide}
## Release title

<!-- release-title:start -->

${title}
<!-- release-title:end -->

## Release notes

<!-- release-notes:start -->

${notes}
<!-- release-notes:end -->

${first_draft}${second_draft}
