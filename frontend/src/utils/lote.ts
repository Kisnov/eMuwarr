/**
 * Un lote: varias subidas encoladas juntas (las tandas del asistente y «Subir por lotes»). Comparten un
 * `lote_id` (lo genera el servidor al encolarlas), y Subidas las agrupa
 * y filtra por él.
 */
import type { ApiClientError } from '../api/client'
import type { DashboardRecommendationItem } from '../api/dashboard'
import type { LibraryItemResponse, RequestItemResponse } from '../types/api'
import { seasonNotReadyReason } from './libraryItem'
import { grupoDePeticion } from './peticiones'
import { getLocalStatusName } from './status'
import { t } from '../i18n'

// Copia de services/batches.py::MAX_BATCH_ITEMS: test_copias_frontend.py vigila que coincidan.
export const MAX_ELEMENTOS_LOTE = 50

// Por qué el servidor no encoló nada de un lote o una tanda: los motivos de su 409, o el mensaje del error.
export function motivosDelRechazo(e: ApiClientError): string[] {
  const detalle = (e.body as { detail?: unknown } | null)?.detail
  return Array.isArray(detalle) && detalle.length ? detalle.map(String) : [e.message]
}

// Lo único que acepta el servidor como `lote_id`: 12 caracteres hexadecimales en minúscula.
export const PATRON_LOTE_ID = /^[0-9a-f]{12}$/

// A batch id made here, for a selection sent in several requests: the same shape as the server's (new_batch_id).
export function nuevoLoteId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(6)), b => b.toString(16).padStart(2, '0')).join('')
}

// Con la que Subidas recoge, al entrar, el lote recién encolado desde «Subir por lotes» (como emuwarez_open_upload).
export const CLAVE_ABRIR_LOTE = 'emuwarez_open_lote'
// Y el aviso para cuando Subidas ya está montada (la campana, al pulsar el aviso de un lote; como emuwarez:open-upload).
export const EVENTO_ABRIR_LOTE = 'emuwarez:open-lote'

// ── Cómo avisa un lote (Ajustes → Notificaciones) ──────────────────────────────────────────────────────────────

/**
 * Las subidas de un lote avisan una a una (como una suelta) o el lote entero una sola vez al terminar, con el
 * resumen (`upload_batch_done`). Copia de services/ajustes_registro.py::MODOS_AVISO_LOTE: test_copias_frontend.py
 * vigila que coincidan.
 */
export type ModoAvisoLote = 'por_subida' | 'por_lote'

export const MODO_AVISO_LOTE_POR_DEFECTO: ModoAvisoLote = 'por_subida'

/** Lo que ofrece el desplegable de Ajustes → Notificaciones, en este orden. */
export const MODOS_AVISO_LOTE: { value: ModoAvisoLote; label: string }[] = [
  { value: 'por_subida', label: t('Una por subida') },
  { value: 'por_lote', label: t('Una por lote') },
]

// El tipo de notificación del aviso del lote (services/notification_center.py::EVENT_TYPES) y los que sustituye.
export const EVENTO_LOTE_TERMINADO = 'upload_batch_done'
const EVENTOS_DE_SUBIDA = ['upload_completed', 'upload_failed']

/**
 * Los eventos de un canal al pasar a «Una por lote»: si el canal avisaba de las subidas, también del lote. Un canal
 * que ya guardó su selección antes de existir el aviso del lote no lo tiene marcado, y sin esto pasar a «Una por
 * lote» lo dejaba sin ningún aviso de las subidas de un lote.
 */
export function conAvisoDeLote(eventos: readonly string[]): string[] {
  if (eventos.includes(EVENTO_LOTE_TERMINADO) || !EVENTOS_DE_SUBIDA.some(e => eventos.includes(e))) return [...eventos]
  return [...eventos, EVENTO_LOTE_TERMINADO]
}

/**
 * El `lote_id` de una notificación del lote: el servidor lo guarda como número en `entity_id` (los 12 hexadecimales
 * son 48 bits, que un número de JavaScript guarda sin perder nada). null si no lo es.
 */
export function loteDeNotificacion(entityId: number | null | undefined): string | null {
  if (entityId == null || !Number.isSafeInteger(entityId) || entityId < 0) return null
  const lote = entityId.toString(16).padStart(12, '0')
  return PATRON_LOTE_ID.test(lote) ? lote : null
}

// ── «Subir por lotes» desde Biblioteca ──────────────────────────────────────────────────────────────────────────

/**
 * Lo que se puede marcar en Biblioteca para un lote: películas, series (se expanden a sus temporadas) y temporadas
 * (como pack). Un capítulo no: desde Biblioteca solo se suben packs, y el que quiera uno suelto lo sube suelto.
 */
export function seleccionableEnLote(item: LibraryItemResponse): boolean {
  return item.item_type === 'movie' || item.item_type === 'series' || item.item_type === 'season'
}

// Una fila de carpeta manual sin ficha de TMDb confirmada (a cualquier nivel): ni se marca ni se sube.
export const RAZON_POR_IDENTIFICAR = t('Identifica la ficha en TMDb antes de subirla.')

/**
 * Por qué un elemento no puede entrar en un lote, o null si puede. Una temporada, si no se puede subir como pack
 * (la regla de `seasonNotReadyReason`). Una película o un capítulo, la regla de `episodeNotReadyReason`
 * (utils/libraryItem.ts: en disco y con castellano), pero con su propio texto, que aquel habla de «el capítulo».
 * Una serie no entra tal cual: se cambia por sus temporadas. Nada por identificar entra. `admiten`: como en aquellos,
 * los trackers con clave que lo admiten (/upload/elegibilidad); sin él, la regla de eMuwarez.
 */
export function razonNoSubible(item: LibraryItemResponse, admiten?: readonly string[]): string | null {
  if (item.por_identificar) return RAZON_POR_IDENTIFICAR
  if (item.item_type === 'series') return t('Una serie se sube por temporadas.')
  if (item.item_type === 'season') return seasonNotReadyReason(item, admiten)
  const esCapitulo = item.item_type === 'episode'
  if (item.item_type !== 'movie' && !esCapitulo) return t('Esto no se sube por lotes.')
  if (item.local_status !== 'Disponible' && item.local_status !== 'Subido') {
    const estado = item.local_status || t('sin estado')
    // «No la tienes en disco» solo es verdad con Faltante: una que está «Subiendo» sí está en disco.
    if (item.local_status === 'Faltante') {
      return esCapitulo ? t('El capítulo está «Faltante»: no lo tienes en disco.') : t('La película está «Faltante»: no la tienes en disco.')
    }
    return esCapitulo
      ? t('El capítulo está «{status}»: ahora no se puede subir.', { status: getLocalStatusName(estado) })
      : t('La película está «{status}»: ahora no se puede subir.', { status: getLocalStatusName(estado) })
  }
  if (admiten) return admiten.length ? null : t('Ningún tracker con clave admite sus idiomas.')
  if (item.has_spanish_ok == null) return t('No se han podido leer sus pistas: no se puede confirmar que tenga castellano.')
  if (item.has_spanish_ok !== 1) return t('No tiene castellano ni en el audio ni en los subtítulos.')
  return null
}

// Para no mirar los idiomas: «lo admite alguno».
const ALGUNO = ['alguno']

/**
 * Por qué una casilla de Biblioteca no se puede marcar, o null si se puede: lo que `razonNoSubible` ya dice, salvo la
 * serie, que sí se marca (se cambia por sus temporadas, y las que no se pueden subir las dice el primer paso del lote)
 * si no está por identificar. Con `variosTrackers` (más de uno con clave) tampoco mira los idiomas: lo que admite
 * cada uno lo dice el primer paso.
 */
export function razonNoMarcable(item: LibraryItemResponse, variosTrackers = false): string | null {
  return item.item_type === 'series' && !item.por_identificar ? null : razonNoSubible(item, variosTrackers ? ALGUNO : undefined)
}

/**
 * Lo que entra en «Subir por lotes»: el elemento de Biblioteca y, desde el Panel, la petición que cubre y su alcance
 * (como la preselección del asistente: `season` y, si la petición es de un capítulo, `episode`) y su tracker, al que
 * el lote propone subirlo. Desde Biblioteca solo va `item`.
 */
export interface EntradaLote {
  item: LibraryItemResponse
  requestId?: number
  tracker?: string
  alcance?: { season?: number | null; episode?: number | null }
}

export interface EntradasExpandidas {
  elementos: LibraryItemResponse[]
  // Las peticiones que cubre cada elemento, sin repetir y en el orden en que llegaron (la primera, la que se enlaza
  // si no se elige otra). Sin entrada, ninguna.
  peticiones: Map<number, number[]>
  // Una petición cuya temporada o capítulo no está en la biblioteca.
  avisos: string[]
}

/**
 * Lo marcado, con cada serie cambiada por sus temporadas (en orden de temporada; con `alcance.season`, solo esa) y
 * en el orden en que se marcó. Lo que llega dos veces (una temporada marcada sola y por su serie, o dos peticiones
 * sobre la misma fila) sale una vez, en el primer sitio donde aparece, y junta sus peticiones. Una serie de la que
 * no se cargaron las temporadas (no está en `temporadasDe`) no aporta nada. El tipo que cuenta es el de la fila real
 * (`item`): una petición de capítulo cuya fila resultó ser la temporada o la serie (el capítulo no está) no entra.
 */
export function expandirEntradas(
  entradas: readonly EntradaLote[],
  temporadasDe: ReadonlyMap<number, readonly LibraryItemResponse[]>,
): EntradasExpandidas {
  const vistos = new Set<number>()
  const elementos: LibraryItemResponse[] = []
  const peticiones = new Map<number, number[]>()
  const avisos: string[] = []
  const poner = (item: LibraryItemResponse, requestId: number | undefined) => {
    if (!vistos.has(item.id)) {
      vistos.add(item.id)
      elementos.push(item)
    }
    if (requestId == null) return
    const suyas = peticiones.get(item.id) ?? []
    if (!suyas.includes(requestId)) peticiones.set(item.id, [...suyas, requestId])
  }
  for (const { item, requestId, alcance } of entradas) {
    const season = alcance?.season ?? null
    const episode = alcance?.episode ?? null
    if (episode != null && item.item_type !== 'episode') {
      const codigo = `S${String(season ?? 0).padStart(2, '0')}E${String(episode).padStart(2, '0')}`
      avisos.push(t('«{title}»: la petición es del capítulo {code}, que no está en la biblioteca.', { title: item.title, code: codigo }))
      continue
    }
    if (item.item_type !== 'series') { poner(item, requestId); continue }
    const cargadas = temporadasDe.get(item.id)
    const temporadas = [...(cargadas ?? [])]
      .filter(x => season == null || x.season_number === season)
      .sort((a, b) => (a.season_number ?? Number.MAX_SAFE_INTEGER) - (b.season_number ?? Number.MAX_SAFE_INTEGER))
    if (cargadas && cargadas.length > 0 && season != null && temporadas.length === 0) {
      avisos.push(t('«{title}»: la temporada {n} no está en la biblioteca.', { title: item.title, n: season }))
    }
    for (const temporada of temporadas) poner(temporada, requestId)
  }
  // Dos peticiones sobre lo mismo que falta darían el mismo aviso dos veces.
  return { elementos, peticiones, avisos: [...new Set(avisos)] }
}

/**
 * Los ids de las filas cuyo nombre final de torrent sale más de una vez en el lote. Dos copias con el mismo nombre
 * irían a la misma carpeta de Uploadrr y la segunda fallaría, así que se marcan las dos. Sin nombre no cuenta.
 */
export function nombresRepetidos(filas: readonly { id: number; nombre: string | null | undefined }[]): Set<number> {
  const porNombre = new Map<string, number[]>()
  for (const { id, nombre } of filas) {
    const clave = nombre?.trim()
    if (!clave) continue
    porNombre.set(clave, [...(porNombre.get(clave) ?? []), id])
  }
  return new Set([...porNombre.values()].filter(ids => ids.length > 1).flat())
}

// ── «Subir seleccionadas» desde «Listo para subir» del Panel ────────────────────────────────────────────────────

/**
 * La clave de una fila del Panel en la selección: la petición (o `u`, sin petición) y la fila que se subiría. Dos
 * peticiones sobre el mismo elemento son dos filas (el grupo 1 hace una por petición); el modal las junta.
 */
export function claveDelPanel(fila: DashboardRecommendationItem): string {
  return `${fila.rec_request_id ?? 'u'}-${fila.library_target_id ?? fila.id}`
}

/**
 * Lo que entra en el lote por una fila del Panel, como abre el asistente su «Subir»: `item` es la fila real de la
 * biblioteca (`getLibraryItem(library_target_id ?? id)`), y una petición lleva su id y su alcance (la temporada y,
 * si la petición es de un capítulo, el capítulo). Una idea sin petición entra sola.
 */
export function entradaDelPanel(fila: DashboardRecommendationItem, item: LibraryItemResponse): EntradaLote {
  return entradaConPeticion(
    item, fila.rec_request_id, fila.season_number, fila.item_type === 'episode' ? fila.episode_number : null,
    fila.rec_request_tracker)
}

/**
 * Lo que entra en el lote por una petición (del Panel o de Peticiones): la fila real y, si hay petición, su id y su
 * alcance (`episode` solo si la petición es de un capítulo). Sin petición, el elemento solo.
 */
function entradaConPeticion(
  item: LibraryItemResponse, requestId: number | null | undefined,
  season: number | null | undefined, episode: number | null | undefined, tracker: string | null | undefined,
): EntradaLote {
  if (requestId == null) return { item }
  return { item, requestId, alcance: { season: season ?? null, episode: episode ?? null }, ...(tracker ? { tracker } : {}) }
}

// ── «Subir seleccionadas» desde Peticiones ──────────────────────────────────────────────────────────────────────

/**
 * Si una petición de la lista de Peticiones se puede marcar para el lote: las mismas que salen en «Listo para subir»
 * del Panel (`get_dashboard_recommendations`, grupo 1): su mejor coincidencia es «Compatible», cruza con una fila de
 * la biblioteca y está en el grupo «Lista para subir» (su preparación lo dice o, sin preparación, la compatibilidad).
 * Fuera quedan, entre otras, la temporada a la que le faltan capítulos, la que aún se descarga y la que ya has subido.
 */
export function peticionSeleccionableEnLote(
  peticion: Pick<RequestItemResponse, 'compatibility_status' | 'library_item_id' | 'readiness_status'>,
): boolean {
  return peticion.compatibility_status === 'Compatible'
    && peticion.library_item_id != null
    && grupoDePeticion(peticion) === 'lista'
}

/**
 * Lo que entra en el lote por una petición de Peticiones, como abre el asistente su «Subir a eMuwarez»: `item` es la
 * fila a la que se refiere (`match.library_target_id`: la temporada o el capítulo pedidos, no la serie que cruzó), con
 * la petición y su alcance (la temporada y, si la petición es de un capítulo, el capítulo).
 */
export function entradaDePeticion(
  peticion: Pick<RequestItemResponse, 'id' | 'req_scope' | 'req_season' | 'req_episode' | 'tracker'>,
  item: LibraryItemResponse,
): EntradaLote {
  return entradaConPeticion(
    item, peticion.id, peticion.req_season, peticion.req_scope === 'episode' ? peticion.req_episode : null,
    peticion.tracker)
}

/**
 * «Subir seleccionadas» from recommendation rows (the Panel and Ideas): each row's real library item, as its «Subir»
 * opens it, turned into batch entries. If what is ticked changes while the items load, it prepares again with what is
 * ticked now (items already asked for aren't asked again). `stillHere` false (the section was left) gives null.
 * Rows whose item no longer exists come back by name in `lost`; the rest go on.
 */
export async function prepareRecommendationBatch(
  current: () => ReadonlyMap<string, DashboardRecommendationItem>,
  getItem: (id: number) => Promise<LibraryItemResponse>,
  stillHere: () => boolean,
): Promise<{ entries: EntradaLote[]; lost: string[] } | null> {
  const items = new Map<number, Promise<LibraryItemResponse>>()
  const itemOf = (id: number) => {
    if (!items.has(id)) items.set(id, getItem(id))
    return items.get(id)!
  }
  let ticked = current()
  let rows: DashboardRecommendationItem[]
  let results: PromiseSettledResult<LibraryItemResponse>[]
  for (;;) {
    rows = [...ticked.values()]
    results = await Promise.allSettled(rows.map(f => itemOf(f.library_target_id ?? f.id)))
    if (!stillHere()) return null
    const now = current()
    if (now === ticked) break
    ticked = now
  }
  const entries: EntradaLote[] = []
  const lost: string[] = []
  results.forEach((r, i) => {
    if (r.status === 'fulfilled') entries.push(entradaDelPanel(rows[i], r.value))
    else lost.push(t('«{name}»', { name: rows[i].content_name }))
  })
  return { entries, lost }
}

/** The sentence for rows of a batch whose content is gone from the library (see prepareRecommendationBatch). */
export function lostRowsMessage(lost: string[]): string {
  return lost.length === 1
    ? t('No se pudo abrir {name}: puede que ya no esté en la biblioteca tras la última sincronización.', { name: lost[0] })
    : t('No se pudieron abrir {names}: puede que ya no estén en la biblioteca tras la última sincronización.', { names: lost.join(', ') })
}
