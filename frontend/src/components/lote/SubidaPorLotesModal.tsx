// «Subir por lotes»: varias películas y temporadas (packs) de Biblioteca, o lo marcado en «Listo para subir» del
// Panel (con la petición de cada fila y, si la petición es de un capítulo, ese capítulo), encoladas de una vez, con
// el nombre que genere la nomenclatura para cada una (sin editar: para eso está el asistente). Una serie marcada
// entra como sus temporadas. Paso 1, qué entra; paso 2, el resumen de cada una y las comprobaciones (las del entorno una sola
// vez); «Subir N» manda el lote al servidor (POST /uploads/lote), que encola cada una en este orden, una por tracker
// elegido, y salta la que no pueda (o la que un tracker no admite o ya tiene, solo para ese) con su motivo. Con más de
// un tracker con clave entra lo que admita alguno, no solo eMuwarez (/upload/elegibilidad).
import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiClientError } from '../../api/client'
import { t } from '../../i18n'
import { queueLote, type LoteEncolado, type OpcionesTracker } from '../../api/uploads'
import type { LibraryItemResponse } from '../../types/api'
import { admiten, destinosDeEntradaDeVarios, destinosQueAdmiten, soloA } from '../../utils/elegibilidad'
import {
  CLAVE_ABRIR_LOTE, MAX_ELEMENTOS_LOTE, motivosDelRechazo, nombresRepetidos, razonNoSubible, type EntradaLote,
} from '../../utils/lote'
import type { ProveedoresElegidos } from '../../utils/origenProveedor'
import { useComprobacionesTanda } from '../asistente/useComprobaciones'
import { AvisoSinTrackers } from '../asistente/AvisoSinTrackers'
import { useDestinos } from '../asistente/useDestinos'
import { Modal } from '../Modal'
import { PasoContenidoLote } from './PasoContenidoLote'
import { PasoResumenLote, primerFallo, type FilaResumenLote } from './PasoResumenLote'
import { useAnalisisLote, useElegibilidadLote, useExpansionLote, useSubidasEnParalelo, useYaHayLote } from './useLote'

// Nadie elige proveedor en un lote: el de una película va en `campos`, y el de un pack lo decide su plan como en
// el asistente sin tocar Proveedor (el nombre de los capítulos o TMDb). Con proveedores distintos el pack se salta.
const SIN_ELECCION: ProveedoresElegidos = new Map()

const PASOS = [{ paso: 'contenido', nombre: t('Contenido') }, { paso: 'resumen', nombre: t('Resumen') }] as const
type Paso = (typeof PASOS)[number]['paso']

export function SubidaPorLotesModal({ entradas, onClose, onDone, onNavigate }: {
  // Lo marcado en Biblioteca (películas, series y temporadas) o en el Panel y Peticiones (con su petición y su
  // alcance). Se copia
  // al abrir: salir de la sección limpia la selección de origen.
  entradas: readonly EntradaLote[]
  onClose: () => void
  // En cuanto el servidor encola alguna: limpia la selección (también si luego se cierra con Escape).
  onDone?: () => void
  onNavigate?: (page: string) => void
}) {
  const [copia] = useState(() => [...entradas])
  const expansion = useExpansionLote(copia)
  const elementos = useMemo(() => expansion.elementos ?? [], [expansion.elementos])
  const [paso, setPaso] = useState<Paso>('contenido')
  const { trackersParaSubir, principal: principalDeLaApp, trackersElegidos, setTrackersElegidos, elegirTracker, destinos, destinoSubida, hayOtros, listo: destinosListos, sinLista, leyendo: leyendoTrackers, leerTrackers } = useDestinos()
  // Con otro tracker que eMuwarez, qué admite cada uno: entra lo que admita alguno.
  const { reglas: elegibilidad, listo: elegibilidadLista } = useElegibilidadLote({
    activo: hayOtros, ids: elementos.map(e => e.id), trackers: trackersParaSubir.map(d => d.id).join(','),
  })
  const razon = (e: LibraryItemResponse) => {
    const r = elegibilidad.get(e.id)
    return razonNoSubible(e, r && admiten(r))
  }
  // Las que llegan marcadas: las que se pueden subir, hasta el tope del lote (cuenta después de expandir).
  const iniciales = new Set(elementos.filter(e => !razon(e)).slice(0, MAX_ELEMENTOS_LOTE).map(e => e.id))
  // Lo cambiado a mano en el paso 1; hasta entonces, las que llegan marcadas.
  const [marcadasAMano, setMarcadasAMano] = useState<ReadonlySet<number> | null>(null)
  const marcadas = marcadasAMano ?? iniciales
  // Dos peticiones sobre el mismo elemento: la elegida a mano; si no, la primera.
  const [peticionElegida, setPeticionElegida] = useState<ReadonlyMap<number, number>>(() => new Map())
  const peticionDe = (id: number): number | undefined => peticionElegida.get(id) ?? expansion.peticiones.get(id)?.[0]
  // El tracker de la petición de cada uno, si sigue teniendo clave.
  const trackerDePeticion = new Map(copia.map(e => [e.requestId, e.tracker] as const))
  const trackerPedido = (id: number) => {
    const tr = trackerDePeticion.get(peticionDe(id))
    return trackersParaSubir.some(x => x.id === tr) ? tr : undefined
  }
  const enCola = elementos.filter(e => marcadas.has(e.id) && !razon(e))
  const cola = enCola.map(e => e.id)
  const [fase, setFase] = useState<'idle' | 'processing' | 'done'>('idle')
  // Lo que se cambió a mano en «Incluir»; lo demás va según lo que diga cada fila.
  const [elegidas, setElegidas] = useState<ReadonlyMap<number, boolean>>(() => new Map())
  const [resultado, setResultado] = useState<LoteEncolado | null>(null)
  const [rechazo, setRechazo] = useState<string[] | null>(null)
  const [falloEnvio, setFalloEnvio] = useState<string | null>(null)
  // «Anónimo» y «Personal release» para todo el lote; null = la del grupo de cada subida.
  const [marcas, setMarcas] = useState<OpcionesTracker>({ anonimo: null, personalRelease: null })

  // Las comprobaciones de cada uno van con las normas del primero de los elegidos que lo admite (sin ninguno, del
  // primero, que dicen por qué), como el servidor; las del entorno, con las del primero.
  const principal = destinos[0]?.id ?? 'emu'
  const trackerDe = (id: number) => (destinosQueAdmiten(destinos, elegibilidad.get(id))[0] ?? destinos[0])?.id ?? 'emu'
  const comprobaciones = useComprobacionesTanda({
    step: paso === 'resumen' ? 2 : 1, batchQueue: cola, batchPhase: fase, proveedorElegido: SIN_ELECCION, minimo: 1,
    tracker: principal, destinos: destinos.map(d => d.id).join(','), trackerDe,
  })
  const analisis = useAnalisisLote({ activo: paso === 'resumen' && fase === 'idle', elementos: enCola })
  const yaHay = useYaHayLote({ activo: paso === 'resumen' && fase === 'idle', analisis: analisis.analisis, trackers: destinos })
  const nombreTracker = (id: string) => trackersParaSubir.find(tr => tr.id === id)?.nombre ?? id
  const paralelo = useSubidasEnParalelo()

  // Otra selección en el paso 1: lo comprobado y lo elegido para la anterior ya no vale.
  const alternar = (id: number) => {
    setMarcadasAMano(prev => {
      const sig = new Set(prev ?? iniciales)
      if (sig.has(id)) sig.delete(id); else sig.add(id)
      return sig
    })
    comprobaciones.olvidar()
    analisis.olvidar()
    yaHay.olvidar()
    setElegidas(new Map())
  }

  // El nombre del torrent: el de una película sale de su nomenclatura; el de un pack, de sus comprobaciones.
  // undefined mientras no ha llegado.
  const nombreDe = (item: LibraryItemResponse): string | null | undefined => {
    if (item.item_type !== 'season') return analisis.analisis.get(item.id)?.nombre
    const contenido = comprobaciones.batchContentChecks.get(item.id)
    return contenido ? contenido.nombre ?? null : undefined
  }
  // Solo chocan las que se podrían subir: una que ya se salta por otro motivo no puede bloquear a la otra.
  const candidatas = enCola.filter(item =>
    comprobaciones.batchContentChecks.get(item.id)?.ready !== false && !analisis.analisis.get(item.id)?.bloqueo)
  const repetidos = nombresRepetidos(candidatas.map(item => ({ id: item.id, nombre: nombreDe(item) })))
  const filas: FilaResumenLote[] = enCola.map(item => {
    const id = item.id
    const contenido = comprobaciones.batchContentChecks.get(id)
    const analizado = analisis.analisis.get(id)
    // Los avisos de un pack los da su plan (las comprobaciones), no la nomenclatura.
    const a = analizado && item.item_type === 'season' && contenido
      ? { ...analizado, avisos: contenido.avisos ?? [], sinIdioma: !!contenido.sin_idioma }
      : analizado
    const fallo = contenido?.ready === false ? primerFallo(contenido) : null
    const salto = fallo
      ? (item.item_type === 'season' && contenido?.checks.find(x => x.status === 'fail')?.fix === 'provider' ? t('{error} Súbela suelta para elegirlo.', { error: fallo }) : fallo)
      : a?.bloqueo ?? (repetidos.has(id) ? t('Otro elemento del lote saldría con el mismo nombre.') : null)
    const enTrackers = destinos.map(tr => ({ ...tr, en: yaHay.get(`${tr.id}:${id}`) }))
    const pendiente = !contenido || !a || (!a.bloqueo && enTrackers.some(tr => !tr.en))
    const reglas = elegibilidad.get(id)
    // De los que lo admiten, los que ya lo tienen igual o mejor se saltan; si son todos, llega desmarcada (marcada a
    // mano, va a todos).
    const van = destinosQueAdmiten(destinos, reglas)
    const yaLoTienen = enTrackers.filter(tr => tr.en?.yaLoTiene && van.some(v => v.id === tr.id))
    const todos = yaLoTienen.length > 0 && van.every(tr => yaLoTienen.some(y => y.id === tr.id))
    const omitir = todos ? [] : yaLoTienen
    const porDefecto = !!a && !a.sinIdioma && !todos
    // Los elegidos que no lo admiten o ya lo tienen: se salta solo para ellos.
    const noLoAdmiten = [
      ...destinos.flatMap(tr => {
        const r = reglas?.find(x => x.tracker === tr.id)
        return r && !r.permitido ? [`${tr.nombre}: ${r.motivo}`] : []
      }),
      ...omitir.map(tr => t('{tracker}: ya hay uno igual o mejor', { tracker: tr.nombre })),
    ]
    return {
      item, contenido, analisis: a, nombre: nombreDe(item), salto, pendiente, noLoAdmiten, soloA: soloA(destinos, reglas),
      yaHay: a?.bloqueo ? [] : enTrackers.map(tr => ({ tracker: tr.nombre, en: tr.en })), omitir: omitir.map(tr => tr.id),
      incluida: !pendiente && !salto && (elegidas.get(id) ?? porDefecto),
    }
  })

  const subir = async () => {
    if (fase !== 'idle') return
    const incluidas = filas.filter(f => f.incluida)
    const elementosLote = incluidas.map(f => {
      const peticion = peticionDe(f.item.id)
      return {
        item_id: f.item.id,
        ...(peticion != null ? { request_item_id: peticion } : {}),
        checks: comprobaciones.mergedChecksFor(f.item.id)!,
        ...(f.analisis?.campos ? { campos: f.analisis.campos } : {}),
        ...(f.omitir.length ? { omitir: f.omitir } : {}),
      }
    })
    if (elementosLote.length === 0 || elementosLote.some(e => !e.checks)) return
    setFase('processing'); setRechazo(null); setFalloEnvio(null)
    try {
      const trackers = destinos.map(tr => tr.id)
      const tocadas = marcas.anonimo !== null || marcas.personalRelease !== null
      const r = tocadas
        ? await queueLote(elementosLote, trackers, marcas)
        : await queueLote(elementosLote, trackers)
      setResultado(r)
      setFase('done')
      if (r.encolados > 0) onDone?.()
    } catch (e: unknown) {
      if (e instanceof ApiClientError && e.status === 409) setRechazo(motivosDelRechazo(e))
      else setFalloEnvio(e instanceof Error ? e.message : t('Error desconocido'))
      setFase('idle')
    }
  }

  // Lo que había marcado al pasar al Resumen: volver sin cambiarlo conserva los trackers elegidos.
  const colaAlContinuar = useRef('')

  // Mientras se encola no se cierra: no se vería qué entró y qué no.
  const cerrar = () => { if (fase !== 'processing') onClose() }

  const verLote = () => {
    if (!resultado?.lote_id) return
    try { sessionStorage.setItem(CLAVE_ABRIR_LOTE, resultado.lote_id) } catch { /* ignore */ }
    onNavigate?.('uploads')
    onClose()
  }

  // Al cambiar de paso el foco pasa al paso nuevo, para que el lector lo anuncie y Tab siga desde arriba.
  const pasoActual = useRef<HTMLLIElement>(null)
  const primerPintado = useRef(true)
  useEffect(() => {
    if (primerPintado.current) { primerPintado.current = false; return }
    pasoActual.current?.focus()
  }, [paso])

  const indiceActual = PASOS.findIndex(p => p.paso === paso)
  // Un lote a varios trackers: cada saltada dice para cuál.
  const varios = new Set(resultado?.resultados.map(r => r.tracker)).size > 1
  const titulo = (id: number) => elementos.find(e => e.id === id)?.title ?? `#${id}`
  return (
    <Modal titulo={t('Subir por lotes')} onClose={cerrar} className="modal-wide asist-modal-ancho">
      <nav aria-label={t('Pasos de la subida por lotes')} className="asist-pasos">
        <ol>
          {PASOS.map(({ paso: p, nombre }, i) => {
            const estado = i < indiceActual ? 'hecho' : i === indiceActual ? 'actual' : 'pendiente'
            return (
              <li
                key={p} className={`asist-paso asist-paso-${estado}`}
                aria-current={estado === 'actual' ? 'step' : undefined}
                ref={estado === 'actual' ? pasoActual : undefined} tabIndex={estado === 'actual' ? -1 : undefined}
              >
                {estado === 'hecho' && <span aria-hidden="true">✓ </span>}{i + 1} · {nombre}
                {estado === 'hecho' && <span className="solo-lector"> {t('(hecho)')}</span>}
              </li>
            )
          })}
        </ol>
      </nav>

      {sinLista && <AvisoSinTrackers leyendo={leyendoTrackers} onReintentar={leerTrackers} pasoActual={pasoActual} />}
      {paso === 'contenido' && (
        <PasoContenidoLote
          elementos={elementos} marcadas={marcadas} onAlternar={alternar} elegibilidad={elegibilidad}
          comprobandoIdiomas={!destinosListos || !elegibilidadLista} sinTrackers={sinLista}
          onContinuar={() => {
            // Como el asistente, si cambió lo marcado o su petición: el tracker de la petición de cada uno si lo
            // admite; si no, el principal, o los que lo admiten.
            const clave = enCola.map(e => `${e.id}:${peticionDe(e.id) ?? ''}`).join(',')
            if (colaAlContinuar.current !== clave) {
              colaAlContinuar.current = clave
              setTrackersElegidos([...new Set(enCola.flatMap(e =>
                destinosDeEntradaDeVarios([elegibilidad.get(e.id)], principalDeLaApp, trackerPedido(e.id))))])
            }
            setPaso('resumen')
          }}
          expandiendo={expansion.elementos ? null : { hechas: expansion.hechas, series: expansion.series }}
          avisos={expansion.avisos}
          peticiones={expansion.peticiones} peticionDe={peticionDe}
          onElegirPeticion={(id, peticion) => setPeticionElegida(prev => new Map(prev).set(id, peticion))}
        />
      )}

      {paso === 'resumen' && fase !== 'done' && (
        <PasoResumenLote
          filas={filas}
          entorno={comprobaciones.batchEnvChecks}
          comprobando={comprobaciones.batchChecksLoading}
          comprobandoIndice={comprobaciones.batchChecksIndex}
          errorComprobando={comprobaciones.batchChecksError}
          analizando={analisis.analizando}
          mirandoNormas={!elegibilidadLista}
          paralelo={paralelo}
          enviando={fase === 'processing'}
          rechazo={rechazo}
          falloEnvio={falloEnvio}
          trackersParaSubir={trackersParaSubir} hayOtros={hayOtros}
          trackersElegidos={trackersElegidos}
          onElegirTracker={elegirTracker}
          destinoSubida={destinoSubida}
          marcas={marcas}
          onMarcar={(cual, si) => setMarcas(m => ({ ...m, [cual]: si }))}
          onIncluir={(id, incluir) => setElegidas(prev => new Map(prev).set(id, incluir))}
          onRepetir={() => { comprobaciones.repetir(); analisis.repetir(); yaHay.olvidar(); setRechazo(null); setFalloEnvio(null) }}
          onVolver={() => { setPaso('contenido'); setRechazo(null); setFalloEnvio(null) }}
          onSubir={subir}
        />
      )}

      {fase === 'done' && resultado && (
        <div className="modal-body">
          <div className="asist-resultado-titulo" role="status">
            {resultado.resultados.length === 1
              ? t('{n} de {total} encolada', { n: resultado.encolados, total: resultado.resultados.length })
              : t('{n} de {total} encoladas', { n: resultado.encolados, total: resultado.resultados.length })}
          </div>
          {resultado.saltados > 0 && (
            <div className="detail-card asist-tarjeta asist-mb-14">
              {resultado.resultados.filter(r => r.status !== 'queued').map(r => (
                <p key={`${r.item_id}:${r.tracker}`} className="asist-bloqueo">
                  ✗ {titulo(r.item_id)}{varios ? ` (${nombreTracker(r.tracker)})` : ''}: {r.errors.join(' ') || t('No se pudo encolar.')}
                </p>
              ))}
              <p className="asist-nota-saltan">
                {resultado.encolados > 0 ? t('Se han saltado. El resto ya está en la cola.') : t('No se ha encolado ninguna.')}
              </p>
            </div>
          )}
          <div className="asist-fila-centro">
            {resultado.lote_id ? (
              <button className="btn btn-primary" type="button" onClick={verLote}>{t('Ver el lote en Subidas')}</button>
            ) : (
              <button className="btn btn-secondary" type="button" onClick={onClose}>{t('Cerrar')}</button>
            )}
          </div>
        </div>
      )}
    </Modal>
  )
}
