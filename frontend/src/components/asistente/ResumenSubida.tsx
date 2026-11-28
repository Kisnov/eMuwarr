// El paso Resumen: lo que se va a mandar y lo que el catálogo local de cada tracker elegido ya tiene de lo mismo. Es la
// última ocasión de ver una categoría, una pista o un duplicado equivocados, y sirve igual para una película, un pack
// y una tanda de temporadas o capítulos.
import { useId } from 'react'
import { soloA } from '../../utils/elegibilidad'
import { timeAgo } from '../../utils/format'
import { peticionCubre } from '../../utils/seleccionSubida'
import {
  textoCategoria, textoCopia, textoFicheros, textoPistas, tipoDeEnlace, type FilaYaHay, type YaHay,
} from '../../utils/resumenSubida'
import { CasillasTrackers } from './piezas'
import { mergeRemuxTracks } from './RemuxTable'
import type { Asistente } from './useAsistente'
import { useResumen } from './useResumen'

const ALCANCE: Record<string, string> = { movie: 'esta película', season: 'esta temporada', episode: 'este capítulo' }

// `junto`: lo que va al lado de «Lo que se sube» en una tanda (las comprobaciones del elemento elegido en la lista).
export function ResumenSubida({ a, junto }: { a: Asistente; junto?: React.ReactNode }) {
  const {
    item, seasons, episodes, targetId, targetIsSeason, batchQueue, batchIsEpisodes, batchItemTitle,
    preview, seasonDisplayTitle, seasonPlan, fields, remuxPreview, remuxEdits, modoPistasAjuste,
    checks, batchContentChecks, nombresTanda, requestId, preselect,
    anonimoMarcado, personalReleaseMarcado, marcasMixtas, elegirAnonimo, elegirPersonalRelease, opcionesTracker, uploading,
    sources, elegirTipo, trackersParaSubir, trackersElegidos, elegirTracker, destinos, reglas, reglasDe, batchChecksLoading, batchChecksIndex, batchProgreso, batchChecksError,
    batchViewId, setBatchViewId,
    descripcion, escribirDescripcion, descripcionPorTracker, descripcionPropia, editarDescripcionDe,
  } = a
  const esTanda = batchQueue.length > 1
  const destinosElegidos = trackersParaSubir.filter(t => trackersElegidos.includes(t.id))
  // Si eMuwarez no lo admite (sus normas de idioma), se dice junto a su casilla: sale desmarcada de entrada.
  const emuNoLoAdmite = esTanda ? undefined : reglasDe(targetId)?.find(r => r.tracker === 'emu' && !r.permitido)
  const ids = esTanda ? batchQueue : targetId != null ? [targetId] : []
  const fila = (id: number) => [item, ...seasons, ...episodes].find(x => x.id === id)
  const filas = ids.map(fila)
  const objetivo = filas[0]
  const tipo = objetivo?.item_type ?? item.item_type
  // Una petición solo la cubre la subida a su tracker: sin él entre los destinos, nada queda enlazado.
  const aSuTracker = !preselect?.tracker || destinos.some(d => d.id === preselect.tracker)
  // En una tanda, además, solo los que ese tracker admite: lo demás va a otro y no la enlaza.
  const vaASuTracker = (id: number) => !preselect?.tracker
    || (reglasDe(id)?.some(r => r.tracker === preselect.tracker && r.permitido) ?? true)
  const cubiertos = !aSuTracker ? 0 : esTanda
    ? filas.filter(f => !f || (peticionCubre(preselect, f) && vaASuTracker(f.id))).length
    : requestId != null && (!objetivo || peticionCubre(preselect, objetivo)) ? 1 : 0

  const { yaHayEn, peticion } = useResumen({
    ids, trackers: destinos, requestId, cubiertos,
    // Un fichero o un pack: lo que irá en el nombre; una tanda lleva el de cada elemento.
    tuya: esTanda ? undefined : { resolution: fields.resolution, source: fields.source },
    alcance: esTanda ? null : ALCANCE[tipo] ?? 'este contenido',
  })

  // Pistas: con un fichero suelto, las del plan y lo editado a mano; en un pack o una tanda, el ajuste.
  const pistasDelFichero = !esTanda && !targetIsSeason && remuxPreview
  const aMano = Object.keys(remuxEdits).length
  const cambian = pistasDelFichero
    ? mergeRemuxTracks(remuxPreview, remuxEdits).filter(t => t.changed || remuxEdits[t.id]).length
    : null
  const modo = pistasDelFichero ? remuxPreview.track_mode : modoPistasAjuste
  const enlace = tipoDeEnlace(esTanda ? [...batchContentChecks.values()].flatMap(c => c.checks) : checks?.checks)
  const copia = textoCopia(enlace, modo)

  const nombre = targetIsSeason ? seasonDisplayTitle : preview?.torrent_name
  // El nombre del torrent de cada elemento de una tanda: el de un pack lo dan sus comprobaciones, el de un capítulo
  // su nomenclatura. undefined mientras se calcula; null si no hay (comprobación fallida o nomenclatura bloqueada).
  const nombreDeLaTanda = (id: number): string | null | undefined => {
    if (batchIsEpisodes) return nombresTanda.get(id)
    const c = batchContentChecks.get(id)
    return c ? c.nombre ?? null : undefined
  }
  // Mientras no hay nombre: el pack que se comprueba ahora dice por qué capítulo va; los de después, que esperan; y si
  // la pasada se cortó, que se quedó sin comprobar.
  const esperaDeLaTanda = (id: number): string | undefined => {
    if (batchIsEpisodes) return undefined
    if (!batchChecksLoading) return batchChecksError ? 'Sin comprobar' : undefined
    if (batchQueue[batchChecksIndex] !== id) return 'En cola'
    return batchProgreso?.id === id && batchProgreso.total > 0
      ? `Calculando el nombre… capítulo ${Math.min(batchProgreso.done + 1, batchProgreso.total)} de ${batchProgreso.total}`
      : undefined
  }
  // Sin un tipo que eMuwarez conozca no se sube (la comprobación «tipo»): aquí se elige, con el Source.
  const tipoDesconocido = !esTanda && checks?.checks.some(c => c.id === 'tipo' && c.status === 'fail')
  const idTitulo = useId()
  const idDatos = useId()
  const datos = (
    <dl className="asist-datos">
      <dt>Ficheros</dt>
      <dd>{textoFicheros({
        esPack: targetIsSeason && !esTanda, capitulosEnPack: seasonPlan?.episodes.length,
        elementos: esTanda ? batchQueue.length : 1, capitulos: batchIsEpisodes,
        bytes: filas.reduce((suma, f) => suma + (f?.size_bytes ?? 0), 0) || null,
      })}</dd>
      <dt>Categoría</dt>
      <dd>{textoCategoria(tipo !== 'movie', esTanda ? null : fields.source, esTanda ? null : fields.resolution)}</dd>
      {tipoDesconocido && (
        <>
          <dt>Tipo</dt>
          <dd className="asist-aviso-dato">
            <select className="form-input form-select" aria-label="Tipo de la copia" value="" disabled={uploading}
              onChange={e => elegirTipo(e.target.value)}>
              <option value="" disabled>No se sabe: elige el Source…</option>
              {sources.map(s => <option key={s.code} value={s.code}>{s.label}</option>)}
            </select>
            <span className="asist-dato-nota">El tipo de eMuwarez sale del Source, que también va en el nombre.</span>
          </dd>
        </>
      )}
      {/* Solo con otro tracker con clave. Cambiar el primero rehace las comprobaciones de la tanda: no mientras se hacen. */}
      {trackersParaSubir.length > 1 && (
        <>
          <dt>Trackers</dt>
          <dd>
            <CasillasTrackers trackers={trackersParaSubir} elegidos={trackersElegidos} onElegir={elegirTracker}
              disabled={uploading || (esTanda && batchChecksLoading)} />
            {emuNoLoAdmite && (
              <span className="asist-dato-nota asist-aviso-dato">eMuwarez: ✗ no lo admite. {emuNoLoAdmite.motivo}</span>
            )}
            {/* Las normas de idioma de cada otro tracker (las de eMuwarez van en las comprobaciones). */}
            {esTanda ? (
              <span className="asist-dato-nota">
                Las comprobaciones de cada uno son las del primero que lo admite; lo que otro no admita se salta solo
                para él.
              </span>
            ) : trackersParaSubir.filter(t => t.id !== 'emu').map(t => {
              const r = reglas.get(t.id)
              return (
                <span key={t.id} className={`asist-dato-nota${r && !r.permitido ? ' asist-aviso-dato' : ''}`}>
                  {t.nombre}: {r ? `${r.permitido ? '✓' : '✗'} ${r.motivo}` : 'comprobando sus normas de idioma…'}
                </span>
              )
            })}
            <span className="asist-dato-nota">
              {trackersElegidos.length === 0
                ? 'Elige al menos uno.'
                : 'Una subida por tracker, una detrás de otra, con el mismo fichero y el mismo nombre.'}
            </span>
          </dd>
        </>
      )}
      {/* Una subida suelta: la tanda no lleva descripción propia. */}
      {!esTanda && (
        <>
          <dt>Descripción</dt>
          <dd>
            <textarea className="form-input asist-descripcion" rows={4} value={descripcion} disabled={uploading}
              maxLength={30000} aria-label="Descripción propia (BBCode)" placeholder="[b]Notas del encode[/b]…"
              onChange={e => escribirDescripcion(e.target.value)} />
            <span className="asist-dato-nota">
              BBCode opcional: va tras el tráiler y antes de las capturas y la firma
              {destinosElegidos.length > 1 ? ', la misma en todos los trackers.' : '.'}
            </span>
            {destinosElegidos.length > 1 && destinosElegidos.map(t => (
              <span key={t.id} className="asist-descripcion-tracker">
                <label className="asist-casilla">
                  <input type="checkbox" checked={t.id in descripcionPorTracker} disabled={uploading}
                    onChange={e => descripcionPropia(t.id, e.target.checked)} />
                  Otra para {t.nombre}
                </label>
                {t.id in descripcionPorTracker && (
                  <textarea className="form-input asist-descripcion" rows={4} value={descripcionPorTracker[t.id]}
                    disabled={uploading} maxLength={30000} aria-label={`Descripción para ${t.nombre}`}
                    onChange={e => editarDescripcionDe(t.id, e.target.value)} />
                )}
              </span>
            ))}
          </dd>
        </>
      )}
      <dt>Petición</dt>
      <dd className={peticion?.aviso ? 'asist-aviso-dato' : undefined}>{peticion?.texto ?? '…'}</dd>
      <dt>Pistas</dt>
      <dd>{textoPistas(modo, cambian, pistasDelFichero ? aMano : 0)}</dd>
      <dt>Copia</dt>
      <dd>
        {copia.texto}
        {copia.nota && <span className="asist-dato-nota">{copia.nota}</span>}
      </dd>
      <dt>Marcas</dt>
      <dd>
        <span className="asist-marcas">
          <label className="asist-casilla">
            <input type="checkbox" checked={anonimoMarcado} disabled={uploading}
              ref={el => { if (el) el.indeterminate = opcionesTracker.anonimo === null && marcasMixtas.anonimo }}
              onChange={e => elegirAnonimo(e.target.checked)} />
            Anónimo
          </label>
          <label className="asist-casilla">
            <input type="checkbox" checked={personalReleaseMarcado} disabled={uploading}
              ref={el => { if (el) el.indeterminate = opcionesTracker.personalRelease === null && marcasMixtas.personalRelease }}
              onChange={e => elegirPersonalRelease(e.target.checked)} />
            Personal release
          </label>
        </span>
        <span className="asist-dato-nota">
          {!esTanda && !marcasMixtas.anonimo && !marcasMixtas.personalRelease
            ? 'De entrada, lo que tenga marcado el grupo en Configuración; aquí cambia solo esta subida.'
            : opcionesTracker.anonimo === null && opcionesTracker.personalRelease === null
            ? 'Sin tocarlas, cada subida lleva lo que tenga marcado su grupo en Configuración para su tracker.'
            : 'Lo que cambies aquí vale para todas estas subidas; lo que no toques sigue al grupo de cada una.'}
        </span>
      </dd>
    </dl>
  )
  const yaHay = (
    // Uno por tracker elegido, uno debajo de otro.
    <div className="asist-resumen-yahay">
      {destinos.map(t => <PanelYaHay key={t.id} tracker={t.nombre} yaHay={yaHayEn(t.id)} />)}
    </div>
  )
  if (esTanda) {
    const elegida = batchViewId ?? batchQueue[0]
    return (
      <div className="asist-resumen asist-resumen-tanda">
        <section className="detail-card asist-panel" aria-labelledby={idTitulo}>
          <h3 className="asist-panel-titulo" id={idTitulo}>Lo que se sube</h3>
          {/* Una fila por elemento; la elegida es de la que se enseñan las comprobaciones, al lado. */}
          <div className="asist-tabla-caja">
            {/* Los roles van escritos: en estrecho las filas se apilan con CSS y el navegador dejaría de verla como tabla. */}
            <table role="table" className="asist-tabla asist-tabla-tanda">
              <caption className="solo-lector">
                {batchIsEpisodes ? 'Capítulos de la tanda' : 'Temporadas de la tanda'}, con el nombre de su torrent
              </caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" className="asist-th asist-th-estado" scope="col"><span className="solo-lector">Estado</span></th>
                  <th role="columnheader" className="asist-th" scope="col">{batchIsEpisodes ? 'Capítulo' : 'Temporada'}</th>
                  <th role="columnheader" className="asist-th" scope="col">Nombre del torrent</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {batchQueue.map(id => {
                  const nombreSuyo = nombreDeLaTanda(id)
                  const comprobado = batchContentChecks.get(id)
                  // A cuáles de los elegidos va, si alguno no lo admite.
                  const solo = soloA(destinos, reglasDe(id))
                  const seSalta = !batchChecksLoading && comprobado?.ready === false
                  // El estado sale de sus comprobaciones, no de tener nombre: el de un capítulo llega antes que ellas.
                  // Sin nombre (nomenclatura bloqueada) no se encola aunque las pase.
                  const estado = nombreSuyo === null || comprobado?.ready === false ? 'mal'
                    : comprobado?.ready === true ? 'ok' : 'espera'
                  return (
                    <tr
                      role="row" key={id} className={`asist-fila asist-fila-tanda${id === elegida ? ' asist-fila-elegida' : ''}`}
                      onClick={() => setBatchViewId(id)}
                    >
                      <td role="cell" className={`asist-celda-tanda asist-celda-estado asist-estado-${estado}`}>
                        <b aria-hidden="true">{estado === 'ok' ? '✓' : estado === 'mal' ? '✗' : '…'}</b>
                        <b className="solo-lector">{estado === 'ok' ? 'Lista' : estado === 'mal' ? 'No se subirá' : 'Sin comprobar aún'}</b>
                      </td>
                      <td role="cell" className="asist-celda-tanda">
                        <button type="button" className="asist-lista-boton" aria-current={id === elegida ? 'true' : undefined}>
                          <span className="asist-lista-titulo">{batchItemTitle(id)}</span>
                        </button>
                      </td>
                      <td role="cell" className="asist-celda-tanda">
                        <NombreDeLaTanda nombre={nombreSuyo} espera={esperaDeLaTanda(id)} />
                        {/* Con nombre pero sin pasar sus comprobaciones: se salta, y aquí se ve cuál es. */}
                        {seSalta && nombreSuyo && <span className="asist-lista-nombre asist-lista-bloqueo">✗ No se subirá</span>}
                        {solo && <span className="asist-dato-nota asist-aviso-dato">Solo a {solo}</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
        <div className="asist-resumen-lado">
          {junto}
          <section className="detail-card asist-panel" aria-labelledby={idDatos}>
            <h3 className="asist-panel-titulo" id={idDatos}>Datos de la subida</h3>
            {datos}
          </section>
          {yaHay}
        </div>
      </div>
    )
  }
  return (
    <div className="asist-resumen">
      <section className="detail-card asist-panel" aria-labelledby={idTitulo}>
        <h3 className="asist-panel-titulo" id={idTitulo}>Lo que se sube</h3>
        <p className="asist-nombre-torrent" translate="no">{nombre || '—'}</p>
        {datos}
      </section>
      {junto}
      {yaHay}
    </div>
  )
}

function PanelYaHay({ tracker, yaHay }: { tracker: string; yaHay: YaHay }) {
  const id = useId()
  return (
    <section className="detail-card asist-panel" aria-labelledby={id}>
      <h3 className="asist-panel-titulo" id={id}>En {tracker} ya hay</h3>
      <YaHayEn tracker={tracker} yaHay={yaHay} />
      {yaHay.estado === 'listo' && (
        <p className="asist-nota-catalogo">
          Del catálogo local, sincronizado {timeAgo(yaHay.sincronizado)}. No cuenta como permiso: revisa las reglas de trumps.
        </p>
      )}
    </section>
  )
}

// El nombre del torrent de un elemento de la tanda, bajo su título.
export function NombreDeLaTanda({ nombre, espera }: { nombre: string | null | undefined; espera?: string }) {
  if (nombre === undefined) return <span className="asist-lista-nombre asist-lista-espera">{espera ?? 'Calculando el nombre…'}</span>
  if (nombre === null) return <span className="asist-lista-nombre asist-aviso-dato">Sin nombre: este elemento no se podrá subir</span>
  return <span className="asist-lista-nombre" translate="no">{nombre}</span>
}

function YaHayEn({ tracker, yaHay }: { tracker: string; yaHay: YaHay }) {
  if (yaHay.estado === 'cargando') {
    return <p className="asist-t12 text-muted"><span className="spinner asist-spinner-12" /> Mirando el catálogo local…</p>
  }
  if (yaHay.estado === 'error') return <p className="asist-t13">No se pudo leer el catálogo local.</p>
  if (yaHay.estado === 'sin-catalogo') {
    return (
      <p className="asist-t13">
        {tracker === 'eMuwarez'
          ? 'Sin catálogo local: sincroniza con eMuwarez para saber si ya está.'
          : `Sin catálogo local de ${tracker}: se lee al sincronizar el de eMuwarez.`}
      </p>
    )
  }
  const { filas, sinNada, total, conclusion } = yaHay
  return (
    <>
      {filas.length === 0 ? (
        <p className="asist-t13">Nada de esto está en {tracker} todavía.</p>
      ) : (
        <>
        {conclusion && (
          <p className={`asist-t13${conclusion.clase ? ` asist-veredicto asist-veredicto-${conclusion.clase}` : ''}`}
            role="status" data-testid="conclusion-duplicados">
            {conclusion.texto}
          </p>
        )}
        <div className="asist-tabla-caja asist-tabla-caja-yahay">
          <table className="asist-tabla asist-tabla-yahay">
            <caption className="solo-lector">Torrents de {tracker} del mismo contenido</caption>
            <thead>
              <tr>
                <th className="asist-th" scope="col">Torrent</th>
                <th className="asist-th" scope="col">Calidad</th>
                <th className="asist-th" scope="col">Lo tuyo</th>
              </tr>
            </thead>
            <tbody>
              {filas.map(f => <FilaDuplicado key={f.clave} f={f} />)}
            </tbody>
          </table>
        </div>
        </>
      )}
      {total > 1 && sinNada > 0 && (
        <p className="asist-t12 text-muted asist-mt-10">{sinNada} de {total} no están en {tracker}.</p>
      )}
    </>
  )
}

function FilaDuplicado({ f }: { f: FilaYaHay }) {
  return (
    <tr className="asist-fila">
      <td className="asist-celda-yahay asist-romper">{f.nombre}</td>
      <td className="asist-celda-yahay asist-sin-salto">{f.calidad || '—'}</td>
      <td className={`asist-celda-yahay asist-veredicto${f.veredicto ? ` asist-veredicto-${f.veredicto}` : ''}`}>
        {f.veredicto ?? '—'}
      </td>
    </tr>
  )
}
