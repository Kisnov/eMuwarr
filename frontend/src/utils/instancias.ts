import type { InstanceSafeResponse } from '../types/api'
import { parseServerDate } from './format'
import { isValidHttpUrl } from './validation'
import { t } from '../i18n'

// Errores de campo de un formulario de instancia (Instancias y el asistente); vacío si todo está bien.
export interface ErroresDeCampo { name?: string; url?: string; api_key?: string }

// Una carpeta manual no lleva URL ni clave: `url` es su ruta, absoluta tal como la ve la aplicación.
export function validarInstancia(
  f: { type?: string; name?: string; url?: string; api_key?: string }, exigirClave: boolean,
): ErroresDeCampo {
  const e: ErroresDeCampo = {}
  if (!f.name?.trim()) e.name = t('Escribe un nombre.')
  if (f.type === 'carpeta') {
    if (!f.url?.trim()) e.url = t('Escribe la ruta de la carpeta.')
    else if (!f.url.trim().startsWith('/')) e.url = t('La ruta tiene que ser absoluta: empieza por /.')
    return e
  }
  if (!f.url?.trim()) e.url = t('Escribe la URL de la instancia.')
  else if (!isValidHttpUrl(f.url)) e.url = t('La URL debe empezar por http:// o https:// e incluir un host válido.')
  if (exigirClave && !f.api_key?.trim()) e.api_key = t('Pega la API key de la instancia.')
  return e
}

// Una instancia que la vigilancia no vio responder en su última mirada (dato de /dashboard/summary).
export interface CaidaDeInstancia {
  id: number
  nombre: string
  tipo: string
  ultima_sincronizacion: string | null
}

export interface EstadoDeInstancia {
  tono: 'ok' | 'error' | 'aviso' | 'neutro'
  etiqueta: string
  // Why it fails or warns, said on the row («Última sincronización» + the reason); only a failure or warning has one.
  detalle?: { titulo: string; valor: string }
  // Which evidence decided it: the health watch, the last library sync or the last connection test.
  source?: 'watch' | 'sync' | 'test'
}

// A test run from Instancias in this visit, before the list is read again: whether it passed, when and what it said.
export interface PageTest { ok: boolean; at: number; text: string }

export interface HealthInputs {
  // When the watch's view (`caidas`) was read: a watch failure counts as seen then.
  watchAt?: number
  pageTest?: PageTest
}

const timeOf = (s: string | null | undefined) => {
  const ms = s ? parseServerDate(s).getTime() : NaN
  return Number.isNaN(ms) ? 0 : ms
}

/**
 * How an instance is, without claiming more than is known. Disabled comes first; otherwise the newest evidence wins
 * among the health watch (`instancias_caidas`), its last library sync (`last_sync`) and its last connection test (the
 * server's `last_test_*`, or one run from this page). A failed sync turns a passed test red only when it came later, and
 * a test that passed after a failed sync turns it green again. With none of them it doesn't say it responds.
 */
export function estadoDeInstancia(inst: InstanceSafeResponse, caidas: CaidaDeInstancia[], inputs: HealthInputs = {}): EstadoDeInstancia {
  if (!inst.enabled) return { tono: 'neutro', etiqueta: t('Desactivada') }
  const evidence: { at: number; health: EstadoDeInstancia }[] = []
  const { pageTest } = inputs
  if (pageTest) {
    evidence.push({ at: pageTest.at, health: pageTest.ok
      ? { tono: 'ok', etiqueta: t('Prueba correcta'), source: 'test' }
      : { tono: 'error', etiqueta: t('Prueba fallida'), source: 'test', detalle: { titulo: t('Última prueba'), valor: pageTest.text } } })
  }
  if (caidas.some(c => c.id === inst.id)) {
    evidence.push({ at: inputs.watchAt ?? Date.now(), health: {
      tono: 'error', etiqueta: t('No responde'), source: 'watch',
      detalle: { titulo: t('Vigilancia'), valor: t('No respondió en su última comprobación.') },
    } })
  }
  const sync = inst.last_sync
  if (sync) {
    const health: EstadoDeInstancia = !sync.error
      ? { tono: 'ok', etiqueta: t('Sincronizada'), source: 'sync' }
      : { tono: sync.imported > 0 ? 'aviso' : 'error', source: 'sync',
          etiqueta: sync.imported > 0 ? t('Sincronizada con errores') : t('Error al sincronizar'),
          detalle: { titulo: t('Última sincronización'), valor: sync.error } }
    evidence.push({ at: timeOf(sync.at), health })
  }
  const test = inst.last_test_status
  if (test) {
    const reason = test.replace(/^error:\s*/i, '')
    evidence.push({ at: timeOf(inst.last_test_at), health: test === 'ok'
      ? { tono: 'ok', etiqueta: t('Prueba correcta'), source: 'test' }
      : { tono: 'error', etiqueta: t('Prueba fallida'), source: 'test', detalle: { titulo: t('Última prueba'), valor: reason || t('error desconocido') } } })
  }
  // The newest wins; on a tie, the first listed (this page's own test, then the watch).
  const newest = evidence.reduce<typeof evidence[number] | null>((best, e) => (!best || e.at > best.at ? e : best), null)
  return newest?.health ?? { tono: 'neutro', etiqueta: t('Sin probar') }
}

// How many titles an instance brings to the library, with the right noun: films, series, or titles for a folder.
export function itemCountLabel(type: string, n: number): string {
  if (type === 'radarr') return n === 1 ? t('1 película') : t('{n} películas', { n })
  if (type === 'sonarr') return n === 1 ? t('1 serie') : t('{n} series', { n })
  return n === 1 ? t('1 título') : t('{n} títulos', { n })
}

// What a sync brought: «12 importados, 1 no disponible».
export function syncCountsLabel(imported: number, missing: number): string {
  const got = imported === 1 ? t('1 importado') : t('{n} importados', { n: imported })
  const gone = missing === 1 ? t('1 no disponible') : t('{n} no disponibles', { n: missing })
  return `${got}, ${gone}`
}
