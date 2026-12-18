// Lo que Tareas enseña de cada tarea y de sus ejecuciones, sin React: estados, cuentas atrás y duraciones.
import { t } from '../i18n'

export type TonoTarea = 'ok' | 'error' | 'aviso' | 'curso' | 'neutro'

const TONO_POR_ESTADO: Record<string, TonoTarea> = {
  completed: 'ok',
  failed: 'error',
  skipped: 'aviso',
  running: 'curso',
}

const ETIQUETA_POR_ESTADO: Record<string, string> = {
  completed: t('Completado'),
  failed: t('Error'),
  skipped: t('Omitido'),
  running: t('Ejecutando'),
  queued: t('En cola'),
  pending: t('Pendiente'),
}

export function tonoDeEstado(estado: string | null): TonoTarea {
  return (estado && TONO_POR_ESTADO[estado]) || 'neutro'
}

export function etiquetaDeEstado(estado: string | null): string {
  if (!estado) return t('Sin ejecutar')
  return ETIQUETA_POR_ESTADO[estado] ?? (estado.charAt(0).toUpperCase() + estado.slice(1))
}

/** «en 2h 5m», «en 4m 23s», «en 12s» o «en breve»; «—» sin fecha. */
export function cuentaAtras(objetivoIso: string | null, ahora: number): string {
  if (!objetivoIso) return '—'
  const objetivo = new Date(objetivoIso).getTime()
  if (Number.isNaN(objetivo)) return '—'
  const dif = objetivo - ahora
  if (dif <= 0) return t('en breve')
  const totalMin = Math.floor(dif / 60000)
  const h = Math.floor(totalMin / 60)
  const m = totalMin % 60
  if (h > 0) return t('en {h}h {m}m', { h, m })
  const s = Math.floor((dif % 60000) / 1000)
  return m > 0 ? t('en {m}m {s}s', { m, s }) : t('en {s}s', { s })
}

/** Lo que tardó una ejecución: «850 ms», «12 s» o «3 min 5 s»; «—» si falta alguna de las dos horas. */
export function duracion(inicioIso: string | null, finIso: string | null): string {
  if (!inicioIso || !finIso) return '—'
  const ms = new Date(finIso).getTime() - new Date(inicioIso).getTime()
  if (Number.isNaN(ms) || ms < 0) return '—'
  if (ms < 1000) return t('{n} ms', { n: ms })
  const s = Math.round(ms / 1000)
  if (s < 60) return t('{n} s', { n: s })
  const min = Math.floor(s / 60)
  return t('{min} min {s} s', { min, s: s % 60 })
}

/** El intervalo de una tarea como se lee: «30 min», «6h», «1h 30 min», «7 días». */
export function etiquetaIntervalo(minutos: number): string {
  if (minutos < 60) return t('{n} min', { n: minutos })
  // Whole days past one read as days: «168h» or «720h» says little.
  if (minutos > 1440 && minutos % 1440 === 0) return t('{n} días', { n: minutos / 1440 })
  const h = Math.floor(minutos / 60)
  const m = minutos % 60
  return m === 0 ? t('{h}h', { h }) : t('{h}h {m} min', { h, m })
}
