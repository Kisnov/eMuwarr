---
name: emuwarr-pr-cycle
description: Take a change to eMuwarr (app or uploadrr/) from branch to a reviewed PR on dev, and for the maintainer to merge. Use when shipping any change to this repo.
---
# PR loop on eMuwarr

`uploadrr/` lives in this repo (git subtree): its changes are eMuwarr PRs too. All work targets `dev`; `main` only moves
at a release. Never commit or open a PR to `main`. Rules in `AGENTS.md` win over this file.

## 0. PR or direct commit? (maintainer)
- `docs:` and `chore:` changes (docs, `.claude/`, config, labels) and 1-2 line text changes: a commit straight to `dev`.
- `feat:`/`fix:` code: a branch and a PR. Group related changes; no PR per one-line fix.
- Contributors always open a PR to `dev` (from a fork or a branch).

## 1. Branch
- From `origin/dev`, named `<type>/<desc>` (`feat/`, `fix/`, `chore/`...).
- On a machine with a shared clone, use a worktree instead of switching branches:
  `git worktree add <dir> -b <type>/<desc> origin/dev`.

## 2. Commits
- Conventional Commits, one English line with the user-visible outcome, one logical change each. No version bump.
- Never put a real upload group or release name in code, tests, fixtures, docs or PRs: use `GRUPO`
  (`git grep -i` before committing). Never name the external project an idea came from: describe eMuwarr's problem.

## 3. Review before the first push
- `/code-review medium <branch>` (`high` for a migration, the upload path or the Uploadrr contract). Fix real findings,
  drop false positives.
- Then a reviewer that didn't write the code (another session or a subagent) gets only the diff and the PR description,
  not the reasons behind them. Fix what it finds before opening the PR.

## 4. Verify
`emuwarr-verify`, plus `emuwarr-uploadrr-contract` when the change crosses the app and `uploadrr/`, `emuwarr-migration`
for schema changes, `emuwarr-frontend-check` for a new page or panel. Check AGENTS.md's "Done means" list.

## 5. Open the PR (non-draft, base `dev`)
- Title in Spanish with a Conventional prefix (`fix: ...`): release notes and the automatic release are built from it,
  and the squash commit takes it.
- Body: the headings of `.github/pull_request_template.md` (`Qué cambia`, `Cómo se ha probado`, `Issue`, its two
  checkboxes), the text under them in English. Say which checks were skipped and why.
- Codex and Gitar review a PR when it opens, Gitar also on every push, and CodeRabbit only when asked.
- CodeRabbit's free plan skips PRs over 100 files: open a review-only PR against a base that already holds the bulk.
- A `:pr-<n>` image is built only with the `imagen` label, and only for branches of this repo: add it when the change
  must be tried on a real install before merging (e.g. a migration that rewrites data). Everything else is tried on `:dev`.

## 6. When a PR goes in
This is the only copy of the rule: other pages link here. On trial until 2027-01-23, when the maintainer decides if it stays.
All four, on the last version:
1. GitHub's checks are green.
2. A reviewer that didn't write the code has reviewed it (step 3).
3. Codex has reviewed it and nothing important is left: ask with `@codex review`, since on its own it only reviews a PR
   when it opens. If it doesn't answer, a second independent reviewer does it.
4. Every reviewer's comment has an answer.

A PR is **delicate** when it changes how an upload is sent (anything in `uploadrr/` except its tests and docs,
`services/upload_execution/`, `services/upload_queue.py` or the contract between the two), rewrites stored data, or
touches keys or access. It also needs:
- One CodeRabbit round: post `@coderabbitai review` alone, once the checks are green and every comment is answered.
  Fix what matters, answer the rest. It gives about one review an hour for all PRs and doesn't queue a refused request.
- A new independent reviewer that reads the final version whole, right before merging, hand-resolved conflicts included.

At most three PRs open at a time, only one of them touching uploads.

Dependabot's PRs don't count: they follow [their own automation](../../../docs/verification.md#ci-and-review-images).

Answering comments:
- Major/Critical: fix now, with a test that fails without the fix. Minor: reply, and let the fix ride on the next push.
- Never resolve a CodeRabbit thread yourself. If it says the finding stands, fix it or ask the maintainer.
- Read `.coderabbit.yaml` (path rules) and `docs/review-facts.md` before arguing with a finding.
- Don't poll in a loop: wait for a PR event or come back later.

## 7. Merge (the maintainer, or a session working for them)
- Re-read the comments right then, resolved threads included (a bot can reply inside one):
  `gh api repos/Kisnov/eMuwarr/pulls/<n>/ccr/review_threads` where GraphQL is unavailable; otherwise `gh api graphql`
  on `reviewThreads{isResolved comments(last:1){author{login}}}`.
- Squash, pinned to the head: `gh api -X PUT repos/Kisnov/eMuwarr/pulls/<n>/merge -f merge_method=squash -f sha=<head>
  -f commit_title="<PR title> (#<n>)" -f commit_message=""`. A merge commit only for `multitracker` or `release/*`.
- Ask the maintainer only when a check fails, an important finding stays unfixed, or the change needs a real install first.

## 8. After merge
- Delete the branch or worktree. A stacked PR keeps its old base: retarget it to `dev`.
- The merge rebuilds `:dev` (app and `uploadrr/`). End with a short list of what to try there.
