// Paso 2 de «Subir por lotes»: por película o temporada, el nombre del torrent, sus avisos, su comprobación y lo
// que ya hay en cada tracker elegido, con la casilla «Incluir»; debajo, las comprobaciones comunes (una sola vez) y
// «Subir N».
// Con otro tracker con clave, arriba se eligen a cuáles.
import type { OpcionesTracker, TrackerParaSubir, UploadCheck, UploadChecksResult } from '../../api/uploads'
import { t, tj } from '../../i18n'
import type { LibraryItemResponse } from '../../types/api'
import { motivoDelBloqueo } from '../../utils/comprobaciones'
import { withOwnName } from '../../utils/elegibilidad'
import { CasillasTrackers, CheckRow } from '../asistente/piezas'
import type { AnalisisElemento, YaHayEnTracker } from './useLote'

export interface FilaResumenLote {
  item: LibraryItemResponse
  // Las comprobaciones de contenido del elemento; sin llegar todavía, undefined.
  contenido: UploadChecksResult | undefined
  analisis: AnalisisElemento | undefined
  // El nombre del torrent (el de un pack sale de `contenido`); null si no hay, undefined mientras se calcula.
  nombre: string | null | undefined
  // Por qué se saltará seguro (comprobación fallida, nomenclatura bloqueada, nombre repetido); null si no.
  salto: string | null
  // Falta su comprobación o su análisis.
  pendiente: boolean
  incluida: boolean
  // «N.O.B.S: motivo» por cada tracker elegido que no lo admite o ya lo tiene: para ese se salta.
  noLoAdmiten: string[]
  // «Milnueve»: a cuáles va, si alguno de los elegidos no lo admite; null si va a todos.
  soloA: string | null
  // Lo que ya hay en cada tracker elegido (undefined mientras se mira); vacío si se salta por su nombre.
  yaHay: { tracker: string; en: YaHayEnTracker | undefined }[]
  // Los trackers que ya lo tienen y a los que no se manda.
  omitir: string[]
}

// Qué falló y dónde: la etiqueta dice qué («Contenido no accesible») y el mensaje, el detalle (la ruta, los errores
// del pack). Con solo el mensaje la columna enseñaba una ruta en rojo sin decir qué le pasaba.
export const primerFallo = (c: UploadChecksResult | undefined): string => {
  const fallo = c?.checks.find((x: UploadCheck) => x.status === 'fail')
  if (!fallo) return t('Alguna comprobación falló')
  const { label, message } = fallo
  if (!message || message === label) return label
  return label ? `${label}: ${message}` : message
}

const CLASE_NIVEL: Record<string, string> = {
  duplicado: 'lote-emu-mal', peor: 'lote-emu-mal', mixto: 'lote-emu-aviso', 'sin-comparar': 'lote-emu-aviso', trump: 'lote-emu-bien',
  'otra-resolucion': 'lote-emu-bien',
}

export function PasoResumenLote({
  filas, entorno, comprobando, comprobandoIndice, errorComprobando, analizando, mirandoNormas, paralelo, enviando, rechazo,
  falloEnvio, trackersParaSubir, hayOtros, trackersElegidos, onElegirTracker, destinoSubida, marcas, onMarcar, onIncluir, onRepetir,
  onVolver, onSubir,
}: {
  filas: readonly FilaResumenLote[]
  entorno: UploadChecksResult | null
  comprobando: boolean
  comprobandoIndice: number
  errorComprobando: string | null
  analizando: boolean
  // What each tracker accepts is being asked again (their list changed): until then some rows can be missing.
  mirandoNormas: boolean
  // «Subidas en paralelo»; null si no se pudo leer.
  paralelo: number | null
  enviando: boolean
  // Los motivos de un 409: falta algo que haría fallar a todas.
  rechazo: string[] | null
  falloEnvio: string | null
  trackersParaSubir: readonly TrackerParaSubir[]
  hayOtros: boolean
  trackersElegidos: readonly string[]
  onElegirTracker: (id: string, si: boolean) => void
  // «eMuwarez y N.O.B.S»; vacío si no hay ninguno elegido.
  destinoSubida: string
  // «Anónimo» y «Personal release» para todo el lote; null = sin tocar (la del grupo de cada subida).
  marcas: OpcionesTracker
  onMarcar: (cual: keyof OpcionesTracker, si: boolean) => void
  onIncluir: (id: number, incluir: boolean) => void
  onRepetir: () => void
  onVolver: () => void
  onSubir: () => void
}) {
  const total = filas.length
  // The chosen trackers that take their own name, not eMuwarez's.
  const nombrePropio = withOwnName(trackersParaSubir.filter(d => trackersElegidos.includes(d.id)))
  const incluidas = filas.filter(f => f.incluida).length
  const completas = !!entorno && filas.every(f => f.contenido)
  const envReady = entorno?.ready === true
  const resumen = !comprobando && (completas || !!errorComprobando)
  const fallidas = filas.filter(f => f.contenido?.ready === false || f.analisis?.bloqueo).length
  const salta = filas.filter(f => f.salto).length
  const porComprobar = filas.filter(f => !f.salto && f.pendiente).length
  // Con alguna aún por comprobar no se sube: quedaría fuera sin saber si era un duplicado.
  const puedeSubir = !comprobando && !errorComprobando && completas && envReady && !analizando && incluidas > 0 && !enviando
    && !!destinoSubida && porComprobar === 0 && !mirandoNormas
  return (
    <div className="modal-body">
      {/* Lo que va a pasar con el lote, de un vistazo y sin tener que leer la tabla fila a fila. */}
      <div className="lote-cifras">
        <span className={`lote-cifra${incluidas > 0 ? ' lote-cifra-bien' : ''}`}>{incluidas === 1 ? tj('{n} se subirá', { n: <strong>{incluidas}</strong> }) : tj('{n} se subirán', { n: <strong>{incluidas}</strong> })}</span>
        {salta > 0 && <span className="lote-cifra lote-cifra-mal">{salta === 1 ? tj('{n} se saltará', { n: <strong>{salta}</strong> }) : tj('{n} se saltarán', { n: <strong>{salta}</strong> })}</span>}
        {porComprobar > 0 && <span className="lote-cifra">{tj('{n} por comprobar', { n: <strong>{porComprobar}</strong> })}</span>}
      </div>
      {/* Cambiar el primero rehace las comprobaciones (son sus normas): no mientras se hacen. */}
      {hayOtros && (
        <div className="lote-trackers">
          <span className="asist-etiqueta">{t('Trackers')}</span>
          <CasillasTrackers trackers={trackersParaSubir} elegidos={trackersElegidos} onElegir={onElegirTracker}
            disabled={comprobando || enviando} />
          <span className="asist-dato-nota">
            {!destinoSubida
              ? t('Elige al menos uno.')
              : nombrePropio
              ? t('Una subida por elemento y tracker, una detrás de otra, con el mismo fichero. En {list} el nombre lo pone Uploadrr con las normas de ese tracker. Las comprobaciones de cada uno son las del primero que lo admite.', { list: nombrePropio })
              : t('Una subida por elemento y tracker, una detrás de otra, con el mismo fichero y el mismo nombre. Las comprobaciones de cada uno son las del primero que lo admite.')}
          </span>
        </div>
      )}
      {/* Como en el Resumen del asistente: sin tocar sale a medias, y cada subida lleva la de su grupo. */}
      <div className="lote-marcas">
        <span className="asist-etiqueta">{t('Marcas')}</span>
        <span className="asist-marcas">
          {([['anonimo', t('Anónimo')], ['personalRelease', t('Personal release')]] as const).map(([cual, texto]) => (
            <label key={cual} className="asist-casilla">
              <input type="checkbox" checked={!!marcas[cual]} disabled={enviando}
                ref={el => { if (el) el.indeterminate = marcas[cual] === null }}
                onChange={e => onMarcar(cual, e.target.checked)} />
              {texto}
            </label>
          ))}
        </span>
        <span className="asist-dato-nota">
          {marcas.anonimo === null && marcas.personalRelease === null
            ? t('Sin tocarlas, cada subida lleva lo que tenga marcado su grupo en Configuración para su tracker; una sin Tag, ninguna.')
            : t('Lo que cambies aquí vale para todo el lote; lo que no toques sigue al grupo de cada subida.')}
        </span>
      </div>
      <div className="lote-tabla-caja">
        <table className="data-table lote-tabla">
          <thead>
            <tr><th>{t('Contenido')}</th><th>{t('Comprobación')}</th><th>{t('En {tracker}', { tracker: destinoSubida || 'eMuwarez' })}</th><th>{t('Incluir')}</th></tr>
          </thead>
          <tbody>
            {filas.map(f => {
              const a = f.analisis
              // El de una temporada ya lleva la serie: «Serie - Temporada 2».
              const titulo = f.item.title
              const una = f.yaHay.length === 1 ? f.yaHay[0] : null
              return (
                <tr key={f.item.id} data-item={f.item.id}>
                  <td className="lote-celda-titulo">
                    <div className="lote-titulo">{titulo}</div>
                    <div className={f.nombre === null ? 'lote-nombre lote-nombre-vacio' : 'lote-nombre'}>
                      {f.nombre === undefined ? t('Calculando el nombre…') : f.nombre ?? '—'}
                    </div>
                    {a?.avisos.map(aviso => <div key={aviso} className="lote-aviso">⚠ {aviso}</div>)}
                    {!f.salto && f.soloA && <div className="lote-aviso">{t('⚠ Solo a {tracker}', { tracker: f.soloA })}</div>}
                    {!f.salto && f.noLoAdmiten.map(m => <div key={m} className="lote-aviso">{t('⚠ No va a {tracker}', { tracker: m })}</div>)}
                    {f.salto && f.contenido?.ready !== false && <div className="lote-error">✗ {f.salto}</div>}
                  </td>
                  <td>
                    {!f.contenido
                      ? <span className="text-muted">{errorComprobando ? t('Sin comprobar') : t('Comprobando…')}</span>
                      : f.contenido.ready
                        ? <span className="asist-ok">{t('✓ Lista')}</span>
                        : <span className="asist-error">✗ {f.salto ?? primerFallo(f.contenido)}</span>}
                  </td>
                  {/* Con varios trackers, una línea por tracker con su nombre delante. */}
                  <td className={['lote-celda-emu', una?.en?.nivel && CLASE_NIVEL[una.en.nivel]].filter(Boolean).join(' ')}
                    data-etiqueta={una ? t('En {tracker}: ', { tracker: una.tracker }) : undefined}>
                    {!a ? '…' : f.yaHay.length === 0 ? '—' : una ? una.en?.texto ?? '…' : f.yaHay.map(({ tracker, en }) => (
                      <div key={tracker} className={en?.nivel ? CLASE_NIVEL[en.nivel] : undefined}>{tracker}: {en?.texto ?? '…'}</div>
                    ))}
                  </td>
                  <td className="lote-celda-incluir">
                    <label className="checkbox-label">
                      <input
                        type="checkbox"
                        checked={f.incluida}
                        disabled={!!f.salto || f.pendiente || enviando}
                        onChange={() => onIncluir(f.item.id, !f.incluida)}
                        aria-label={t('Incluir «{title}»', { title: titulo })}
                      />
                    </label>
                    {f.salto
                      ? <div className="lote-salta">{t('Se saltará')}</div>
                      : a?.sinIdioma && !f.incluida && <div className="lote-nota">{t('Súbela suelta para elegir el idioma')}</div>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="detail-card asist-tarjeta asist-mt-12">
        <div className="asist-fila-titulo">
          <div className="asist-etiqueta">{t('Comunes a todo el lote')}</div>
          {(comprobando || analizando || mirandoNormas) && <span className="spinner asist-spinner-14" />}
        </div>
        {entorno
          ? entorno.checks.map(c => <CheckRow key={c.id} c={c} />)
          : !errorComprobando && <div className="asist-t12 text-muted">{t('Comprobando…')}</div>}
        {comprobando && entorno && (
          <div className="asist-t12 text-muted">{t('Comprobando {n} de {total}…', { n: Math.min(comprobandoIndice + 1, total), total })}</div>
        )}
        {/* La región existe siempre: así el lector anuncia el veredicto cuando llega. */}
        <div role="status">
          {resumen && !analizando && !mirandoNormas && (
            <div className={!errorComprobando && envReady && incluidas > 0 ? 'asist-mt-14 asist-negrita asist-ok' : 'asist-mt-14 asist-negrita asist-error'}>
              {errorComprobando
                ? t('✗ No se pudieron completar las comprobaciones: {error}', { error: errorComprobando })
                : !envReady
                ? `✗ ${motivoDelBloqueo(entorno?.checks)}`
                : incluidas === 0
                ? t('✗ No queda nada marcado para subir')
                : t('✓ Se subirán {n} de {total}', { n: incluidas, total })}
            </div>
          )}
        </div>
        {resumen && !analizando && !mirandoNormas && (!!errorComprobando || !envReady || fallidas > 0) && (
          <button className="btn btn-secondary btn-sm asist-mt-12 asist-t12" onClick={onRepetir} type="button" disabled={enviando}>
            {t('↻ Volver a comprobar')}
          </button>
        )}
      </div>

      {paralelo === 0 ? (
        <p className="lote-paralelo lote-paralelo-aviso">
          {t('⚠ Sin límite configurado: las subidas se preparan en cola. Puedes poner un tope en Configuración → Subida, «Máximo de subidas en paralelo».')}
        </p>
      ) : (
        <p className="lote-paralelo">
          {paralelo != null
            ? t('Se subirán de {a} en {b} según «Máximo de subidas en paralelo» (ahora: {c}), en el orden de la lista.', { a: paralelo, b: paralelo, c: paralelo })
            : t('Se subirán en el orden de la lista, según «Máximo de subidas en paralelo».')}
        </p>
      )}

      {rechazo && (
        <div className="detail-card asist-tarjeta asist-mt-12" role="alert">
          <p className="asist-bloqueo">{t('✗ No se ha encolado nada:')}</p>
          <ul className="lote-motivos">{rechazo.map(m => <li key={m}>{m}</li>)}</ul>
        </div>
      )}
      {falloEnvio && <p className="asist-bloqueo" role="alert">{t('✗ No se pudo encolar el lote: {error}', { error: falloEnvio })}</p>}

      <div className="asist-pie">
        <button className="btn btn-secondary" onClick={onVolver} type="button" disabled={enviando}>{t('← Volver')}</button>
        <button className="btn btn-primary" onClick={onSubir} type="button" disabled={!puedeSubir}>
          {enviando ? t('Encolando…') : `${t('Subir ({n})', { n: incluidas })}${hayOtros && destinoSubida ? ` ${t('a {tracker}', { tracker: destinoSubida })}` : ''}`}
        </button>
      </div>
    </div>
  )
}
