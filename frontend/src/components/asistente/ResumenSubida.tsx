// El paso Resumen: lo que se va a mandar y lo que el catálogo local de cada tracker elegido ya tiene de lo mismo. Es la
// última ocasión de ver una categoría, una pista o un duplicado equivocados, y sirve igual para una película, un pack
// y una tanda de temporadas o capítulos.
import { useEffect, useId, useRef, useState, type DragEvent } from 'react'
import { t } from "../../i18n"
import { destinosQueAdmiten, withOwnName, soloA } from '../../utils/elegibilidad'
import { validateSummary } from '../../utils/trackerValidation'
import { timeAgo } from '../../utils/format'
import { peticionCubre } from '../../utils/seleccionSubida'
import {
  textoCategoria, textoCopia, textoFicheros, textoPistas, tipoDeEnlace, type FilaYaHay, type YaHay,
} from '../../utils/resumenSubida'
import { CasillasTrackers } from './piezas'
import { mergeRemuxTracks } from './RemuxTable'
import type { Asistente } from './useAsistente'
import { useResumen } from './useResumen'

const ALCANCE: Record<string, string> = { movie: t('esta película'), season: t('esta temporada'), episode: t('este capítulo') }

const VEREDICTO = { mejor: t('mejor'), igual: t('igual'), peor: t('peor') }

// The longest description the Resumen takes (its textarea's maxLength) and the files it loads one from.
const MAX_DESCRIPCION = 30000
const ARCHIVO_DESCRIPCION = /\.(txt|md|markdown)$/i

// A dragged item that carries files (not text dragged from the page).
const traeArchivos = (e: DragEvent) => Array.from(e.dataTransfer.types).includes('Files')

// `junto`: lo que va al lado de «Lo que se sube» en una tanda (las comprobaciones del elemento elegido en la lista).
export function ResumenSubida({ a, junto }: { a: Asistente; junto?: React.ReactNode }) {
  const {
    item, seasons, episodes, targetId, targetIsSeason, batchQueue, batchIsEpisodes, batchItemLabel,
    preview, seasonDisplayTitle, seasonPlan, fields, remuxPreview, remuxEdits, modoPistasAjuste,
    checks, batchContentChecks, nombresTanda, requestId, preselect,
    anonimoMarcado, personalReleaseMarcado, marcasMixtas, elegirAnonimo, elegirPersonalRelease, opcionesTracker, uploading,
    sources, elegirTipo, trackersParaSubir, trackersElegidos, elegirTracker, destinos, reglas, reglasDe, batchChecksLoading, batchEnCurso, batchProgreso, batchChecksError,
    batchViewId, setBatchViewId,
    descripcion, escribirDescripcion, descripcionPorTracker, descripcionPropia, editarDescripcionDe,
    trailer, editTrailer, trailerInvalid,
  } = a
  const signatureOption = (id = '', name = '') => (
    <label className="asist-casilla">
      <input type="checkbox" checked={a.signedDescriptions.includes(id)} disabled={uploading}
        onChange={e => a.markSigned(id, e.target.checked)} />
      {id ? t('Incluye mi firma personal en {tracker}', { tracker: name }) : t('Incluye mi firma personal')}
    </label>
  )
  const esTanda = batchQueue.length > 1
  const destinosElegidos = trackersParaSubir.filter(d => trackersElegidos.includes(d.id))
  // «Cargar archivo» and dropping a .txt/.md on the box: its text goes after what the box already has (the template).
  const archivoRef = useRef<HTMLInputElement>(null)
  const [errorArchivo, setErrorArchivo] = useState<string | null>(null)
  const [soltando, setSoltando] = useState(false)
  // The box as it is now: what was typed while the file was being read is kept.
  const descripcionActual = useRef(descripcion)
  descripcionActual.current = descripcion
  // A read still pending when the Resumen goes or moves to another item is dropped: its text belongs to the old one.
  const lectura = useRef(0)
  useEffect(() => () => { lectura.current++ }, [targetId, esTanda])
  const noCabe = () => t('No cabe: la descripción pasaría de {max} caracteres.', { max: MAX_DESCRIPCION.toLocaleString() })
  const cargarArchivo = async (archivo: File | undefined) => {
    setErrorArchivo(null)
    if (!archivo) return
    if (!ARCHIVO_DESCRIPCION.test(archivo.name)) {
      setErrorArchivo(t('Solo se cargan archivos .txt o .md.'))
      return
    }
    // A UTF-8 character takes at most 4 bytes: a bigger file can't fit, and isn't read at all.
    if (archivo.size > MAX_DESCRIPCION * 4) {
      setErrorArchivo(noCabe())
      return
    }
    const esta = ++lectura.current
    let texto: string
    try {
      texto = (await archivo.text()).replace(/\r\n?/g, '\n').trim()
    } catch {
      if (esta === lectura.current) setErrorArchivo(t('No se pudo leer el archivo.'))
      return
    }
    if (esta !== lectura.current) return
    const antes = descripcionActual.current
    const junto = antes.trim() ? `${antes.trimEnd()}\n\n${texto}` : texto
    if (junto.length > MAX_DESCRIPCION) {
      setErrorArchivo(noCabe())
      return
    }
    escribirDescripcion(junto)
  }
  // The chosen trackers that take their own name, not the one shown here (eMuwarez's).
  const nombrePropio = withOwnName(destinosElegidos)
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
    alcance: esTanda ? null : ALCANCE[tipo] ?? t('este contenido'),
  })

  // Pistas: con un fichero suelto, las del plan y lo editado a mano; en un pack o una tanda, el ajuste.
  const pistasDelFichero = !esTanda && !targetIsSeason && remuxPreview
  const aMano = Object.keys(remuxEdits).length
  const cambian = pistasDelFichero
    ? mergeRemuxTracks(remuxPreview, remuxEdits).filter(p => p.changed || remuxEdits[p.id]).length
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
  // Mientras no hay nombre: los packs que se comprueban ahora dicen por qué capítulo van; los demás, que esperan; y si
  // la pasada se cortó, que se quedó sin comprobar.
  const esperaDeLaTanda = (id: number): string | undefined => {
    if (batchIsEpisodes) return undefined
    if (!batchChecksLoading) return batchChecksError ? t('Sin comprobar') : undefined
    if (!batchEnCurso.has(id)) return t('En cola')
    const va = batchProgreso.get(id)
    return va && va.total > 0
      ? t('Calculando el nombre… capítulo {n} de {total}', { n: Math.min(va.done + 1, va.total), total: va.total })
      : undefined
  }
  // Sin un tipo que eMuwarez conozca no se sube (la comprobación «tipo»): aquí se elige, con el Source.
  const tipoDesconocido = !esTanda && checks?.checks.some(c => c.id === 'tipo' && c.status === 'fail')
  const elegida = batchViewId ?? batchQueue[0]
  const targets = esTanda ? destinosQueAdmiten(destinos, reglasDe(elegida)) : destinos
  const reports = targets.map(d => ({
    tracker: d,
    ...validateSummary(d, esTanda ? nombreDeLaTanda(elegida) : nombre, a.descripcionDe(d.id),
      esTanda ? (batchIsEpisodes ? 'episode' : 'season') : tipo, esTanda ? '' : trailer,
      fields.title || seasonPlan?.series_title || item.title),
  })).filter(r => r.problems.length || r.checks.length || r.passed.length)
  const idTitulo = useId()
  const idDatos = useId()
  const datos = (
    <dl className="asist-datos">
      <dt>{t('Ficheros')}</dt>
      <dd>{textoFicheros({
        esPack: targetIsSeason && !esTanda, capitulosEnPack: seasonPlan?.episodes.length,
        elementos: esTanda ? batchQueue.length : 1, capitulos: batchIsEpisodes,
        bytes: filas.reduce((suma, f) => suma + (f?.size_bytes ?? 0), 0) || null,
      })}</dd>
      <dt>{t('Categoría')}</dt>
      <dd>{textoCategoria(tipo !== 'movie', esTanda ? null : fields.source, esTanda ? null : fields.resolution)}</dd>
      {tipoDesconocido && (
        <>
          <dt>{t('Tipo')}</dt>
          <dd className="asist-aviso-dato">
            <select className="form-input form-select" aria-label={t('Tipo de la copia')} value="" disabled={uploading}
              onChange={e => elegirTipo(e.target.value)}>
              <option value="" disabled>{t('No se sabe: elige el Source…')}</option>
              {sources.map(s => <option key={s.code} value={s.code}>{s.label}</option>)}
            </select>
            <span className="asist-dato-nota">{t('El tipo de eMuwarez sale del Source, que también va en el nombre.')}</span>
          </dd>
        </>
      )}
      {/* Solo con otro tracker con clave. Cambiar el primero rehace las comprobaciones de la tanda: no mientras se hacen. */}
      {trackersParaSubir.length > 1 && (
        <>
          <dt>{t('Trackers')}</dt>
          <dd>
            <CasillasTrackers trackers={trackersParaSubir} elegidos={trackersElegidos} onElegir={elegirTracker}
              disabled={uploading || (esTanda && batchChecksLoading)} />
            {emuNoLoAdmite && (
              <span className="asist-dato-nota asist-aviso-dato">{t('eMuwarez: ✗ no lo admite. {motivo}', { motivo: emuNoLoAdmite.motivo })}</span>
            )}
            {/* Las normas de idioma de cada otro tracker (las de eMuwarez van en las comprobaciones). */}
            {esTanda ? (
              <span className="asist-dato-nota">
                {t('Las comprobaciones de cada uno son las del primero que lo admite; lo que otro no admita se salta solo para él.')}
              </span>
            ) : trackersParaSubir.filter(d => d.id !== 'emu').map(d => {
              const r = reglas.get(d.id)
              return (
                <span key={d.id} className={`asist-dato-nota${r && !r.permitido ? ' asist-aviso-dato' : ''}`}>
                  {d.nombre}: {r ? `${r.permitido ? '✓' : '✗'} ${r.motivo}` : t('comprobando sus normas de idioma…')}
                </span>
              )
            })}
            <span className="asist-dato-nota">
              {trackersElegidos.length === 0
                ? t('Elige al menos uno.')
                : nombrePropio
                ? t('Una subida por tracker, una detrás de otra, con el mismo fichero. En {list} el nombre lo pone Uploadrr con las normas de ese tracker: no es el de arriba.', { list: nombrePropio })
                : t('Una subida por tracker, una detrás de otra, con el mismo fichero y el mismo nombre.')}
            </span>
          </dd>
        </>
      )}
      {/* Una subida suelta: la tanda no lleva descripción propia. */}
      {!esTanda && (
        <>
          <dt>{t('Descripción')}</dt>
          <dd>
            <textarea className={`form-input asist-descripcion${soltando ? ' asist-descripcion-soltando' : ''}`} rows={4}
              value={descripcion} disabled={uploading} maxLength={MAX_DESCRIPCION} aria-label={t('Descripción propia (BBCode)')}
              placeholder={t('[b]Notas del encode[/b]…')} onChange={e => escribirDescripcion(e.target.value)}
              onDragOver={e => { if (!uploading && traeArchivos(e)) { e.preventDefault(); setSoltando(true) } }}
              onDragLeave={() => setSoltando(false)}
              onDrop={e => {
                setSoltando(false)
                if (uploading || !traeArchivos(e)) return
                e.preventDefault()
                void cargarArchivo(e.dataTransfer.files[0])
              }} />
            {signatureOption()}
            <span className="asist-descripcion-archivo">
              <input ref={archivoRef} type="file" accept=".txt,.md,.markdown,text/plain,text/markdown" hidden
                onChange={e => { void cargarArchivo(e.target.files?.[0]); e.target.value = '' }} />
              <button type="button" className="btn btn-secondary btn-sm" disabled={uploading}
                onClick={() => archivoRef.current?.click()}>{t('Cargar archivo')}</button>
              <span className="asist-dato-nota">{t('o suelta un .txt o .md sobre el cuadro: se añade tras lo que ya hay.')}</span>
            </span>
            {errorArchivo && <span className="asist-dato-nota asist-aviso-dato" role="alert">{errorArchivo}</span>}
            <span className="asist-dato-nota">
              {destinosElegidos.length > 1
                ? t('BBCode opcional: va tras el tráiler y antes de las capturas y la firma, la misma en todos los trackers.')
                : t('BBCode opcional: va tras el tráiler y antes de las capturas y la firma.')}
            </span>
            {destinosElegidos.length > 1 && destinosElegidos.map(d => (
              <span key={d.id} className="asist-descripcion-tracker">
                <label className="asist-casilla">
                  <input type="checkbox" checked={d.id in descripcionPorTracker} disabled={uploading}
                    onChange={e => descripcionPropia(d.id, e.target.checked)} />
                  {t('Otra para {tracker}', { tracker: d.nombre })}
                </label>
                {d.id in descripcionPorTracker && (
                  <>
                    <textarea className="form-input asist-descripcion" rows={4} value={descripcionPorTracker[d.id]}
                      disabled={uploading} maxLength={30000} aria-label={t('Descripción para {tracker}', { tracker: d.nombre })}
                      onChange={e => editarDescripcionDe(d.id, e.target.value)} />
                    {signatureOption(d.id, d.nombre)}
                  </>
                )}
              </span>
            ))}
          </dd>
          <dt>{t('Tráiler')}</dt>
          <dd>
            <input type="url" className="form-input" value={trailer} disabled={uploading} maxLength={500}
              aria-label={t('Enlace de YouTube del tráiler')} aria-invalid={trailerInvalid || undefined}
              placeholder="https://www.youtube.com/watch?v=…" onChange={e => editTrailer(e.target.value)} />
            <span className={`asist-dato-nota${trailerInvalid ? ' asist-aviso-dato' : ''}`}>
              {trailerInvalid
                ? t('No es un enlace de YouTube: corrígelo o bórralo para subir.')
                : t('Opcional: sustituye al de TMDb. Vacío, va el de TMDb (o el de AniList en el anime), si tienen.')}
            </span>
          </dd>
        </>
      )}
      {/* Only the trackers with something to look at; what is already wrong comes first and stands out. */}
      {reports.length > 0 && (
        <>
          <dt>{t('Nombre y descripción')}</dt>
          <dd>
            {esTanda && <strong>{batchItemLabel(elegida)}</strong>}
            {reports.map(report => (
              <span className="asist-dato-nota" key={report.tracker.id}>
                <strong>{report.tracker.nombre}</strong>{' ·'}
                {report.problems.length > 0 && <span className="asist-aviso-dato"> ⚠ {report.problems.join(' ')}</span>}
                {report.checks.length > 0 && ` ${report.checks.join(' ')}`}
                {report.passed.length > 0 && ` ✓ ${report.passed.join(' ')}`}
              </span>
            ))}
          </dd>
        </>
      )}
      <dt>{t('Petición')}</dt>
      <dd className={peticion?.aviso ? 'asist-aviso-dato' : undefined}>{peticion?.texto ?? '…'}</dd>
      <dt>{t('Pistas')}</dt>
      <dd>{textoPistas(modo, cambian, pistasDelFichero ? aMano : 0)}</dd>
      <dt>{t('Copia')}</dt>
      <dd>
        {copia.texto}
        {copia.nota && <span className="asist-dato-nota">{copia.nota}</span>}
      </dd>
      <dt>{t('Marcas')}</dt>
      <dd>
        <span className="asist-marcas">
          <label className="asist-casilla">
            <input type="checkbox" checked={anonimoMarcado} disabled={uploading}
              ref={el => { if (el) el.indeterminate = opcionesTracker.anonimo === null && marcasMixtas.anonimo }}
              onChange={e => elegirAnonimo(e.target.checked)} />
            {t('Anónimo')}
          </label>
          <label className="asist-casilla">
            <input type="checkbox" checked={personalReleaseMarcado} disabled={uploading}
              ref={el => { if (el) el.indeterminate = opcionesTracker.personalRelease === null && marcasMixtas.personalRelease }}
              onChange={e => elegirPersonalRelease(e.target.checked)} />
            {t('Personal release')}
          </label>
        </span>
        <span className="asist-dato-nota">
          {!esTanda && !marcasMixtas.anonimo && !marcasMixtas.personalRelease
            ? t('De entrada, lo que tenga marcado el grupo en Configuración; aquí cambia solo esta subida.')
            : opcionesTracker.anonimo === null && opcionesTracker.personalRelease === null
            ? t('Sin tocarlas, cada subida lleva lo que tenga marcado su grupo en Configuración para su tracker.')
            : t('Lo que cambies aquí vale para todas estas subidas; lo que no toques sigue al grupo de cada una.')}
        </span>
      </dd>
    </dl>
  )
  const yaHay = (
    // Uno por tracker elegido, uno debajo de otro.
    <div className="asist-resumen-yahay">
      <PanelesYaHay items={destinos.map(d => ({ id: d.id, tracker: d.nombre, esEmu: d.id === 'emu', yaHay: yaHayEn(d.id) }))} />
    </div>
  )
  if (esTanda) {
    // Written in reading order, the same at every width: what is already there (the duplicate check), the checks (the
    // batch-wide ones first, where a failure usually is), the list and last the upload's data. From 900 px of sheet the
    // grid sets the checks beside the list, row by row, without changing that order.
    return (
      <div className="asist-resumen asist-resumen-tanda">
        {yaHay}
        {junto}
        <section className="detail-card asist-panel asist-resumen-lista" aria-labelledby={idTitulo}>
          <h3 className="asist-panel-titulo" id={idTitulo}>{t('Lo que se sube')}</h3>
          {/* Una fila por elemento; la elegida es de la que se enseñan las comprobaciones, al lado. */}
          <div className="asist-tabla-caja">
            {/* Los roles van escritos: en estrecho las filas se apilan con CSS y el navegador dejaría de verla como tabla. */}
            <table role="table" className="asist-tabla asist-tabla-tanda">
              <caption className="solo-lector">
                {batchIsEpisodes ? t('Capítulos de la tanda, con el nombre de su torrent') : t('Temporadas de la tanda, con el nombre de su torrent')}
              </caption>
              <thead role="rowgroup">
                <tr role="row">
                  <th role="columnheader" className="asist-th asist-th-estado" scope="col"><span className="solo-lector">{t('Estado')}</span></th>
                  <th role="columnheader" className="asist-th" scope="col">{batchIsEpisodes ? t('Capítulo') : t('Temporada')}</th>
                  <th role="columnheader" className="asist-th" scope="col">{t('Nombre del torrent')}</th>
                </tr>
              </thead>
              <tbody role="rowgroup">
                {batchQueue.map(id => {
                  const nombreSuyo = nombreDeLaTanda(id)
                  const comprobado = batchContentChecks.get(id)
                  // A cuáles de los elegidos va, si alguno no lo admite.
                  const solo = soloA(destinos, reglasDe(id))
                  const seSalta = !batchChecksLoading && comprobado?.ready === false
                  // El estado sale de sus comprobaciones: sin ellas aún no se sabe, tenga nombre o no (el de un capítulo
                  // llega antes). Con ellas pasadas, sin nombre (nomenclatura bloqueada) tampoco se encola.
                  const estado = !comprobado ? 'espera' : comprobado.ready && nombreSuyo !== null ? 'ok' : 'mal'
                  return (
                    <tr
                      role="row" key={id} className={`asist-fila asist-fila-tanda${id === elegida ? ' asist-fila-elegida' : ''}`}
                      onClick={() => setBatchViewId(id)}
                    >
                      <td role="cell" className={`asist-celda-tanda asist-celda-estado asist-estado-${estado}`}>
                        <b aria-hidden="true">{estado === 'ok' ? '✓' : estado === 'mal' ? '✗' : '…'}</b>
                        <b className="solo-lector">{estado === 'ok' ? t('Lista') : estado === 'mal' ? t('No se subirá') : t('Sin comprobar aún')}</b>
                      </td>
                      <td role="cell" className="asist-celda-tanda">
                        <button type="button" className="asist-lista-boton" aria-current={id === elegida ? 'true' : undefined}>
                          <span className="asist-lista-titulo">{batchItemLabel(id)}</span>
                        </button>
                      </td>
                      <td role="cell" className="asist-celda-tanda">
                        <NombreDeLaTanda nombre={nombreSuyo} espera={esperaDeLaTanda(id)} />
                        {/* Con nombre pero sin pasar sus comprobaciones: se salta, y aquí se ve cuál es. */}
                        {seSalta && nombreSuyo && <span className="asist-lista-nombre asist-lista-bloqueo">{t('✗ No se subirá')}</span>}
                        {solo && <span className="asist-dato-nota asist-aviso-dato">{t('Solo a {tracker}', { tracker: solo })}</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
        <section className="detail-card asist-panel asist-resumen-datos" aria-labelledby={idDatos}>
          <h3 className="asist-panel-titulo" id={idDatos}>{t('Datos de la subida')}</h3>
          {datos}
        </section>
      </div>
    )
  }
  // «En eMuwarez ya hay» first, in the DOM too: a screen reader hears the duplicate/trump conclusion before the form.
  return (
    <div className="asist-resumen">
      {yaHay}
      <section className="detail-card asist-panel" aria-labelledby={idTitulo}>
        <h3 className="asist-panel-titulo" id={idTitulo}>{t('Lo que se sube')}</h3>
        <p className="asist-nombre-torrent" translate="no">{nombre || '—'}</p>
        {datos}
      </section>
      {junto}
    </div>
  )
}

type ItemYaHay = { id: string; tracker: string; esEmu: boolean; yaHay: YaHay }

// Un panel por tracker elegido. Al marcar uno entra con una altura que crece (y al desmarcarlo sale igual, sin
// desmontarse hasta acabar) para que el resto de la pantalla no pegue un salto.
const MS_PANEL = 220
export function PanelesYaHay({ items }: { items: ItemYaHay[] }) {
  const [, repintar] = useState(0)
  const ultimos = useRef<ItemYaHay[]>(items)
  const salen = useRef(new Map<string, { item: ItemYaHay; idx: number }>())
  const entrantes = useRef(new Set<string>())
  const vistos = useRef<Set<string> | null>(null)
  const ids = items.map(i => i.id).join('|')
  const vivos = new Set(items.map(i => i.id))
  // Se decide en el mismo pintado en que desaparece de la lista, para que el nodo siga en el DOM y pueda encogerse
  // (si no, React lo desmonta y se monta uno nuevo ya encogido: salto igual). Solo animan los que aparecen tras
  // el primer pintado.
  ultimos.current.forEach((p, idx) => { if (!vivos.has(p.id) && !salen.current.has(p.id)) salen.current.set(p.id, { item: p, idx }) })
  for (const id of vivos) salen.current.delete(id)
  if (vistos.current) for (const i of items) if (!vistos.current.has(i.id)) entrantes.current.add(i.id)
  useEffect(() => { vistos.current = new Set(items.map(i => i.id)); ultimos.current = items })
  useEffect(() => {
    if (!salen.current.size) return
    const timer = window.setTimeout(() => { salen.current.clear(); repintar(n => n + 1) }, MS_PANEL)
    return () => window.clearTimeout(timer)
  }, [ids])
  const todos = items.map(i => ({ ...i, sale: false }))
  const fuera = [...salen.current.values()].sort((x, y) => x.idx - y.idx)
  for (const f of fuera) todos.splice(Math.min(f.idx, todos.length), 0, { ...f.item, sale: true })
  return (
    <>
      {todos.map(i => (
        <div key={i.id} className={`asist-yahay-envoltorio${i.sale ? ' asist-yahay-sale' : entrantes.current.has(i.id) ? ' asist-yahay-entra' : ''}`} aria-hidden={i.sale || undefined}>
          <div className="asist-yahay-interior"><div className="asist-yahay-hueco"><PanelYaHay tracker={i.tracker} esEmu={i.esEmu} yaHay={i.yaHay} /></div></div>
        </div>
      ))}
    </>
  )
}

function PanelYaHay({ tracker, esEmu, yaHay }: { tracker: string; esEmu: boolean; yaHay: YaHay }) {
  const id = useId()
  return (
    <section className="detail-card asist-panel" aria-labelledby={id}>
      <h3 className="asist-panel-titulo" id={id}>{t('En {tracker} ya hay', { tracker })}</h3>
      <YaHayEn tracker={tracker} esEmu={esEmu} yaHay={yaHay} />
      {yaHay.estado === 'listo' && (
        <p className="asist-nota-catalogo">
          {t('Del catálogo local, sincronizado {when}. No cuenta como permiso: revisa las reglas de trumps.', { when: timeAgo(yaHay.sincronizado) })}
        </p>
      )}
    </section>
  )
}

// El nombre del torrent de un elemento de la tanda, bajo su título.
export function NombreDeLaTanda({ nombre, espera }: { nombre: string | null | undefined; espera?: string }) {
  if (nombre === undefined) return <span className="asist-lista-nombre asist-lista-espera">{espera ?? t('Calculando el nombre…')}</span>
  if (nombre === null) return <span className="asist-lista-nombre asist-aviso-dato">{t('Sin nombre: este elemento no se podrá subir')}</span>
  return <span className="asist-lista-nombre" translate="no">{nombre}</span>
}

function YaHayEn({ tracker, esEmu, yaHay }: { tracker: string; esEmu: boolean; yaHay: YaHay }) {
  if (yaHay.estado === 'cargando') {
    return <p className="asist-t12 text-muted"><span className="spinner asist-spinner-12" /> {t('Mirando el catálogo local…')}</p>
  }
  if (yaHay.estado === 'error') return <p className="asist-t13">{t('No se pudo leer el catálogo local.')}</p>
  if (yaHay.estado === 'sin-catalogo') {
    return (
      <p className="asist-t13">
        {esEmu
          ? t('Sin catálogo local: sincroniza con eMuwarez para saber si ya está.')
          : t('Sin catálogo local de {tracker}: se lee al sincronizar el de eMuwarez.', { tracker })}
      </p>
    )
  }
  const { filas, sinNada, total, conclusion } = yaHay
  return (
    <>
      {filas.length === 0 ? (
        <p className="asist-t13">{t('Nada de esto está en {tracker} todavía.', { tracker })}</p>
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
            <caption className="solo-lector">{t('Torrents de {tracker} del mismo contenido', { tracker })}</caption>
            <thead>
              <tr>
                <th className="asist-th" scope="col">{t('Torrent')}</th>
                <th className="asist-th" scope="col">{t('Calidad')}</th>
                <th className="asist-th" scope="col">{t('Lo tuyo')}</th>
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
        <p className="asist-t12 text-muted asist-mt-10">{t('{n} de {total} no están en {tracker}.', { n: sinNada, total, tracker })}</p>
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
        {f.veredicto ? VEREDICTO[f.veredicto] : '—'}
      </td>
    </tr>
  )
}
