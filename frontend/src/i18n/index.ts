/**
 * Interface language. The Spanish text is the key: `t('Guardar')` returns it as is in Spanish (the default), and
 * English and Catalan look it up in `en/` and `ca/` and fall back to the Spanish text. `t()` only takes a string literal (the
 * `i18n.test.ts` scan checks that every key has its English entry and every entry is still used), so build
 * variable parts with `{name}` placeholders: `t('Hace {n} min', { n })`, and `tj()` when a part is an element.
 *
 * The language is set per install (Ajustes → Configuración, `ui_language`) and cached here so the first render
 * already uses it; `/api/setup/status` brings the server's value at every start.
 */
import { createElement, Fragment, type ReactNode } from 'react'

export type Language = 'es' | 'en' | 'ca'

export const LANGUAGES: { value: Language; label: string }[] = [
  { value: 'es', label: 'Español' },
  { value: 'en', label: 'English' },
  { value: 'ca', label: 'Català' },
]

/** Narrows a stored or received value to a known language; null when it is unknown. */
export function asLanguage(value: unknown): Language | null {
  return value === 'es' || value === 'en' || value === 'ca' ? value : null
}

const STORAGE_KEY = 'emuwarr.language'

function stored(): Language {
  try {
    return asLanguage(localStorage.getItem(STORAGE_KEY)) ?? 'es'
  } catch {
    return 'es'
  }
}

// Wait here so importing modules can translate their top-level constants before the first render.
const preferred = stored()
let dictionary: Record<string, string> | undefined
if (preferred !== 'es') {
  try {
    dictionary = preferred === 'en' ? (await import('./en')).EN : (await import('./ca')).CA
  } catch (error) {
    console.warn('No se pudo cargar el idioma de la interfaz.', error)
  }
}
const current = dictionary ? preferred : 'es'

export function language(): Language {
  return current
}

/** The locale for dates and numbers. */
export function locale(): string {
  return current === 'en' ? 'en-GB' : current === 'ca' ? 'ca-ES' : 'es-ES'
}

// A key may end in `|context` when one Spanish word needs two translations (`t('Subida|estado')`); Spanish drops it.
const CONTEXT = /\|[a-z]+$/

export function t(es: string, vars?: Record<string, string | number>): string {
  const text = dictionary?.[es] || es.replace(CONTEXT, '')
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
  const next = asLanguage(value)
  if (!next) return false
  // Keep the stored preference even if its dictionary failed during this startup.
  if (next === preferred) return false
  try {
    localStorage.setItem(STORAGE_KEY, next)
  } catch {
    // Without storage the reload would come back in the same language and loop.
    return false
  }
  return true
}
