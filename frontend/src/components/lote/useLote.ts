// Lo que «Subir por lotes» mira además de las comprobaciones previas. En el paso 1, las temporadas de cada serie
// marcada. En el Resumen, de cada película el nombre del torrent que saldría y los avisos de ese nombre, y de cada
// película o temporada lo que el catálogo local de cada tracker elegido ya tiene de lo mismo (el nombre de un pack lo
// dan sus comprobaciones, `nombre` en runUploadChecks).
import { useEffect, useRef, useState } from 'react'
import { getEmuComparisons, getLibrary, suggestProvider, type NivelDuplicado } from '../../api/library'
import { getNomenclatureFields, previewNomenclatureFields, type NomenclatureFields } from '../../api/nomenclature'
import { fetchSettings } from '../../api/settings'
import { fetchElegibilidad, type ReglasConNombre, type TrackerParaSubir } from '../../api/uploads'
import { t } from '../../i18n'
import type { LibraryItemResponse } from '../../types/api'
import { expandirEntradas, type EntradaLote } from '../../utils/lote'
import { resumirComparaciones } from '../../utils/resumenSubida'
import { PROVIDER_SOURCES } from '../asistente/constantes'

export interface AnalisisElemento {
  // El nombre del torrent que saldría; null si no se pudo generar (y en una temporada, que lo dan sus comprobaciones).
  nombre: string | null
  // Por qué no se puede subir así (nomenclatura bloqueada, o no se pudo calcular): se salta.
  bloqueo: string | null
  // Los avisos del nombre que el asistente deja corregir y el lote no.
  avisos: string[]
  // Una pista de audio sin idioma: el nombre no la incluye. Llega desmarcada.
  sinIdioma: boolean
  // El juego completo de campos con el proveedor sugerido, para que el servidor lo guarde; null si no se sugirió.
  campos: NomenclatureFields | null
  // Lo que irá en el nombre, para compararlo con lo que ya hay; en un pack no hace falta (se compara lo que tienes).
  tuya?: { resolution?: string | null; source?: string | null }
}

// Lo que ya hay en el catálogo local de un tracker, como lo concluye el servidor: el nivel (null: nada con lo que
// comparar), la frase y si ya lo tiene (igual o mejor: se salta para ese).
export interface YaHayEnTracker { nivel: NivelDuplicado | null; texto: string; yaLoTiene: boolean }

const mensaje = (e: unknown, defecto: string) => (e instanceof Error && e.message ? e.message : defecto)

function textoSinConclusion(estado: 'error' | 'sin-catalogo' | 'listo' | 'cargando', tracker: string): string {
  if (estado === 'error') return t('No se pudo consultar el catálogo local.')
  if (estado === 'sin-catalogo') {
    return t('Sin catálogo local de {tracker}: sincronízalo para saber si ya está.', { tracker })
  }
  return t('No hay nada igual en {tracker}.', { tracker })
}

/** Una película, paso a paso. No lanza: lo que falla queda dicho en el resultado. */
export async function analizarPelicula(id: number): Promise<AnalisisElemento> {
  let r: Awaited<ReturnType<typeof getNomenclatureFields>>
  try {
    r = await getNomenclatureFields(id)
  } catch (e) {
    return {
      nombre: null, bloqueo: t('No se pudo calcular el nombre: {error}', { error: mensaje(e, t('error desconocido')) }), avisos: [],
      sinIdioma: false, campos: null,
    }
  }
  if (r.blocked) {
    return {
      nombre: null, bloqueo: r.error || t('La nomenclatura está bloqueada.'), avisos: [], sinIdioma: false,
      campos: null,
    }
  }
  let nombre: string | null = r.torrent_name || null
  let campos: NomenclatureFields | null = null
  const avisos = [r.audio_warning, r.source_mismatch_warning, r.title_warning].filter((a): a is string => !!a)

  // WEB-DL sin proveedor: el que sugiere TMDb, como el asistente. Se manda el juego completo para que el servidor
  // lo guarde igual que «Guardar campos», y el nombre que se enseña es ya el que lo lleva.
  if (PROVIDER_SOURCES.has(r.fields.source || '') && !r.fields.provider) {
    const sugerido = await suggestProvider(id).then(s => s.suggested).catch(() => null)
    if (sugerido) {
      campos = { ...r.fields, provider: sugerido }
      nombre = await previewNomenclatureFields(id, campos, false).then(p => p.torrent_name || nombre).catch(() => nombre)
    } else {
      avisos.push(t('WEB-DL sin proveedor: el nombre irá sin él.'))
    }
  }

  const fields = campos ?? r.fields
  return {
    nombre, bloqueo: null, avisos, sinIdioma: !!r.audio_sin_idioma, campos,
    tuya: { resolution: fields.resolution, source: fields.source },
  }
}

/** Lo que ya hay en `tracker` de lo mismo; `tuya`, lo que irá en el nombre (como el Resumen del asistente). */
async function enTracker(id: number, tuya: AnalisisElemento['tuya'], tracker: TrackerParaSubir): Promise<YaHayEnTracker> {
  const yaHay = resumirComparaciones(await getEmuComparisons([id], tuya, tracker.id).catch(() => null))
  const conclusion = yaHay.estado === 'listo' ? yaHay.conclusion : null
  return {
    nivel: conclusion?.nivel ?? null, texto: conclusion?.texto ?? textoSinConclusion(yaHay.estado, tracker.nombre),
    yaLoTiene: !!conclusion?.ya_lo_tiene,
  }
}

// Una temporada (un pack): su nombre, su bloqueo y su proveedor salen de sus comprobaciones (el plan del pack), y lo
// que hay en cada tracker se compara con lo que tienes, como hace el asistente con una tanda de temporadas.
const TEMPORADA: AnalisisElemento = { nombre: null, bloqueo: null, avisos: [], sinIdioma: false, campos: null }

/**
 * El análisis de cada elemento del lote, de uno en uno (son peticiones locales, pero cada película abre el
 * fichero), mientras `activo`. Lo ya analizado se guarda: volver al paso 1 sin cambiar nada no lo repite.
 */
export function useAnalisisLote({ activo, elementos }: { activo: boolean; elementos: readonly LibraryItemResponse[] }) {
  const [analisis, setAnalisis] = useState<ReadonlyMap<number, AnalisisElemento>>(() => new Map())
  const [analizando, setAnalizando] = useState(false)
  const [intento, setIntento] = useState(0)
  const clave = elementos.map(e => e.id).join(',')

  useEffect(() => {
    if (!activo) return
    const faltan = elementos.filter(e => !analisis.has(e.id))
    if (faltan.length === 0) return
    let vivo = true
    setAnalizando(true)
    const run = async () => {
      for (const e of faltan) {
        const resultado = e.item_type === 'season' ? TEMPORADA : await analizarPelicula(e.id)
        // Una pasada abandonada (otra selección, otro paso) no apunta lo que ya no se mira.
        if (!vivo) return
        setAnalisis(prev => new Map(prev).set(e.id, resultado))
      }
      if (vivo) setAnalizando(false)
    }
    run()
    return () => { vivo = false; setAnalizando(false) }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se relanza al cambiar lo que se mira, no con cada resultado
  }, [activo, clave, intento])

  // Otra selección: el nombre y lo que hay en eMuwarez se vuelven a mirar.
  const olvidar = () => setAnalisis(new Map())
  // «Volver a comprobar»: repite lo que no se pudo calcular (lo bloqueado de verdad también, por si se arregló).
  const repetir = () => {
    setAnalisis(prev => new Map([...prev].filter(([, a]) => !a.bloqueo)))
    setIntento(n => n + 1)
  }

  // Mientras no estén todas, «Subir» no se habilita aunque el efecto aún no haya arrancado.
  const completo = elementos.every(e => analisis.has(e.id))
  return { analisis, analizando: analizando || (activo && !completo), olvidar, repetir }
}

/**
 * Lo que ya hay de cada elemento analizado (sin bloqueo) en el catálogo local de cada tracker de `trackers`, por
 * `tracker:id`, mientras `activo`. Son peticiones locales; lo ya pedido se guarda.
 */
export function useYaHayLote({ activo, analisis, trackers }: {
  activo: boolean; analisis: ReadonlyMap<number, AnalisisElemento>; trackers: readonly TrackerParaSubir[]
}) {
  const [yaHay, setYaHay] = useState<ReadonlyMap<string, YaHayEnTracker>>(() => new Map())
  const pedidos = useRef(new Set<string>())
  const vuelta = useRef(0)
  const claveTrackers = trackers.map(tr => tr.id).join(',')
  useEffect(() => {
    if (!activo) return
    for (const tr of trackers) {
      for (const [id, a] of analisis) {
        const clave = `${tr.id}:${id}`
        if (a.bloqueo || pedidos.current.has(clave)) continue
        pedidos.current.add(clave)
        const v = vuelta.current
        enTracker(id, a.tuya, tr).then(r => { if (v === vuelta.current) setYaHay(m => new Map(m).set(clave, r)) })
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se pide al cambiar lo que se mira, no con cada pintado
  }, [activo, analisis, claveTrackers])
  // Otra selección o «Volver a comprobar»: se vuelve a mirar todo (lo que llegue de antes se descarta).
  const olvidar = () => { vuelta.current += 1; pedidos.current = new Set(); setYaHay(new Map()) }
  return { get: (clave: string) => yaHay.get(clave), olvidar }
}

/**
 * Qué trackers con clave admiten cada elemento por sus normas de idioma (/upload/elegibilidad), por id, mientras
 * `activo` (más de un tracker). Sin red; lo ya pedido se guarda. `listo`: han
 * respondido todos (o no hacía falta preguntar).
 */
// `trackers`: the ids of the list, in order. With another one, what each answered no longer counts.
export function useElegibilidadLote({ activo, ids, trackers }: { activo: boolean; ids: readonly number[]; trackers: string }) {
  const [reglas, setReglas] = useState<ReadonlyMap<number, ReglasConNombre[]>>(() => new Map())
  // Los que no respondieron: se quedan con la regla de eMuwarez (el servidor las mira al encolar).
  const [sinRespuesta, setSinRespuesta] = useState<ReadonlySet<number>>(() => new Set())
  const clave = ids.join(',')
  const [mirados, setMirados] = useState(trackers)
  if (mirados !== trackers) {
    setMirados(trackers); setReglas(new Map()); setSinRespuesta(new Set())
  }
  useEffect(() => {
    if (!activo) return
    let vivo = true
    const run = async () => {
      // De una en una: una serie expandida puede traer cientos de temporadas.
      for (const id of ids.filter(id => !reglas.has(id) && !sinRespuesta.has(id))) {
        await fetchElegibilidad(id)
          .then(r => { if (vivo) setReglas(m => new Map(m).set(id, r.trackers)) })
          .catch(() => { if (vivo) setSinRespuesta(s => new Set(s).add(id)) })
        if (!vivo) return
      }
    }
    run()
    return () => { vivo = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se pide al cambiar lo que se mira, no con cada resultado
  }, [activo, clave, trackers])
  return { reglas, listo: !activo || ids.every(id => reglas.has(id) || sinRespuesta.has(id)) }
}

/** «Subidas en paralelo» de Ajustes, para decir de cuántas en cuántas irá el lote; null si no se pudo leer. */
export function useSubidasEnParalelo() {
  const [paralelo, setParalelo] = useState<number | null>(null)
  useEffect(() => {
    let vivo = true
    fetchSettings().then(s => { if (vivo) setParalelo(s.upload_max_concurrent) }).catch(() => {})
    return () => { vivo = false }
  }, [])
  return paralelo
}

export interface ExpansionLote {
  // Lo que entra en el paso 1, con cada serie cambiada por sus temporadas; null mientras se cargan.
  elementos: LibraryItemResponse[] | null
  // Desde el Panel: las peticiones que cubre cada elemento (la primera es la que se enlaza si no se elige otra).
  peticiones: ReadonlyMap<number, readonly number[]>
  // Cuántas series hay que expandir y cuántas van.
  series: number
  hechas: number
  // Una serie sin temporadas o que no se pudo cargar, o una petición cuya temporada o capítulo no está.
  avisos: string[]
}

type Expandido = Pick<ExpansionLote, 'elementos' | 'peticiones' | 'avisos'>

/**
 * El paso 1: cada serie marcada, cambiada por sus temporadas (como el asistente, `getLibrary` con `parent_id`), de
 * una en una para poder decir cuántas van. `entradas` es la copia tomada al abrir: no cambia. Una serie que llega
 * dos veces (dos peticiones de temporadas distintas) se carga una vez.
 */
export function useExpansionLote(entradas: readonly EntradaLote[]): ExpansionLote {
  const series = [...new Map(
    entradas.filter(e => e.item.item_type === 'series').map(e => [e.item.id, e.item] as const),
  ).values()]
  const [hechas, setHechas] = useState(0)
  const [resultado, setResultado] = useState<Expandido>(() => (
    series.length === 0
      ? listo(entradas, new Map(), [])
      : { elementos: null, peticiones: new Map(), avisos: [] }
  ))

  useEffect(() => {
    if (series.length === 0) return
    let vivo = true
    setHechas(0)
    const run = async () => {
      const temporadas = new Map<number, LibraryItemResponse[]>()
      const avisos: string[] = []
      for (const serie of series) {
        try {
          const r = await getLibrary({ parent_id: serie.id, type: 'season', limit: 500 })
          if (!vivo) return
          temporadas.set(serie.id, r.items)
          if (r.items.length === 0) avisos.push(t('«{title}» no tiene temporadas en la biblioteca.', { title: serie.title }))
        } catch (e: unknown) {
          if (!vivo) return
          avisos.push(t('No se pudieron cargar las temporadas de «{title}»: {error}', { title: serie.title, error: mensaje(e, t('error desconocido')) }))
        }
        setHechas(n => n + 1)
      }
      if (vivo) setResultado(listo(entradas, temporadas, avisos))
    }
    run()
    return () => { vivo = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- una vez: la selección es la copia tomada al abrir
  }, [])

  return { ...resultado, series: series.length, hechas }
}

function listo(
  entradas: readonly EntradaLote[], temporadas: ReadonlyMap<number, readonly LibraryItemResponse[]>, avisos: string[],
): Expandido {
  const expandido = expandirEntradas(entradas, temporadas)
  return { elementos: expandido.elementos, peticiones: expandido.peticiones, avisos: [...avisos, ...expandido.avisos] }
}
