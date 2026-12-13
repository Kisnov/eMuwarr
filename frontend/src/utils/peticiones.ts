import type { RequestItemResponse } from '../types/api'
import { t } from '../i18n'

// El título de una petición en una lista: el mismo en Peticiones y en el carril
// «Peticiones listas para subir» del Panel.
//
// The raw eMuwarez title is whatever the requester typed there — for a
// season/episode-scoped request it doesn't reliably say WHICH one, so the
// suffix is appended here, same format as the one this app itself builds
// when creating a petición (RequestFormModal): " - Temporada X" / " - SxxExx".
// When the title already ends in it (the requester spelled it out on
// eMuwarez's own site), that ending is split off and used instead.
// The year (when matched to a library item) is inserted right after `base`,
// before the " - Temporada X"/" - SxxEyy" suffix — same "Serie (Año) - …"
// convention as every other table/dedicated page (see DetailTitleText,
// which the callers wrap this in for the muted-gray styling).
type TitledRequest = Pick<RequestItemResponse, 'title' | 'library_year' | 'req_scope' | 'req_season' | 'req_episode'>

// A season or episode the requester wrote at the end of the title, with the dash or colon before it.
const TRAILING_SEASON = /^(.*?)\s*[-–:]?\s*(temporada\s*\d+)\s*$/i
const TRAILING_EPISODE = /^(.*?)\s*[-–:]?\s*(S\d{1,2}E\d{1,3})\s*$/i

/** The two parts of `requestDisplayTitle`: the name with its year, and the season or episode it asks for (null when
 *  it asks for the whole thing). When the requester already wrote that season or episode at the end of the title, it
 *  moves to the second part too, so the list never repeats it nor leaves it on the name's line. */
export function requestTitleParts(item: TitledRequest): { name: string; scope: string | null } {
  let base = item.title || ''
  let scope: string | null = null
  const ownSuffix = item.req_scope === 'season' ? TRAILING_SEASON : item.req_scope === 'episode' ? TRAILING_EPISODE : null
  const written = ownSuffix ? ownSuffix.exec(base) : null
  if (written && written[1].trim()) {
    base = written[1]
    scope = written[2]  // the requester's own words, kept as written
  } else if (!written && item.req_scope === 'season' && item.req_season != null) {
    scope = t('Temporada {n}', { n: item.req_season })
  } else if (!written && item.req_scope === 'episode' && item.req_season != null && item.req_episode != null) {
    scope = `S${String(item.req_season).padStart(2, '0')}E${String(item.req_episode).padStart(2, '0')}`
  }
  return { name: `${base}${item.library_year ? ` (${item.library_year})` : ''}`, scope }
}

export function requestDisplayTitle(item: TitledRequest): string {
  const { name, scope } = requestTitleParts(item)
  return scope ? `${name} - ${scope}` : name
}

// Los grupos de la lista de Peticiones: lo que se puede hacer con cada una.
export type GrupoPeticion = 'lista' | 'parcial' | 'sin_copia' | 'cerrada'

export const GRUPOS_PETICION: { id: GrupoPeticion; titulo: string; ayuda: string }[] = [
  { id: 'lista', titulo: t('Lista para subir'), ayuda: t('Tienes el contenido y cumple lo pedido') },
  { id: 'parcial', titulo: t('Parcial'), ayuda: t('Tienes algo, pero no del todo como lo piden') },
  { id: 'sin_copia', titulo: t('No la tienes'), ayuda: t('Sin copia en tu biblioteca') },
  { id: 'cerrada', titulo: t('Cerradas'), ayuda: t('Reclamada por otro, ya llena o ya subida') },
]

// request_readiness.status (services/request_readiness.py) → grupo.
const GRUPO_POR_PREPARACION: Record<string, GrupoPeticion> = {
  ready_to_upload: 'lista',
  preflight_needed: 'lista',
  needs_nomenclature: 'lista',
  partially_available: 'parcial',
  spec_mismatch: 'parcial',
  no_castellano: 'parcial',
  excluded_group: 'parcial',
  not_allowed: 'parcial',
  downloading: 'parcial',
  pending_import: 'parcial',
  import_error: 'parcial',
  no_local_match: 'sin_copia',
  file_missing: 'sin_copia',
  claimed: 'cerrada',
  claimed_unknown: 'cerrada',
  pending_approval: 'cerrada',
  filled: 'cerrada',
  already_exists: 'cerrada',
  uploaded: 'cerrada',
  uploading: 'cerrada',
}

// Sin preparación guardada todavía, decide la compatibilidad que enseña la columna.
const GRUPO_POR_COMPATIBILIDAD: Record<string, GrupoPeticion> = {
  Compatible: 'lista',
  Parcial: 'parcial',
  Reclamado: 'cerrada',
  Pendiente: 'cerrada',
  Llena: 'cerrada',
}

export function grupoDePeticion(item: Pick<RequestItemResponse, 'readiness_status' | 'compatibility_status'>): GrupoPeticion {
  const porPreparacion = item.readiness_status ? GRUPO_POR_PREPARACION[item.readiness_status] : undefined
  return porPreparacion ?? GRUPO_POR_COMPATIBILIDAD[item.compatibility_status ?? ''] ?? 'sin_copia'
}

// La que más paga primero, las que no dicen puntos al final y, a igual recompensa, la más nueva (como `points_desc` del servidor).
function porRecompensa(a: Pick<RequestItemResponse, 'id' | 'points' | 'created_at'>, b: Pick<RequestItemResponse, 'id' | 'points' | 'created_at'>): number {
  if ((a.points == null) !== (b.points == null)) return a.points == null ? 1 : -1
  if (a.points !== b.points) return (b.points ?? 0) - (a.points ?? 0)
  const ca = a.created_at ?? '', cb = b.created_at ?? ''
  if (ca !== cb) return ca < cb ? 1 : -1
  return b.id - a.id
}

type ParaAgrupar = Pick<RequestItemResponse, 'id' | 'points' | 'created_at' | 'readiness_status' | 'compatibility_status'>

// Los grupos que tienen algo, en el orden de GRUPOS_PETICION y cada uno por recompensa.
export function agruparPeticiones<T extends ParaAgrupar>(items: T[]): { id: GrupoPeticion; titulo: string; ayuda: string; items: T[] }[] {
  return GRUPOS_PETICION
    .map(g => ({ ...g, items: items.filter(i => grupoDePeticion(i) === g.id).sort(porRecompensa) }))
    .filter(g => g.items.length > 0)
}

// La lista de Peticiones cuando se virtualiza (FilasVirtuales): la cabecera de cada grupo es un elemento más, seguida
// de sus peticiones si no está plegado. Las cabeceras llevan una clave negativa (no choca con ningún id) y se pintan
// siempre (`fijas`): así su `position: sticky` sigue valiendo mientras se recorre el grupo y «ir al grupo» las
// encuentra en el DOM aunque estén lejos.
export type ElementoDeLista<T> =
  | { tipo: 'grupo'; grupo: { id: GrupoPeticion; titulo: string; ayuda: string; items: T[] } }
  | { tipo: 'peticion'; item: T }

export const claveDeGrupo = (id: GrupoPeticion): number => -1 - GRUPOS_PETICION.findIndex(g => g.id === id)

export const claveDeElemento = <T extends { id: number }>(e: ElementoDeLista<T>): number =>
  e.tipo === 'grupo' ? claveDeGrupo(e.grupo.id) : e.item.id

export function elementosDeLista<T>(
  grupos: { id: GrupoPeticion; titulo: string; ayuda: string; items: T[] }[], plegados: ReadonlySet<GrupoPeticion>,
): ElementoDeLista<T>[] {
  const r: ElementoDeLista<T>[] = []
  for (const g of grupos) {
    r.push({ tipo: 'grupo', grupo: g })
    if (!plegados.has(g.id)) for (const item of g.items) r.push({ tipo: 'peticion', item })
  }
  return r
}

// Por qué una petición que tienes (o casi) aún no está lista, en pocas palabras para la lista: solo cuando aporta algo
// que el grupo y la compatibilidad no dicen ya («Lista para subir» y «Sin copia» se explican solos). La ficha da el
// texto entero de la preparación. Sin preflight_needed: al subir, el asistente prepara el fichero él solo.
const MOTIVOS_CORTOS: Record<string, string> = {
  needs_nomenclature: t('Falta la nomenclatura'),
  partially_available: t('Incompleta'),
  spec_mismatch: t('No cumple lo pedido'),
  no_castellano: t('Sin castellano'),
  excluded_group: t('Grupo de otro tracker'),
  not_allowed: t('No lo admite el tracker'),
  downloading: t('Descargando'),
  pending_import: t('Sin importar aún'),
  import_error: t('Error al importar'),
  file_missing: t('Falta el archivo'),
}

export function motivoDeLaPreparacion(item: Pick<RequestItemResponse, 'readiness_status'>): string | null {
  return MOTIVOS_CORTOS[item.readiness_status ?? ''] ?? null
}
