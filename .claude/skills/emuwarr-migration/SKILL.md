---
name: emuwarr-migration
description: Write an eMuwarr SQLite schema migration (new column, table or data rewrite) that is safe to rerun and tested from the previous version.
---
# eMuwarr schema migration

A wrong migration loses users' data. Follow every step.

## 1. Write it
- Bump `SCHEMA_VERSION` in `emuwarez_uploadrr/database.py`. Check `origin/dev` and open PRs first: two branches bumping
  to the same number show no conflict on that line, only in the cascade.
- Add a `_migrate_*` call at the **end** of the cascade in `init_db`.
- New columns only through `_anadir_columna` (quiet only when the column already exists).
- The cascade is not one transaction and the version is stored at the end, so a pass that fails halfway runs again
  from the top. **Every migration must be safe to run twice.**
- A migration that rewrites or deletes data runs only when `desde` crosses its schema.
- Stored or sent names (tables, columns, settings keys, API routes, event names) keep their name unless this migration
  renames them.
- Never hold a write transaction across a network call: commit first.
- Settings only through `services/settings.py` or `database.py`; `web/` never speaks SQL.
- Scale: libraries hold thousands of items. Rewrite in bounded batches, never load a whole table into memory.

## 2. Test it
- Upgrade from a DB at the previous version, with representative rows.
- Rerun after a simulated failure halfway: the result is the same.
- A fresh DB reaches the new version.
- A DB from a newer version is refused (`BaseMasNuevaError`).

## 3. Verify and ship
- Full backend suite (`emuwarr-verify`).
- `emuwarr-pr-cycle`, with `/code-review high`. If it rewrites or deletes data, add the `imagen` label so the maintainer
  can try `:pr-<n>` on a real install before merging (startup keeps a `backups/pre-migracion-*.db` copy).
