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
  // When the watch saw it fail, on the server's clock (older servers don't send it).
  checked_at?: string | null
}

export interface InstanceHealth {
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
  // When the watch's view (`caidas`) was read: a watch failure without its own `checked_at` counts as seen then.
  watchAt?: number
  pageTest?: PageTest
}

const timeOf = (s: string | null | undefined) => {
  const ms = s ? parseServerDate(s).getTime() : NaN
  return Number.isNaN(ms) ? 0 : ms
}

// Evidence this close in time is a tie when it was timed by the other clock: this page's own test (and a watch failure
// without its own look time) by the browser's, the sync, the server's test and the watch's look by the server's, and
// the two clocks may differ by a minute or two. Evidence on the same clock is compared exactly.
export const HEALTH_TIE_MS = 2 * 60_000

type Clock = 'server' | 'browser'

const SEVERITY: Record<InstanceHealth['tono'], number> = { error: 2, aviso: 1, ok: 0, neutro: 0 }

// The last library sync of a folder is a scan.
export const lastSyncLabel = (type: string) => (type === 'carpeta' ? t('Último escaneo') : t('Última sincronización'))

/**
 * How an instance is, without claiming more than is known. Disabled comes first; otherwise the newest evidence wins
 * among the health watch (`instancias_caidas`), its last library sync (`last_sync`) and its last connection test (the
 * server's `last_test_*`, or one run from this page). A failed sync turns a passed test red only when it came later, and
 * a test that passed after a failed sync turns it green again. Evidence timed by the other clock within `HEALTH_TIE_MS`
 * of the newest is a tie, which the worse outcome wins (a failure over a warning over a pass). With none of them it doesn't say it responds.
 */
export function instanceHealth(inst: InstanceSafeResponse, caidas: CaidaDeInstancia[], inputs: HealthInputs = {}): InstanceHealth {
  if (!inst.enabled) return { tono: 'neutro', etiqueta: t('Desactivada') }
  const evidence: { at: number; clock: Clock; health: InstanceHealth }[] = []
  const { pageTest } = inputs
  if (pageTest) {
    evidence.push({ at: pageTest.at, clock: 'browser', health: pageTest.ok
      ? { tono: 'ok', etiqueta: t('Prueba correcta'), source: 'test' }
      : { tono: 'error', etiqueta: t('Prueba fallida'), source: 'test', detalle: { titulo: t('Última prueba'), valor: pageTest.text } } })
  }
  const down = caidas.find(c => c.id === inst.id)
  if (down) {
    // The watch's own look time, so a test or sync that passed after it wins however often the page re-reads the watch.
    const lookedAt = timeOf(down.checked_at)
    evidence.push({ at: lookedAt || (inputs.watchAt ?? Date.now()), clock: lookedAt ? 'server' : 'browser', health: {
      tono: 'error', etiqueta: t('No responde'), source: 'watch',
      detalle: { titulo: t('Vigilancia'), valor: t('No respondió en su última comprobación.') },
    } })
  }
  const sync = inst.last_sync
  if (sync) {
    const health: InstanceHealth = !sync.error
      ? { tono: 'ok', etiqueta: t('Sincronizada'), source: 'sync' }
      : { tono: sync.partial ? 'aviso' : 'error', source: 'sync',
          etiqueta: sync.partial ? t('Sincronizada con errores') : t('Error al sincronizar'),
          detalle: { titulo: lastSyncLabel(inst.type), valor: sync.error } }
    evidence.push({ at: timeOf(sync.at), clock: 'server', health })
  }
  const test = inst.last_test_status
  if (test) {
    const reason = test.replace(/^error:\s*/i, '')
    evidence.push({ at: timeOf(inst.last_test_at), clock: 'server', health: test === 'ok'
      ? { tono: 'ok', etiqueta: t('Prueba correcta'), source: 'test' }
      : { tono: 'error', etiqueta: t('Prueba fallida'), source: 'test', detalle: { titulo: t('Última prueba'), valor: reason || t('error desconocido') } } })
  }
  if (evidence.length === 0) return { tono: 'neutro', etiqueta: t('Sin probar') }
  // Each clock keeps only its newest evidence (a later result on the same clock replaced the earlier ones). Among what
  // is left, what ties with the newest (within HEALTH_TIE_MS across clocks) competes: the worst outcome wins, then the
  // newest, then the first listed (this page's own test, then the watch).
  const latest = evidence.filter(e => !evidence.some(o => o.clock === e.clock && o.at > e.at))
  const newestAt = Math.max(...latest.map(e => e.at))
  const tied = latest.filter(e => newestAt - e.at <= HEALTH_TIE_MS)
  const pick = tied.reduce((best, e) => {
    const bySeverity = SEVERITY[e.health.tono] - SEVERITY[best.health.tono]
    return bySeverity > 0 || (bySeverity === 0 && e.at > best.at) ? e : best
  })
  return pick.health
}

// How many titles an instance brings to the library, with the right noun: films, series, or titles for a folder.
export function itemCountLabel(type: string, n: number): string {
  if (type === 'radarr') return n === 1 ? t('1 película') : t('{n} películas', { n })
  if (type === 'sonarr') return n === 1 ? t('1 serie') : t('{n} series', { n })
  return n === 1 ? t('1 título') : t('{n} títulos', { n })
}

// What a sync brought, one whole message per case: «12 importados, 1 no disponible», or «12 importados» when nothing
// was missing.
export function syncCountsLabel(imported: number, missing: number): string {
  if (missing === 0) return imported === 1 ? t('1 importado') : t('{n} importados', { n: imported })
  if (imported === 1) {
    return missing === 1 ? t('1 importado, 1 no disponible') : t('1 importado, {missing} no disponibles', { missing })
  }
  return missing === 1
    ? t('{imported} importados, 1 no disponible', { imported })
    : t('{imported} importados, {missing} no disponibles', { imported, missing })
}
