import type { UploadJob } from '../types/api'
import { PlainValue, ValueChip } from './DetailCard'
import { StatusBadge } from './StatusBadge'
import { useTooltip } from './Tooltip'
import { t } from '../i18n'

// La petición que cubrió la subida, con enlace a eMuwarez, tal como era al
// encolarla: la fila de Peticiones se borra cuando deja de estar abierta. Sin
// petición guardada, el estado en vivo de la ficha de biblioteca. Lo comparten
// la tabla de Subidas y la ficha de la subida.
// In the table (`inTable`) an upload with no request at all is a muted dash, like any other empty cell: a grey
// «Sin petición» badge on most rows was noise. The upload's detail keeps the badge.
export function PeticionDeSubida({ job, inTable = false }: { job: UploadJob; inTable?: boolean }) {
  const { triggerProps, tooltipNode } = useTooltip(job.request_url ? t('Abrir la petición en {tracker}', { tracker: job.tracker_nombre ?? 'eMuwarez' }) : null)
  if (!job.request_title) {
    const status = job.request_status || 'Sin petición'
    if (inTable && status === 'Sin petición') return <span className="sub-muted"><span aria-hidden="true">—</span><span className="solo-lector">{t('Sin petición')}</span></span>
    return <StatusBadge status={status} type="request" />
  }
  if (!job.request_url) return <PlainValue>{job.request_title}</PlainValue>
  return (
    <ValueChip linkable>
      <a className="hover-link txt" href={job.request_url} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()} {...triggerProps}>
        {job.request_title}
        {tooltipNode}
      </a>
    </ValueChip>
  )
}
