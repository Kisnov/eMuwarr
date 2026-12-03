/**
 * Interface language. The Spanish text is the key: `t('Guardar')` returns it as is in Spanish (the default), and
 * English looks it up in `en/` and falls back to the Spanish text. `t()` only takes a string literal (the
 * `i18n.test.ts` scan checks that every key has its English entry and every entry is still used), so build
 * variable parts with `{name}` placeholders: `t('Hace {n} min', { n })`, and `tj()` when a part is an element.
 *
 * The language is set per install (Ajustes → Configuración, `ui_language`) and cached here so the first render
 * already uses it; `/api/setup/status` brings the server's value at every start.
 */
import { createElement, Fragment, type ReactNode } from 'react'
import { EN } from './en'

export type Language = 'es' | 'en'

export const LANGUAGES: { value: Language; label: string }[] = [
  { value: 'es', label: 'Español' },
  { value: 'en', label: 'English' },
]

const STORAGE_KEY = 'emuwarr.language'

function stored(): Language {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'en' ? 'en' : 'es'
  } catch {
    return 'es'
  }
}

// Read when the module loads, before any other module's top-level `t()` runs.
const current: Language = stored()

export function language(): Language {
  return current
}

/** The locale for dates and numbers. */
export function locale(): string {
  return current === 'en' ? 'en-GB' : 'es-ES'
}

// A key may end in `|context` when one Spanish word needs two English ones (`t('Subida|estado')`); Spanish drops it.
const CONTEXT = /\|[a-z]+$/

export function t(es: string, vars?: Record<string, string | number>): string {
  const text = (current === 'en' && EN[es]) || es.replace(CONTEXT, '')
  if (!vars) return text
  return text.replace(/\{(\w+)\}/g, (m, name: string) => (name in vars ? String(vars[name]) : m))
}

/** Like `t()`, for a sentence with elements inside: `tj('Pulsa {boton} para seguir', { boton: <b>{t('Guardar')}</b> })`. */
export function tj(es: string, parts: Record<string, ReactNode>): ReactNode[] {
  return t(es).split(/(\{\w+\})/).map((piece, i) => {
    const name = /^\{(\w+)\}$/.exec(piece)?.[1]
    return createElement(Fragment, { key: i }, name && name in parts ? parts[name] : piece)
  })
}

/** Caches the server's language. True when it differs from the one in use: the page has to reload. */
export function adoptLanguage(value: string | null | undefined): boolean {
  // A missing or unknown value says nothing about the setting: keep the cached one.
  if (value !== 'es' && value !== 'en') return false
  const next: Language = value
  if (next === current) return false
  try {
    localStorage.setItem(STORAGE_KEY, next)
  } catch {
    // Without storage the reload would come back in the same language and loop.
    return false
  }
  return true
}
