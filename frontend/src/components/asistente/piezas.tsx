// Piezas pequeñas que comparten los pasos del asistente.
import { useId } from 'react'
import { t } from '../../i18n'
import type { SourceComparison } from '../../api/nomenclature'
import type { TrackerParaSubir, UploadCheck } from '../../api/uploads'
import type { UploadJob } from '../../types/api'
import { statusLabel } from '../../utils/uploadStatus'
import { CheckStatusIcon } from '../DetailCard'
import { IconoAviso } from '../Iconos'
import { InfoIcon } from '../InfoIcon'
import { Tooltip } from '../Tooltip'
import type { Arreglo } from './arreglos'
import { FIELD_INFO } from './constantes'

// El marco de cada paso: el cuerpo hace scroll y el pie (Volver, Continuar, Subir) queda siempre a la vista, a
// cualquier alto de ventana. El pie va fuera del cuerpo, no pegado a él con sticky: así nunca tapa lo que se
// está leyendo.
export function MarcoPaso({ pie, finPie, children }: {
  pie?: React.ReactNode
  // El pie lleva solo acciones a la derecha (paso 0, o el final de una tanda).
  finPie?: boolean
  children: React.ReactNode
}) {
  return (
    <div className="asist-seccion">
      <div className="modal-body asist-cuerpo">{children}</div>
      {pie && <div className={finPie ? 'asist-pie asist-pie-fin' : 'asist-pie'}>{pie}</div>}
    </div>
  )
}

// Shown in place of a table whose data isn't loaded yet, so a slow fetch (e.g.
// mkvmerge/MediaInfo reading a real file over a remote mount) never looks like
// the UI has frozen — always show a spinner instead of a blank area.
export function TableLoadingSpinner({ label = t('Cargando…') }: { label?: string }) {
  return (
    <div className="asist-cargando">
      <span className="spinner asist-spinner-24" />
      <span className="asist-t12 text-muted">{label}</span>
    </div>
  )
}

// One check's icon + label + message — used for the final full list once the
// run is done. `accion`: el botón que lleva a donde se arregla, a la derecha.
export function CheckRow({ c, accion }: { c: UploadCheck; accion?: React.ReactNode }) {
  return (
    <div className="asist-check">
      <span className="asist-check-icono"><CheckStatusIcon status={c.status} /></span>
      <div className="asist-check-texto">
        <div className="asist-t13">{c.label}</div>
        {c.message && <div className="asist-check-mensaje">{c.message}</div>}
      </div>
      {accion}
    </div>
  )
}

// «Ir a …» de una comprobación fallida, si tiene dónde arreglarse; `de`, el elemento de la tanda, para el lector.
export function BotonArreglo({ arreglo, de, disabled, onIr }: {
  arreglo: Arreglo | null
  de?: string
  disabled?: boolean
  onIr: (arreglo: Arreglo) => void
}) {
  if (!arreglo) return null
  return (
    <button type="button" className="btn btn-secondary btn-sm asist-check-ir" disabled={disabled} onClick={() => onIr(arreglo)}
      aria-label={de ? t('Ir a {name} de {item}', { name: arreglo.nombre, item: de }) : undefined}>
      {t('Ir a {name}', { name: arreglo.nombre })}
    </button>
  )
}

// El veredicto del pie. La región existe siempre, para que el lector lo anuncie cuando llega; volviendo a comprobar
// (`anterior`), el de antes se ve atenuado y el lector oye solo que se está comprobando.
export function VeredictoPie({ texto, clase, anterior }: { texto: string; clase: string; anterior: boolean }) {
  return (
    <div role="status" className={`asist-pie-estado ${clase}${anterior ? ' asist-anterior' : ''}`}>
      {anterior
        ? <><span className="spinner asist-spinner-12" aria-hidden="true" /> <span aria-hidden="true">{texto}</span>
          <span className="solo-lector">{t('Comprobando de nuevo…')}</span></>
        : texto}
    </div>
  )
}

// Lo comprobado en la pasada anterior mientras se repite: atenuado, y el lector sabe que no es lo vigente.
export function ResultadoAnterior({ anterior, children }: { anterior: boolean; children: React.ReactNode }) {
  if (!anterior) return <>{children}</>
  return (
    <div className="asist-anterior">
      <span className="solo-lector">{t('Resultado anterior, se está comprobando de nuevo:')}</span>
      {children}
    </div>
  )
}

// Field label + an info "?" explaining where the field's data comes from. El «?» es un botón: el <label> que
// lo envuelve necesita `htmlFor`, o etiqueta al botón y no al campo.
export function FieldLabel({ label, info }: { label: string; info?: React.ReactNode }) {
  return (
    <span className="asist-etiqueta asist-fila-info">
      {label}{info && <InfoIcon text={info} />}
    </span>
  )
}

// Lo que sale del archivo y de Radarr/Sonarr y no se cambia aquí: filas de lectura, no campos apagados.
export interface DatoDerivado {
  etiqueta: string
  info: React.ReactNode
  valor: string | number | null | undefined
  avisos?: (string | null | undefined)[]
}

export function DatosDerivados({ datos }: { datos: DatoDerivado[] }) {
  return (
    <dl className="asist-datos asist-derivados">
      {datos.map(d => (
        <div key={d.etiqueta} className="asist-derivado">
          <dt><FieldLabel label={d.etiqueta} info={d.info} /></dt>
          <dd>
            <span translate="no">{d.valor || '—'}</span>
            {d.avisos?.filter(Boolean).map(a => <span key={a} className="asist-aviso-campo"><IconoAviso /> {a}</span>)}
          </dd>
        </div>
      ))}
    </dl>
  )
}

// Placeholder shown while the torrent name / ficha title is still being
// generated (the preview arrives a moment after opening), so the box is never
// empty first.
export function GeneratingHint() {
  return (
    <span className="asist-generando">
      <span className="spinner asist-spinner-12" /> {t('Generando…')}
    </span>
  )
}

// El botón junto a Source que abre la comparación del source (nombre,
// Radarr/Sonarr y MediaInfo). Parpadea cuando no coinciden. En un pack la
// comparación es la del capítulo representativo.
export function BotonComparacionSource({ comparison, representativo, onClick }: {
  comparison: SourceComparison
  representativo?: boolean
  onClick: () => void
}) {
  const deQuien = representativo ? t(' (capítulo representativo)') : ''
  return (
    <Tooltip content={comparison.agree
      ? t('Nombre, Radarr/Sonarr y MediaInfo coinciden en el source{who}. Clic para ver el detalle.', { who: deQuien })
      : t('El source no coincide entre el nombre del archivo, Radarr/Sonarr y MediaInfo{who}. Clic para comparar.', { who: deQuien })}>
      <button
        type="button"
        onClick={onClick}
        aria-label={t('Comparar el source: nombre del archivo, Radarr/Sonarr y MediaInfo')}
        className="asist-boton-source"
      >
        <span
          className={comparison.agree ? 'asist-source-icono asist-source-coincide' : 'asist-source-icono asist-source-difiere badge-blink'}
        >
          <svg aria-hidden="true" width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <rect x="2" y="5" width="20" height="14" rx="4" />
            <path d="M10 9.3v5.4l5-2.7z" fill="currentColor" stroke="none" />
          </svg>
        </span>
      </button>
    </Tooltip>
  )
}

// "Ya existe una subida" — shown at the top of step 1 once the target
// resolves. Never blocks continuing unless the existing job is still
// active (queued/staging/preparing/running); a terminal one (Completado/
// Fallido/Cancelado) just informs — the new job chains onto it either way
// (services/upload_queue.py's _find_latest_job_for_item).
// `enCurso`: the job is still live. In a batch it doesn't stop the rest: the server skips that item.
export function AvisoSubidaExistente({ job, bloquea, enCurso = bloquea }: { job: UploadJob | null; bloquea: boolean; enCurso?: boolean }) {
  if (!job) return null
  return (
    <div className={bloquea ? 'asist-aviso-existente asist-aviso-bloquea' : 'asist-aviso-existente'}>
      <span>
        {bloquea
          ? t('Ya hay una subida en curso para este contenido ({status}). Espera a que termine o cancélala antes de continuar.', { status: statusLabel(job.status) })
          : enCurso
          ? t('Ya hay una subida en curso de este elemento ({status}): la tanda lo saltará.', { status: statusLabel(job.status) })
          : t('Ya existe este contenido ({status}) en Subidas. Si continúas, esta nueva subida se encadenará a su historial.', { status: statusLabel(job.status) })}
      </span>
    </div>
  )
}

// El desplegable de Tag, igual en un fichero suelto y en un pack.
export function CampoTag({ value, opciones, onChange }: {
  value: string | null | undefined
  opciones: string[]
  onChange: (tag: string) => void
}) {
  const idCampo = useId()
  return (
    <label htmlFor={`${idCampo}-tag`}><FieldLabel label="Tag" info={FIELD_INFO.tag} />
      <select id={`${idCampo}-tag`} className="form-input form-select" value={value || ''} onChange={e => onChange(e.target.value)}>
        <option value="">{t('Sin Tag')}</option>
        {opciones.map(o => (
          <option key={o} value={o}>{o}</option>
        ))}
      </select>
    </label>
  )
}

// Una casilla por tracker al que se puede subir: el Resumen del asistente y el de «Subir por lotes».
export function CasillasTrackers({ trackers, elegidos, onElegir, disabled }: {
  trackers: readonly TrackerParaSubir[]
  elegidos: readonly string[]
  onElegir: (id: string, si: boolean) => void
  disabled: boolean
}) {
  return (
    <span className="asist-marcas asist-trackers">
      {trackers.map(tr => (
        <label key={tr.id} className="asist-casilla">
          <input type="checkbox" checked={elegidos.includes(tr.id)} disabled={disabled}
            onChange={e => onElegir(tr.id, e.target.checked)} />
          {tr.nombre}
        </label>
      ))}
    </span>
  )
}
