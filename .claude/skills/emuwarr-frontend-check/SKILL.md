---
name: emuwarr-frontend-check
description: Self-check a new or reworked eMuwarr React page or panel before pushing, to catch the state, i18n and focus bugs reviews keep finding.
---
# eMuwarr frontend self-check

Feature PRs on pages (Instancias, Configuración, Tareas...) have needed 6-13 `fix:` follow-ups each after review, every
round costing a review. Run this before the first push of any `feat:` touching `frontend/src/`.

## 1. Walk the checklist against the diff
For each item that applies, write a vitest case that fails without the fix:
- **Newest read wins**: a slow earlier response never overwrites a newer one (ignore stale answers by request id or abort).
- **Failed refresh**: never stuck on "loading"; shows the error and a retry.
- **Partial or failed outcome** is shown as such, never as an empty list.
- **Unsaved drafts** survive re-reads, push events, tab switches and restores.
- **Focus** stays where it was on save and when content refits.
- **Back/Forward** restores filters and selection (URL state).
- **Scale**: long lists are virtualised (`RejillaVirtual`); nothing loads a whole library at once.
- **Request and response shapes**: every field the page sends exists in the backend's request model, and it reads the
  exact names the response has.

## 2. House rules
- Every new UI string goes through `t()`/`tj()` (`frontend/src/i18n/`), keyed by the Spanish text, with its English
  entry in `i18n/en/<area>.ts` and its Catalan entry in `i18n/ca/<area>.ts` (`i18n.test.tsx` fails on a missing or
  unused entry).
- No new `setInterval` or chained `setTimeout` polls: push from the server (`events.publish` in the one place that writes
  the data). Otherwise `test_no_han_aparecido_sondeos_nuevos` fails.
- Dialogs through `components/Modal.tsx`; design tokens, not inline colours; no raw `vh`/`dvh` (use
  `calc(var(--vh100) * ...)`).
- Frontend copies of backend constants must match (`test_copias_frontend.py`).
- Improve how content reads, don't restyle: rounded soft corners, compact but readable.

## 3. Verify
`emuwarr-verify` (frontend checks and the backend tests that name `frontend`), and look at the page at 390, 1440 and
2460 px wide.

## 4. After review
When a review still finds a state bug of a new kind, add it to the checklist in step 1.
