/**
 * La lógica del Panel: cómo se reparten las recomendaciones, qué va en cada carril y qué dice cada línea.
 * El servidor ya da cada lista en su orden (las peticiones por recompensa); aquí solo se reparte y se redacta.
 */
import type { AporteRecomendacion, DashboardRecommendationItem } from '../api/dashboard'
import type { DashboardSummaryResponse, UploadJob } from '../types/api'
import { estadoCastellano } from './castellano'
import { formatBytes, formatItemType, parseServerDate, timeAgo } from './format'
import { locale, t } from '../i18n'

const REC_GRUPO_PETICION = 1
const REC_GRUPO_UNICO = 2
const REC_GRUPO_FALTANTE = 3
const REC_GRUPO_MEJORA = 4

/** Una subida fallida deja de avisar pasado este tiempo (o antes, si se reintenta o se borra). */
export const FALLIDA_VIGENTE_MS = 3 * 24 * 3600 * 1000
/** Cuántas subidas fallidas se listan; el resto es «y N más». */
export const FALLIDAS_MAX = 3
// A reason reads whole (it wraps in its row and only two notices are on view); this only keeps a runaway first line, a
// whole traceback, from filling the band.
const MOTIVO_MAX = 240

export interface RecomendacionesRepartidas {
  /** Grupo 1: las peticiones de eMuwarez con una coincidencia compatible, por recompensa. */
  peticiones: DashboardRecommendationItem[]
  /** Grupo 2: contenido único que se puede subir sin que lo pida nadie. */
  unicos: DashboardRecommendationItem[]
  /** Grupo 3: lo que falta y se podría pedir a eMuwarez. */
  faltantes: DashboardRecommendationItem[]
  /** Grupo 4: lo que ya está en eMuwarez pero tu copia aporta algo («Mejoras posibles»). */
  mejoras: DashboardRecommendationItem[]
}

export function repartirRecomendaciones(items: DashboardRecommendationItem[]): RecomendacionesRepartidas {
  const grupo = (g: number) => items.filter(i => i.rec_group === g)
  return {
    peticiones: grupo(REC_GRUPO_PETICION), unicos: grupo(REC_GRUPO_UNICO), faltantes: grupo(REC_GRUPO_FALTANTE),
    mejoras: grupo(REC_GRUPO_MEJORA),
  }
}

/** «Resolución 2160p», «Códec HEVC (−1,2 GB)», «Castellano»: lo que tu copia aporta, dicho en una frase corta. */
export function textoDeAporte(a: AporteRecomendacion): string {
  switch (a.dim) {
    case 'resolucion': return t('Resolución {detail}', { detail: a.detail })
    case 'source': return t('Source {detail}', { detail: a.detail })
    case 'codec': return t('Códec {detail}', { detail: a.detail })
    case 'idioma': return t('Castellano')
    default: return a.detail
  }
}

/** «Película · 1080p WEB-DL · castellano · 6,0 GB»: lo que se sabe, sin rayas donde no se sabe. */
export function lineaDeEspecificaciones(item: DashboardRecommendationItem): string {
  const castellano = {
    ambos: t('castellano'), audio: t('castellano (audio)'), subs: t('español (subs)'), no: '', desconocido: '',
  }[estadoCastellano(item)]
  return [
    formatItemType(item.item_type),
    [item.resolution, item.source].filter(Boolean).join(' '),
    castellano,
    item.size_bytes ? formatBytes(item.size_bytes) : '',
  ].filter(Boolean).join(' · ')
}

/** Las subidas vivas, la que trabaja primero y luego la cola en su orden. */
export function ordenarEnCurso(vivas: UploadJob[]): UploadJob[] {
  const trabajando = (j: UploadJob) => (j.status === 'queued' ? 1 : 0)
  return [...vivas].sort((a, b) =>
    trabajando(a) - trabajando(b) || (a.queue_position ?? 0) - (b.queue_position ?? 0))
}

/** Las subidas que fallaron hace poco y nadie ha reintentado, la más reciente primero. */
export function fallidasRecientes(todas: UploadJob[], excluir: Set<number>, ahora = Date.now()): UploadJob[] {
  const reintentadas = new Set(todas.map(j => j.retry_of_job_id))
  const cuando = (j: UploadJob) => j.finished_at ?? j.updated_at ?? j.created_at ?? ''
  return todas
    .filter(j => j.id != null && j.status === 'failed' && !excluir.has(j.id) && !reintentadas.has(j.id)
      && ahora - parseServerDate(cuando(j)).getTime() < FALLIDA_VIGENTE_MS)
    .sort((a, b) => cuando(b).localeCompare(cuando(a)))
}

export type InstanciaCaida = NonNullable<DashboardSummaryResponse['instancias_caidas']>[number]

export type AvisoHoy =
  | { tipo: 'disco'; clave: string; titulo: string; detalle: string }
  /** `ajustes`: the section of Configuración where its key is. */
  | { tipo: 'servicio'; clave: string; titulo: string; detalle: string; ajustes: string }
  | { tipo: 'instancia'; clave: string; titulo: string; detalle: string }
  | { tipo: 'subida'; clave: string; titulo: string; detalle: string; jobId: number }
  | { tipo: 'version'; clave: string; titulo: string; detalle: string | null }
  | { tipo: 'mas'; clave: string; titulo: string; detalle: null }

// «hace 26 h» en vez de «hace 1 día» hasta los tres días: con una instancia apagada, un día más o menos importa.
function hace(iso: string): string {
  const horas = (Date.now() - parseServerDate(iso).getTime()) / 3_600_000
  return horas >= 24 && horas < 72 ? t('hace {n} h', { n: Math.floor(horas) }) : timeAgo(iso)
}

const primeraLinea = (texto: string) => {
  const linea = texto.split('\n').find(l => l.trim())?.trim() ?? ''
  return linea.length > MOTIVO_MAX ? `${linea.slice(0, MOTIVO_MAX - 1)}…` : linea
}

/** «Necesita atención»: el disco de la configuración casi lleno (la base de datos deja de escribir), un tracker o TMDb
 *  con error, instancias caídas, subidas fallidas (con «y N más» si no caben) y una versión nueva, en ese orden. Solo
 *  salud. */
export function avisosDeAtencion(
  { servicios, instancias, fallidas, versionNueva, novedadesNueva = [], pocoEspacio }:
  { pocoEspacio?: DashboardSummaryResponse['config_low_space']; servicios: { nombre: string; error: string; ajustes: string }[]; instancias: InstanciaCaida[]; fallidas: UploadJob[]; versionNueva: string | null;
    /** Los títulos de lo que trae esa versión: van en el aviso. */ novedadesNueva?: string[] },
): AvisoHoy[] {
  const avisos: AvisoHoy[] = [
    ...(pocoEspacio ? [{
      tipo: 'disco' as const, clave: 'disco', titulo: t('Queda poco espacio para la configuración y la base de datos'),
      detalle: t('{free} libres en {path}. Libera espacio: sin él fallan las sincronizaciones, las subidas y las copias de seguridad.', {
        free: pocoEspacio.free_bytes ? formatBytes(pocoEspacio.free_bytes) : '0 B', path: pocoEspacio.path,
      }),
    }] : []),
    ...servicios.map((s): AvisoHoy => ({
      tipo: 'servicio', clave: `servicio-${s.nombre}`, titulo: t('{name} da error', { name: s.nombre }), detalle: primeraLinea(s.error),
      ajustes: s.ajustes,
    })),
    ...instancias.map((i): AvisoHoy => ({
      tipo: 'instancia', clave: `instancia-${i.id}`,
      titulo: t('{name} no responde', { name: i.nombre }),
      detalle: t('{estado} · se sincroniza sola al volver', {
        estado: i.ultima_sincronizacion ? t('Biblioteca de {time}', { time: hace(i.ultima_sincronizacion) }) : t('Biblioteca sin sincronizar'),
      }),
    })),
  ]
  for (const j of fallidas.slice(0, FALLIDAS_MAX)) {
    avisos.push({
      tipo: 'subida', clave: `subida-${j.id}`, jobId: j.id!,
      titulo: j.tracker && j.tracker !== 'emu'
        ? t('Subida fallida a {tracker} · {title}', { tracker: j.tracker_nombre ?? '', title: j.title ?? `#${j.id}` })
        : t('Subida fallida · {title}', { title: j.title ?? `#${j.id}` }),
      detalle: primeraLinea(j.error_message ?? '') || t('Sin motivo guardado'),
    })
  }
  if (fallidas.length > FALLIDAS_MAX) {
    const resto = fallidas.length - FALLIDAS_MAX
    avisos.push({ tipo: 'mas', clave: 'mas', titulo: resto === 1 ? t('y {n} subida fallida más', { n: resto }) : t('y {n} subidas fallidas más', { n: resto }), detalle: null })
  }
  if (versionNueva) {
    avisos.push({ tipo: 'version', clave: 'version', titulo: t('Versión nueva {version} publicada', { version: versionNueva }),
      detalle: novedadesNueva.length ? t('Trae: {novedades}', { novedades: novedadesNueva.join(' · ') }) : null })
  }
  return avisos
}

const hora = (d: Date) => d.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' })

/** «Última sincronización hace 12 min · próxima a las 11:25». */
export function lineaSincronizacion(ultima: string | null, proxima: string | null, ahora = new Date()): string {
  const partes = [ultima ? t('Última sincronización {time}', { time: timeAgo(ultima) }) : t('Aún no se ha sincronizado')]
  if (proxima) {
    const cuando = parseServerDate(proxima)
    const manana = new Date(ahora.getFullYear(), ahora.getMonth(), ahora.getDate() + 1)
    if (cuando <= ahora) partes.push(t('próxima en breve'))
    else if (cuando.toDateString() === ahora.toDateString()) partes.push(t('próxima a las {time}', { time: hora(cuando) }))
    else if (cuando.toDateString() === manana.toDateString()) partes.push(t('próxima mañana a las {time}', { time: hora(cuando) }))
    else partes.push(t('próxima el {date} a las {time}', {
      date: cuando.toLocaleDateString(locale(), { day: '2-digit', month: '2-digit' }), time: hora(cuando),
    }))
  }
  return partes.join(' · ')
}

/**
 * A row's title in three parts, so that only the name gives way when the line is short: «Stranger Things», then
 * «(2016) - Temporada 2» / «(2008) - S02E03», which says which one it is and is never cut, then an episode's own name
 * («- Bit by a Dead Bee»), which goes first. A title without a «(year)» keeps a « - Temporada N» / « - SxxEyy» tail; otherwise it is all name. Spaces stay in the text (the
 * link's name is the whole title); side by side the parts are flex items and CSS puts the gap back.
 */
export function titleParts(title: string): { name: string; year: string; tail: string; rest: string } {
  const m = title.match(/^(.*?)\s*(\(\d{4}\))(.*)$/)
  if (!m) {
    // No year (a series Sonarr gave none): « - Temporada 2» / « - S02E03» still stays whole.
    const bare = title.match(/^(.+?)(\s+-\s+(?:Temporada\s+\d+|Season\s+\d+|S\d+E\d+))(?:\s+(-\s+.*))?$/i)
    return bare ? { name: bare[1], year: '', tail: bare[2], rest: bare[3] ?? '' } : { name: title, year: '', tail: '', rest: '' }
  }
  const [, name, year, after] = m
  // « - Temporada 2» or « - S02E03»; what follows its next « - » is the episode's name.
  const cut = after.match(/^(\s*-\s*.+?)(?:\s+(-\s+.*))?$/)
  return { name, year, tail: cut ? cut[1] : after, rest: cut?.[2] ?? '' }
}
