import { useEffect, useState } from 'react'
import {
  getSubirTambien, subirTambien, type SubirTambienCandidata, type SubirTambienCandidatas, type SubirTambienRespuesta,
} from '../api/uploads'
import type { UploadJob } from '../types/api'
import { IconoDesplegar } from './Iconos'
import { Modal } from './Modal'
import { formatDate } from '../utils/format'
import { MAX_ELEMENTOS_LOTE } from '../utils/lote'
import { agrupar, enTandas, filtrar, hayQueRevisar, leFaltaEn, saltadasPorMotivo, sumar } from '../utils/subirTambien'

// «Subir también a…» (services/subir_tambien.py): lo que ya está en un tracker se sube a otro con el mismo fichero de la
// carpeta de subidas, el mismo nombre y las mismas piezas. Antes de encolar, el servidor mira en qBittorrent que el
// torrent de origen está entero desde ese fichero.
export const ayudaSubirTambien = (origen: string) => `Con el mismo fichero, el mismo nombre y las mismas piezas que en ${origen}: `
  + 'no se prepara ni se hashea de nuevo, y qBittorrent siembra los dos torrents desde el mismo fichero.'

const error = (e: unknown, porDefecto: string) => (e instanceof Error && e.message ? e.message : porDefecto)

function textoResultado(r: SubirTambienRespuesta, nombres: Record<string, string>): string[] {
  return r.resultados.map(x => {
    const t = nombres[x.tracker] ?? x.tracker
    return x.status === 'queued'
      ? `Subida #${x.nuevo_job_id} a ${t} en cola.`
      : `No se sube #${x.job_id} a ${t}: ${x.motivo ?? 'no se pudo encolar'}`
  })
}

// En el detalle de una subida completada: un botón por cada otro tracker que la acepta.
export function SubirTambienBloque({ job, onEncolado }: { job: UploadJob; onEncolado?: () => void }) {
  const destinos = job.subir_tambien_a ?? []
  const avisos = job.subir_tambien_avisos ?? []
  const [enviando, setEnviando] = useState<string | null>(null)
  const [mensajes, setMensajes] = useState<string[]>([])
  useEffect(() => { setMensajes([]); setEnviando(null) }, [job.id])
  if (destinos.length === 0 && avisos.length === 0 && mensajes.length === 0) return null
  const nombres = Object.fromEntries(destinos.map(t => [t.id, t.nombre]))
  const subir = async (tracker: string) => {
    setEnviando(tracker)
    try {
      const r = await subirTambien([job.id!], [tracker])
      setMensajes(textoResultado(r, nombres))
      if (r.encolados) onEncolado?.()
    } catch (e) {
      setMensajes([error(e, 'No se pudo encolar la subida.')])
    } finally {
      setEnviando(null)
    }
  }
  return (
    <div className="dsub-panel" data-testid="subir-tambien">
      <h2 className="dsub-panel-titulo">Subir también a otros trackers</h2>
      <div className="detail-card dsub-caja">
        <p className="sub-muted sub-t12" id={`subir-tambien-${job.id}`}>{ayudaSubirTambien(job.tracker_nombre || 'eMuwarez')}</p>
        <div className="sub-fila">
          {destinos.map(t => (
            <button key={t.id} type="button" className="btn btn-secondary btn-sm" aria-describedby={`subir-tambien-${job.id}`}
              aria-disabled={enviando !== null} onClick={() => { if (enviando === null) subir(t.id) }}>
              {enviando === t.id ? 'Encolando…' : `Subir también a ${t.nombre}`}
            </button>
          ))}
        </div>
        {avisos.map(a => <p key={a} className="sub-muted sub-t12">{a}</p>)}
        <div aria-live="polite" data-testid="subir-tambien-resultado">
          {mensajes.map(m => <p key={m} className="sub-t12">{m}</p>)}
        </div>
      </div>
    </div>
  )
}

// En Subidas: elegir varias subidas completadas y los trackers (a su propio tracker no se sube). Solo lo elegido a
// mano; cada par es una subida de la cola, todas en un lote, y van saliendo según «Subidas en paralelo». El servidor
// admite un lote por petición: con más marcadas se mandan en varias seguidas, todas al mismo lote.
export function SubirTambienModal({ inicial, onClose, onEncolado }: {
  // Abierto desde una fila: esa subida ya marcada, y solo los trackers donde le falta.
  inicial?: number
  onClose: () => void
  // Con el lote creado (o null si solo hubo una), para filtrar la tabla por él.
  onEncolado: (loteId: string | null) => void
}) {
  const [datos, setDatos] = useState<SubirTambienCandidatas | null>(null)
  const [fallo, setFallo] = useState<string | null>(null)
  const [elegidas, setElegidas] = useState<Set<number>>(new Set(inicial ? [inicial] : []))
  const [trackers, setTrackers] = useState<Set<string>>(new Set())
  const [busca, setBusca] = useState('')
  const [faltaEn, setFaltaEn] = useState('')
  const [plegadas, setPlegadas] = useState<Set<number>>(new Set())
  // Cuántas van mandadas de cuántas, mientras se encola.
  const [enviando, setEnviando] = useState<{ hechas: number; total: number } | null>(null)
  const [resultado, setResultado] = useState<SubirTambienRespuesta | null>(null)
  const [falloEnvio, setFalloEnvio] = useState<string | null>(null)
  // Los títulos de lo mandado: tras encolar ya no vienen en la lista.
  const [titulos, setTitulos] = useState<Record<number, string>>({})
  // Tras encolar, la lista se pide otra vez: lo recién encolado ya no se ofrece.
  const [vez, setVez] = useState(0)

  useEffect(() => {
    let vigente = true
    getSubirTambien().then(
      d => {
        if (!vigente) return
        setDatos(d)
        if (vez > 0) {
          // Un refresco: lo marcado mientras tanto se queda, salvo lo que ya no se ofrece o viene de revisar.
          setElegidas(e => new Set([...e].filter(id => d.subidas.some(s =>
            s.job_id === id && !(s.notas ?? []).some(n => n.tipo === 'revisar')))))
          return
        }
        const deLaFila = d.subidas.find(s => s.job_id === inicial)
        if (!deLaFila) setElegidas(new Set())  // ya no se ofrece: no queda marcada sin casilla
        setTrackers(new Set((deLaFila?.trackers ?? d.trackers).map(t => t.id)))
      },
      e => { if (vigente && vez === 0) setFallo(error(e, 'No se pudieron cargar las subidas.')) },
    )
    return () => { vigente = false }
  }, [inicial, vez])

  const alternar = <T,>(conjunto: Set<T>, valor: T) => {
    const nuevo = new Set(conjunto)
    if (nuevo.has(valor)) nuevo.delete(valor)
    else nuevo.add(valor)
    return nuevo
  }
  const subidas = datos?.subidas ?? []
  // Al cambiar los trackers, lo marcado que pasa a ser de revisar se desmarca: se confirma otra vez a mano.
  const cambiarTracker = (id: string) => {
    const nuevos = alternar(trackers, id)
    const pasanARevisar = subidas.filter(s => !hayQueRevisar(s, trackers) && hayQueRevisar(s, nuevos)).map(s => s.job_id)
    setTrackers(nuevos)
    setElegidas(e => new Set([...e].filter(j => !pasanARevisar.includes(j))))
  }
  const visibles = filtrar(subidas, busca, faltaEn)
  const grupos = agrupar(visibles)
  // Lo que marca «Marcar todas» o la casilla de una serie: lo que revisar se marca una a una.
  const deUnaVez = (lista: readonly SubirTambienCandidata[]) => lista.filter(s => leFaltaEn(s, trackers) && !hayQueRevisar(s, trackers))
  const marcar = (lista: readonly SubirTambienCandidata[], si: boolean) => setElegidas(e => {
    const nuevo = new Set(e)
    for (const s of si ? deUnaVez(lista) : lista) { if (si) nuevo.add(s.job_id); else nuevo.delete(s.job_id) }
    return nuevo
  })
  const todasMarcadas = (lista: readonly SubirTambienCandidata[]) => {
    const marcables = deUnaVez(lista)
    return marcables.length > 0 && marcables.every(s => elegidas.has(s.job_id))
  }
  // Solo se manda lo que le falta a algún tracker marcado.
  const aMandar = subidas.filter(s => elegidas.has(s.job_id) && leFaltaEn(s, trackers)).map(s => s.job_id)
  const porRevisar = visibles.filter(s => leFaltaEn(s, trackers) && hayQueRevisar(s, trackers)).length
  const puede = aMandar.length > 0 && trackers.size > 0 && !enviando
  const enviar = async () => {
    if (!puede) return
    setResultado(null); setFalloEnvio(null)
    setTitulos(Object.fromEntries(subidas.map(s => [s.job_id, s.title || s.nombre])))
    let suma: SubirTambienRespuesta | null = null
    const mandadas: number[] = []
    try {
      for (const tanda of enTandas(aMandar, MAX_ELEMENTOS_LOTE)) {
        setEnviando({ hechas: mandadas.length, total: aMandar.length })
        suma = sumar(suma, await (suma?.lote_id
          ? subirTambien(tanda, [...trackers], suma.lote_id) : subirTambien(tanda, [...trackers])))
        mandadas.push(...tanda)
      }
    } catch (e) {
      setFalloEnvio(error(e, 'No se pudo encolar.'))
    } finally {
      setEnviando(null)
    }
    if (!suma) return
    setResultado(suma)
    if (suma.encolados) {
      // Solo lo enviado: lo que se marcó mientras tanto se queda.
      setElegidas(e => new Set([...e].filter(id => !mandadas.includes(id))))
      setVez(n => n + 1)
      onEncolado(suma.lote_id)
    }
  }

  const fila = (s: SubirTambienCandidata, deSerie: boolean) => {
    const falta = leFaltaEn(s, trackers)
    const revisar = falta && hayQueRevisar(s, trackers)
    return (
      <tr key={s.job_id} className={[deSerie && 'st-de-serie', !falta && 'st-apagada'].filter(Boolean).join(' ') || undefined}>
        <td className="st-celda-casilla">
          <input type="checkbox" checked={elegidas.has(s.job_id) && falta} disabled={!falta || !!enviando}
            aria-label={`Subir también «${s.title || s.nombre}»`}
            onChange={() => setElegidas(c => alternar(c, s.job_id))} />
        </td>
        <td className="st-celda-titulo">
          <div className="st-titulo">{s.title || s.nombre}</div>
          <div className="st-nombre">{s.nombre} · #{s.job_id}</div>
          {revisar && <div className="st-revisar">⚠ Revísala antes de marcarla: no está claro que mejore lo que ya hay.</div>}
          {(s.notas ?? []).map(n => (
            <div key={`${n.tracker}:${n.tipo}`} className={n.tipo === 'revisar' ? 'st-revisar' : 'st-nota'}>{n.texto}</div>
          ))}
        </td>
        <td className="st-celda-fecha">{s.calidad ?? '—'}</td>
        <td>{s.origen.nombre}</td>
        <td>{s.trackers.map(t => t.nombre).join(', ')}</td>
        <td className="st-celda-fecha">{s.finished_at ? formatDate(s.finished_at) : '—'}</td>
      </tr>
    )
  }
  const saltadas = resultado ? saltadasPorMotivo(resultado) : []

  return (
    <Modal titulo="Subir también a otros trackers" onClose={() => { if (!enviando) onClose() }} className="modal-wide st-modal">
      <div className="modal-body">
      <p className="sub-muted sub-t12">{ayudaSubirTambien('el tracker donde ya está')} Elige las subidas: se suben de pocas en pocas, según «Subidas en paralelo».</p>
      {fallo ? <p role="alert">{fallo}</p> : !datos ? <p className="sub-muted">Cargando…</p>
        : datos.trackers.length === 0 ? (
          <p>Pon la clave de N.O.B.S o de Milnueve en Configuración → Otros trackers para subir también a ellos.</p>
        ) : subidas.length === 0 ? (
          <p>No hay subidas completadas que falten en otro tracker.</p>
        ) : (
          <>
            <div className="st-barra">
              <fieldset className="subir-tambien-trackers">
                <legend>Subir a</legend>
                {datos.trackers.map(t => (
                  <label key={t.id}>
                    <input type="checkbox" checked={trackers.has(t.id)} disabled={!!enviando}
                      onChange={() => cambiarTracker(t.id)} />
                    {' '}{t.nombre}
                  </label>
                ))}
              </fieldset>
              <input className="form-input st-buscar" type="search" aria-label="Buscar por título" autoComplete="off"
                placeholder="Buscar…" value={busca} onChange={e => setBusca(e.target.value)} />
              <select className="form-input st-filtro" aria-label="Las que faltan en" value={faltaEn} onChange={e => setFaltaEn(e.target.value)}>
                <option value="">Faltan en cualquiera</option>
                {datos.trackers.map(t => <option key={t.id} value={t.id}>Faltan en {t.nombre}</option>)}
              </select>
            </div>
            {datos.avisos?.map(a => <p key={a} className="sub-muted sub-t12">{a}</p>)}
            <div className="st-tabla-caja">
              <table className="data-table st-tabla">
                <thead>
                  <tr>
                    <th className="st-celda-casilla">
                      <input type="checkbox" aria-label="Marcar todas las que se ven" disabled={!!enviando || deUnaVez(visibles).length === 0}
                        checked={todasMarcadas(visibles)} onChange={e => marcar(visibles, e.target.checked)} />
                    </th>
                    <th>Contenido</th><th>Calidad</th><th>Está en</th><th>Falta en</th><th className="st-celda-fecha">Subida</th>
                  </tr>
                </thead>
                <tbody>
                  {grupos.length === 0 && <tr><td colSpan={6} className="sub-muted">Ninguna con ese filtro.</td></tr>}
                  {grupos.flatMap(g => {
                    if (!g.serie) return [fila(g.subidas[0], false)]
                    const { id, titulo } = g.serie
                    const abierta = !plegadas.has(id)
                    return [
                      <tr key={`serie-${id}`} className="st-serie">
                        <td className="st-celda-casilla">
                          <input type="checkbox" aria-label={`Marcar las de «${titulo}»`} disabled={!!enviando || deUnaVez(g.subidas).length === 0}
                            checked={todasMarcadas(g.subidas)} onChange={e => marcar(g.subidas, e.target.checked)} />
                        </td>
                        <td colSpan={5}>
                          <button type="button" className="st-serie-boton" aria-expanded={abierta} onClick={() => setPlegadas(p => alternar(p, id))}>
                            <IconoDesplegar abierto={abierta} size={12} />
                            <span className="st-titulo">{titulo}</span>
                            <span className="sub-muted sub-t12">
                              {g.subidas.filter(s => elegidas.has(s.job_id)).length} de {g.subidas.length} marcadas
                            </span>
                          </button>
                        </td>
                      </tr>,
                      ...(abierta ? g.subidas.map(s => fila(s, true)) : []),
                    ]
                  })}
                </tbody>
              </table>
            </div>
            <p className="sub-muted sub-t12" role="status">
              {aMandar.length} de {subidas.length} marcadas
              {visibles.length < subidas.length ? ` · ${visibles.length} a la vista` : ''}
              {porRevisar > 0 ? ` · ${porRevisar} por revisar, que se marcan una a una` : ''}
              {aMandar.length > MAX_ELEMENTOS_LOTE ? ` · se encolan de ${MAX_ELEMENTOS_LOTE} en ${MAX_ELEMENTOS_LOTE}, en un solo lote` : ''}
            </p>
          </>
        )}
      <div aria-live="polite" data-testid="subir-tambien-resultado">
        {enviando && <p className="sub-t12">Encolando… {enviando.hechas} de {enviando.total}</p>}
        {falloEnvio && <p className="sub-t12 st-revisar" role="alert">✗ {falloEnvio}</p>}
        {resultado && (
          <div className="detail-card st-resultado">
            <p className="st-titulo">
              {resultado.encolados} en cola{resultado.saltados ? ` · ${resultado.saltados} ${resultado.saltados === 1 ? 'saltada' : 'saltadas'}` : ''}
            </p>
            {saltadas.length > 0 && (
              <ul className="st-saltadas">
                {saltadas.map(([motivo, ids]) => (
                  <li key={motivo}>
                    {motivo} <span className="sub-muted">({[...new Set(ids)].map(id => titulos[id] ?? `#${id}`).join(', ')})</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
      <div className="sub-fila st-pie">
        <button type="button" className="btn btn-secondary" aria-disabled={!!enviando} onClick={() => { if (!enviando) onClose() }}>Cerrar</button>
        <button type="button" className="btn btn-primary" aria-disabled={!puede} onClick={enviar}>
          {enviando ? 'Encolando…' : aMandar.length ? `Subir ${aMandar.length} ${aMandar.length === 1 ? 'subida' : 'subidas'}` : 'Subir'}
        </button>
      </div>
      </div>
    </Modal>
  )
}
