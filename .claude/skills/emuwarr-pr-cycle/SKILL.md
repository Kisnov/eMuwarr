---
name: emuwarr-pr-cycle
description: Take a change to eMuwarr (app or uploadrr/) from branch to a reviewed PR on dev, and for the maintainer to merge. Use when shipping any change to this repo.
---
# PR loop on eMuwarr

`uploadrr/` lives in this repo (git subtree): its changes are eMuwarr PRs too. All work targets `dev`; `main` only moves
at a release. Never commit or open a PR to `main`. Rules in `CLAUDE.md` win over this file.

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

## 3. Self-review before the first push
`/code-review medium <branch>` (`high` for a migration, the upload path or the Uploadrr contract). Fix real findings,
drop false positives.

## 4. Verify
`emuwarr-verify`, plus `emuwarr-uploadrr-contract` when the change crosses the app and `uploadrr/`, `emuwarr-migration`
for schema changes, `emuwarr-frontend-check` for a new page or panel. Check CLAUDE.md's "Done means" list.

## 5. Open the PR (non-draft, base `dev`)
- Title in Spanish with a Conventional prefix (`fix: ...`): release notes and the automatic release are built from it,
  and the squash commit takes it.
- Body: the headings of `.github/pull_request_template.md` (`Qué cambia`, `Cómo se ha probado`, `Issue`, its two
  checkboxes), the text under them in English. Say which checks were skipped and why.
- A PR to `dev` is reviewed automatically. A PR stacked on another branch is not: comment `@coderabbitai review` once.
- CodeRabbit's free plan skips PRs over 100 files: open a review-only PR against a base that already holds the bulk.
- A `:pr-<n>` image is built only with the `imagen` label, and only for branches of this repo: add it when the change
  must be tried on a real install before merging (e.g. a migration that rewrites data). Everything else is tried on `:dev`.

## 6. Bot reviews: CodeRabbit, Qodo, PR-Agent (Gemini)
- Don't poll in a loop; wait for a PR event or come back later.
- CodeRabbit gives about one review an hour, shared by all PRs; every push costs one, and a request while rate-limited
  is not queued. Small frontend-only or workflow PRs don't wait for it.
- Each thread: fix it or reply with the reason. Major/Critical: fix now, with a test that fails without the fix.
  Minor/nitpick: reply; the fix rides on the next push that happens anyway. Batch fixes into one push.
- Never resolve a CodeRabbit thread yourself: wait for its OK. If it says the finding is not resolved, fix it or
  leave the accepted limit to the maintainer.
- "Review paused" or skipped: post `@coderabbitai review` alone, once CI is green and every thread is answered, after
  checking the head isn't already reviewed ("up to <sha>" in its summary).
- PR-Agent reviews on open only; the maintainer re-runs it with `/review`, `/improve` or `/ask ...`.
- Before arguing with a finding, read the path rules in `.coderabbit.yaml` and `.pr_agent.toml`.

## 7. Merge (maintainer only)
When CI is green on the head, the self-review is done and every bot thread is answered:
- Re-read the threads right then: list each thread's last comment author and read every one not by the maintainer,
  resolved ones included (a bot can reply inside a resolved thread). REST:
  `gh api repos/Kisnov/eMuwarr/pulls/<n>/ccr/review_threads` where GraphQL is unavailable; otherwise `gh api graphql`
  on `reviewThreads{isResolved comments(last:1){author{login}}}`.
- Squash, pinned to the head: `gh api -X PUT repos/Kisnov/eMuwarr/pulls/<n>/merge -f merge_method=squash -f sha=<head>`.
  A merge commit only for `multitracker` or `release/*` into `dev`.
- Ask the maintainer instead when a check fails, a finding is left as an accepted limit, or the change needs a test on
  a real install first.

## 8. After merge
- Delete the branch or worktree. A stacked PR keeps its old base: retarget it to `dev`.
- The merge rebuilds `:dev` (app and `uploadrr/`). End with a short list of what to try there.
