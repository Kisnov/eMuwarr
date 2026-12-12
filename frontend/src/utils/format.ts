// Formatting utilities
import { locale, t } from '../i18n'

// Lo que se enseña en una celda o un campo sin dato: la raya, en toda la app.
export const SIN_DATO = '—'

// Figures follow the interface language (i18n locale()). es-ES: punto para los miles y coma para los decimales
// ("51.718", "19,6"). Antes cada sitio lo hacía a su manera y en una misma
// pantalla el punto valía de decimal ("19.6 GB") y de miles ("27.338").
// Como manda la norma es-ES, un número de cuatro cifras no se agrupa ("9631").
export function formatNumero(n: number | null | undefined, decimales = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return SIN_DATO
  return n.toLocaleString(locale(), { minimumFractionDigits: decimales, maximumFractionDigits: decimales })
}

/** A percentage as the interface language writes it, with up to one decimal: «1,2 %» in Spanish, «1.2 %» in English. */
export function formatPorcentaje(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return SIN_DATO
  return `${n.toLocaleString(locale(), { maximumFractionDigits: 1 })}\u00a0%`
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || bytes === 0) return SIN_DATO
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  // Espacio duro (U+00A0): la cifra y la unidad no se separan en dos líneas.
  return `${formatNumero(value, 1)}\u00A0${units[unit]}`
}

// Backend timestamps are UTC. Some carry a 'Z'/offset (ISO), others are naive
// ("YYYY-MM-DD HH:MM:SS" from SQLite CURRENT_TIMESTAMP). Browsers parse a naive
// string as *local* time, which shifts the displayed hour by the tz offset —
// so treat a timezone-less string as UTC before converting to local.
export function parseServerDate(dateStr: string): Date {
  const s = dateStr.trim()
  const hasTz = /([zZ]|[+-]\d{2}:?\d{2})$/.test(s)
  return new Date(hasTz ? s.replace(' ', 'T') : s.replace(' ', 'T') + 'Z')
}

export function formatDate(dateStr: string | null | undefined): string {
  if (!dateStr) return SIN_DATO
  try {
    return parseServerDate(dateStr).toLocaleString(locale(), {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return dateStr
  }
}

// Same as formatDate but with seconds — Subidas' Creado/Finalizado need
// second-level precision (unlike Biblioteca/Peticiones' timestamps, where
// minute precision is enough) since Progreso/Duración already tick in
// seconds and jobs frequently start/finish within the same minute.
export function formatDateTimeSeconds(dateStr: string | null | undefined): string {
  if (!dateStr) return SIN_DATO
  try {
    return parseServerDate(dateStr).toLocaleString(locale(), {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
  } catch {
    return dateStr
  }
}

// Relative "hace X" label (for the requests table).
export function timeAgo(dateStr: string | null | undefined): string {
  if (!dateStr) return SIN_DATO
  try {
    const secs = Math.max(0, Math.floor((Date.now() - parseServerDate(dateStr).getTime()) / 1000))
    if (secs < 60) return t('hace segundos')
    const mins = Math.floor(secs / 60)
    if (mins < 60) return t('hace {n} min', { n: mins })
    const hours = Math.floor(mins / 60)
    if (hours < 24) return t('hace {n} h', { n: hours })
    const days = Math.floor(hours / 24)
    if (days < 30) return days === 1 ? t('hace 1 día') : t('hace {n} días', { n: days })
    const months = Math.floor(days / 30)
    if (months < 12) return months === 1 ? t('hace 1 mes') : t('hace {n} meses', { n: months })
    const years = Math.floor(days / 365)
    return years === 1 ? t('hace 1 año') : t('hace {n} años', { n: years })
  } catch {
    return dateStr
  }
}

export function formatItemType(type: string): string {
  const map: Record<string, string> = {
    movie: t('Película'),
    series: t('Serie'),
    season: t('Temporada'),
    episode: t('Episodio'),
  }
  return map[type] ?? type
}
