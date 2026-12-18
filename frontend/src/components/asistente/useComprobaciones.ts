// Las comprobaciones previas del paso 2: las de un solo elemento, y las de una
// tanda (varias temporadas o capítulos).
import { useCallback, useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import {
  runUploadChecks, getUploadChecksProgress, type AjustesComprobacion, type UploadChecksResult, type UploadCheck,
} from '../../api/uploads'
import { seguirProgreso } from '../../api/eventos'
import { getSeasonPlanProgress } from '../../api/seasonPack'
import { proveedorParaServidor, type ProveedoresElegidos } from '../../utils/origenProveedor'

// `tracker`: de quién son las normas de idioma (el primero de los elegidos en el Resumen); eMuwarez, las de siempre.
// `destinos`: the ids of every tracker ticked, comma-separated; each one's connection is checked. Omitted, only `tracker`'s.
export function useComprobaciones(targetId: number | null, proveedorElegido: ProveedoresElegidos, tracker = 'emu', destinos?: string) {
  const [checks, setChecks] = useState<UploadChecksResult | null>(null)
  const [checksLoading, setChecksLoading] = useState(false)
  // Una petición que no llegó (red, eMuwarez caído): sin su resultado no se puede subir.
  const [checksError, setChecksError] = useState<string | null>(null)
  // Checks landing one at a time while the run (POST, ~30s of real network
  // calls) is in flight — polled separately so the UI can reveal each one as
  // it actually completes instead of sitting on a static spinner.
  const [liveChecks, setLiveChecks] = useState<UploadCheck[]>([])
  // Lo que dijo la pasada anterior de este objetivo: se enseña atenuado mientras se vuelve a comprobar.
  const [anterior, setAnterior] = useState<ResultadoAnterior | null>(null)
  const ultimo = useRef<ResultadoAnterior & { para: number } | null>(null)
  // La pasada vigente. Una anterior (de este objetivo u otro) que acabe tarde no aplica su resultado ni
  // apaga la carga de la nueva: su «Todo listo» habilitaría «Subir» con lo comprobado para otra cosa.
  const pasada = useRef(0)
  const objetivo = useRef(targetId)
  objetivo.current = targetId

  // None ticked (an empty list, not an omitted one): nothing can go up, so what was checked for the old set no longer
  // counts, a pass in flight is dropped and no tracker is asked, not even by «Volver a comprobar».
  const ninguno = destinos === ''
  useEffect(() => {
    if (!ninguno) return
    pasada.current++
    ultimo.current = null
    setChecks(null)
    setChecksError(null)
    setChecksLoading(false)
    setLiveChecks([])
    setAnterior(null)
  }, [ninguno])

  // `ajustes`: lo elegido en el asistente que las comprobaciones no pueden leer de lo guardado (el Source de un pack).
  const runChecks = useCallback(async (ajustes?: AjustesComprobacion) => {
    if (targetId == null || ninguno) return
    const esta = ++pasada.current
    setAnterior(ultimo.current?.para === targetId ? ultimo.current : null)
    setChecks(null)
    setChecksError(null)
    setChecksLoading(true)
    setLiveChecks([])
    const pedir = async () => {
      try {
        const p = await getUploadChecksProgress(targetId)
        if (esta === pasada.current) setLiveChecks(p.checks)
      } catch { /* fallo pasajero — el siguiente aviso o tic reintenta */ }
    }
    const dejarDeSeguir = seguirProgreso(
      'comprobaciones-progreso', a => a.item_id === targetId, pedir, 400)
    let resultado: UploadChecksResult | null = null
    let fallo: string | null = null
    const proveedor = proveedorParaServidor(proveedorElegido, targetId)
    try {
      // Only the tracker whose rules apply is what the server checks without a list: no need to send it.
      resultado = destinos && destinos !== tracker
        ? await runUploadChecks(targetId, undefined, proveedor, ajustes, tracker, destinos.split(','))
        : tracker !== 'emu'
        ? await runUploadChecks(targetId, undefined, proveedor, ajustes, tracker)
        : ajustes
        ? await runUploadChecks(targetId, undefined, proveedor, ajustes)
        : await runUploadChecks(targetId, undefined, proveedor)
    }
    catch (e: unknown) { fallo = e instanceof Error ? e.message : t('Error comprobando') }
    finally {
      dejarDeSeguir()
      if (esta === pasada.current) {
        // Si entretanto se eligió otra cosa, lo comprobado no es suyo.
        const suyo = objetivo.current === targetId
        setChecks(suyo ? resultado : null)
        setChecksError(suyo ? fallo : null)
        ultimo.current = suyo ? { para: targetId, checks: resultado, error: fallo } : null
        setAnterior(null)
        setChecksLoading(false)
        setLiveChecks([])
      }
    }
  }, [targetId, proveedorElegido, tracker, destinos, ninguno])

  return { checks, checksLoading, checksError, liveChecks, runChecks, anterior }
}

export interface ResultadoAnterior { checks: UploadChecksResult | null; error: string | null }

// Cuántos elementos de una tanda se comprueban a la vez: cada uno lee sus ficheros con MediaInfo en el servidor, y de
// uno en uno una tanda larga tarda la suma de todos.
const A_LA_VEZ = 3

// Paso 2 con varios elementos elegidos. Las comprobaciones del ENTORNO
// (directorio de salida, qBittorrent, hosts de imágenes, eMuwarez) se piden
// UNA vez para toda la tanda: con 30 capítulos, preguntarle 30 veces a
// eMuwarez si está vivo no aporta nada y multiplica por 30 la espera. Las
// del CONTENIDO sí van una por elemento, porque dependen del fichero.
//
// `minimo`: desde cuántos elementos se comprueba así. El asistente lo deja en 2
// (con uno solo usa useComprobaciones); «Subir por lotes» pasa 1, porque un lote
// de una película también se sube por aquí.
//
// `ajustesDe`: lo editado a mano de un elemento (Source, Tag, Título, idiomas), que un pack necesita para dar el nombre
// que saldrá; lo comprobado con otros ajustes ya no vale, como con otro Proveedor.
//
// `tracker`: de quién son las normas (el primero de los elegidos); con otro, todo se vuelve a comprobar.
// `destinos`: every tracker ticked (ids, comma-separated), each probed once in the environment checks; another set of
// them asks the environment again.
export function useComprobacionesTanda({
  step, batchQueue, batchPhase, proveedorElegido, ajustesDe, minimo = 2, tracker = 'emu', destinos, trackerDe, sonPacks = false,
}: {
  step: 0 | 1 | 2
  batchQueue: readonly number[]
  batchPhase: 'idle' | 'processing' | 'done'
  proveedorElegido: ProveedoresElegidos
  ajustesDe?: (id: number) => AjustesComprobacion | undefined
  minimo?: number
  tracker?: string
  destinos?: string
  // El de las comprobaciones de contenido de cada uno (el primero que lo admite); sin él, `tracker`.
  trackerDe?: (id: number) => string
  // Temporadas: su comprobación repasa cada capítulo y el servidor avisa de por cuál va.
  sonPacks?: boolean
}) {
  const trackerDeCada = (id: number) => trackerDe?.(id) ?? tracker
  const [batchEnvChecks, setBatchEnvChecks] = useState<UploadChecksResult | null>(null)
  const [batchContentChecks, setBatchContentChecks] = useState<Map<number, UploadChecksResult>>(new Map())
  const [batchChecksLoading, setBatchChecksLoading] = useState(false)
  // Cuántos están ya comprobados en la pasada en curso.
  const [batchChecksIndex, setBatchChecksIndex] = useState(0)
  // Los que se están comprobando ahora mismo (hasta A_LA_VEZ); el resto espera turno.
  const [batchEnCurso, setBatchEnCurso] = useState<ReadonlySet<number>>(new Set())
  // Por qué capítulo va cada pack que se está comprobando.
  const [batchProgreso, setBatchProgreso] = useState<ReadonlyMap<number, { done: number; total: number }>>(new Map())
  // Cuál se está mirando en el desplegable de arriba a la derecha.
  const [batchViewId, setBatchViewId] = useState<number | null>(null)
  // Una petición que no llegó (red, eMuwarez caído): sin su resultado no se puede subir.
  const [batchChecksError, setBatchChecksError] = useState<string | null>(null)
  // Sube con «Volver a comprobar».
  const [intento, setIntento] = useState(0)
  // Lo que había al empezar una pasada: se enseña atenuado hasta que acaba.
  const [batchAnterior, setBatchAnterior] = useState<ResultadoAnteriorTanda | null>(null)

  // Contenido + entorno reconstruye exactamente la pasada completa de siempre
  // (fijado por tests/test_upload_checks.py), así que el snapshot que se
  // guarda con el job es el mismo que antes.
  const mergedChecksFor = (id: number): UploadChecksResult | null => {
    const content = batchContentChecks.get(id)
    if (!content || !batchEnvChecks) return null
    return {
      checks: [...content.checks, ...batchEnvChecks.checks],
      ready: content.ready && batchEnvChecks.ready,
    }
  }

  // Al entrar en el paso 2 con varios elegidos: el entorno una vez, el
  // contenido de cada uno, hasta A_LA_VEZ a la vez. Se guardan para que "Subir todos" no las repita y
  // para que el desplegable pueda enseñar las de cualquiera sin volver a
  // pedirlas. Solo se pide lo que falta o falló: volver a entrar en el paso 2,
  // o «Volver a comprobar», repite eso y conserva lo que ya pasó, si se
  // comprobó con el Proveedor que tiene ahora (se puede cambiar en el paso 1).
  const comprobadoCon = useRef(new Map<number, string>())
  const entornoClave = `${tracker}|${destinos}`
  const entornoCon = useRef(entornoClave)
  const clave = (id: number) => JSON.stringify([proveedorParaServidor(proveedorElegido, id) ?? null, ajustesDe?.(id) ?? null, trackerDeCada(id)])
  const sigueValiendo = (id: number) => !!batchContentChecks.get(id)?.ready && comprobadoCon.current.get(id) === clave(id)
  const entornoVale = !!batchEnvChecks?.ready && entornoCon.current === entornoClave
  // Otro tracker para alguno (se marcó o desmarcó uno que lo admite) también lo vuelve a comprobar.
  const trackersDeLaCola = batchQueue.map(trackerDeCada).join(',')
  useEffect(() => {
    // None ticked (an empty list, not an omitted one): nothing can go up, so no tracker is asked, and the environment
    // checked for the old set is dropped (with it, nothing reads as ready); each item's content checks still hold.
    if (destinos === '' && batchPhase === 'idle') {
      setBatchEnvChecks(null); setBatchChecksError(null); setBatchAnterior(null)
      return
    }
    if (step !== 2 || batchQueue.length < minimo || batchPhase !== 'idle') return
    // Todo lo de este tracker sigue valiendo: el error de otro (uno elegido antes) ya no cuenta.
    if (entornoVale && batchQueue.every(sigueValiendo)) { setBatchChecksError(null); setBatchAnterior(null); return }
    let alive = true
    // El seguimiento de los packs en curso: al abandonar la pasada se cortan ya, sin esperar a su comprobación.
    const cortes = new Set<() => void>()
    const sin = <T,>(mapa: ReadonlyMap<number, T>, id: number) => { const m = new Map(mapa); m.delete(id); return m }
    const run = async () => {
      // Solo una pasada que acabó (con error, o con lo de todos): tras una abandonada se queda la de antes, si la hubo.
      const acabo = !!batchChecksError || (!!batchEnvChecks && batchQueue.every(id => batchContentChecks.has(id)))
      setBatchAnterior(prev => prev ?? (acabo
        ? { env: batchEnvChecks, contenido: batchContentChecks, error: batchChecksError } : null))
      setBatchChecksLoading(true)
      setBatchChecksIndex(0)
      setBatchChecksError(null)
      try {
        // El item_id da igual para las de entorno, pero el endpoint lo pide.
        const env = entornoVale ? batchEnvChecks : destinos && destinos !== tracker
          ? await runUploadChecks(batchQueue[0], 'environment', undefined, undefined, tracker, destinos.split(','))
          : tracker !== 'emu'
          ? await runUploadChecks(batchQueue[0], 'environment', undefined, undefined, tracker)
          : await runUploadChecks(batchQueue[0], 'environment')
        if (!alive) return
        entornoCon.current = entornoClave
        setBatchEnvChecks(env)
        // Lo que ya no vale se quita de entrada: si una petición falla, no queda a la vista como bueno.
        const acc = new Map([...batchContentChecks].filter(([id]) => sigueValiendo(id)))
        setBatchContentChecks(new Map(acc))
        const pendientes = batchQueue.filter(id => !acc.has(id))
        let hechos = batchQueue.length - pendientes.length
        setBatchChecksIndex(hechos)
        const comprobar = async (id: number) => {
          const proveedor = proveedorParaServidor(proveedorElegido, id)
          const ajustes = ajustesDe?.(id)
          const suyo = trackerDeCada(id)
          setBatchEnCurso(prev => new Set(prev).add(id))
          // El servidor guarda el progreso del último plan de la temporada: uno ya completo (done = total) es de antes,
          // y una respuesta que llega tarde no hace retroceder la cuenta ni la repone cuando este pack ya acabó.
          let enCurso = true
          const dejarDeSeguir = sonPacks ? seguirProgreso('plan-temporada-progreso', a => a.season_id === id, async () => {
            try {
              const p = await getSeasonPlanProgress(id)
              if (!alive || !enCurso || p.done >= p.total) return
              setBatchProgreso(prev => (prev.get(id)?.done ?? -1) > p.done ? prev : new Map(prev).set(id, { done: p.done, total: p.total }))
            } catch { /* fallo pasajero */ }
          }, 400) : undefined
          if (dejarDeSeguir) cortes.add(dejarDeSeguir)
          let resultado: UploadChecksResult
          try {
            resultado = suyo !== 'emu'
              ? await runUploadChecks(id, 'content', proveedor, ajustes, suyo)
              : ajustes
              ? await runUploadChecks(id, 'content', proveedor, ajustes)
              : await runUploadChecks(id, 'content', proveedor)
          } finally {
            enCurso = false
            if (dejarDeSeguir) { dejarDeSeguir(); cortes.delete(dejarDeSeguir) }
            if (alive) {
              setBatchEnCurso(prev => { const s = new Set(prev); s.delete(id); return s })
              setBatchProgreso(prev => sin(prev, id))
            }
          }
          // Una pasada abandonada que responde tarde no pisa a la que la sustituyó.
          if (!alive) return
          acc.set(id, resultado)
          comprobadoCon.current.set(id, clave(id))
          setBatchContentChecks(new Map(acc))
          setBatchChecksIndex(++hechos)
        }
        // Cada turno toma el siguiente de la cola al acabar el suyo. Si uno falla, no se empiezan más, pero los que
        // ya están en marcha terminan y su resultado se guarda.
        let siguiente = 0
        let fallo: { error: unknown } | null = null
        const turno = async () => {
          while (alive && !fallo && siguiente < pendientes.length) {
            try { await comprobar(pendientes[siguiente++]) } catch (e: unknown) { fallo ??= { error: e } }
          }
        }
        await Promise.all(Array.from({ length: Math.min(A_LA_VEZ, pendientes.length) }, turno))
        if (fallo) throw (fallo as { error: unknown }).error
        if (alive) setBatchViewId(prev => prev ?? batchQueue[0])
      } catch (e: unknown) {
        if (alive) setBatchChecksError(e instanceof Error ? e.message : t('Error comprobando'))
      } finally {
        if (alive) { setBatchChecksLoading(false); setBatchAnterior(null) }
      }
    }
    run()
    return () => {
      alive = false; cortes.forEach(cortar => cortar())
      setBatchChecksLoading(false); setBatchEnCurso(new Set()); setBatchProgreso(new Map())
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se relanza al cambiar la tanda o su fase, no con cada elección
  }, [step, batchQueue.length, batchPhase, intento, tracker, destinos, trackersDeLaCola])

  // Otra selección: lo comprobado para la anterior ya no vale.
  const olvidar = () => {
    setBatchEnvChecks(null); setBatchContentChecks(new Map()); setBatchViewId(null); setBatchChecksError(null); setBatchAnterior(null)
    comprobadoCon.current.clear()
  }

  return {
    batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex, batchEnCurso, batchProgreso, batchViewId, setBatchViewId,
    batchChecksError, batchAnterior, repetir: () => setIntento(n => n + 1),
    mergedChecksFor, olvidar,
  }
}

export interface ResultadoAnteriorTanda {
  env: UploadChecksResult | null
  contenido: ReadonlyMap<number, UploadChecksResult>
  error: string | null
}
