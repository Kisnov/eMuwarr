// English texts, one file per area, keyed by the Spanish text. A key lives in one file only (i18n.test.ts).
import { common } from './common'
import { shell } from './shell'
import { settings } from './settings'

export const EN_PARTS: Record<string, Record<string, string>> = { common, shell, settings }

export const EN: Record<string, string> = Object.assign({}, ...Object.values(EN_PARTS))
