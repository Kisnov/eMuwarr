import { Tooltip } from './Tooltip'
import { chipEnTracker, type EstadoEnTracker } from '../utils/estadoDeSubida'

// El chip de una subida que su tracker no enseña («Pendiente de moderación», «Ya no aparece…») con su ayuda, que también
// se abre con el teclado (tabIndex) y al tocarlo.
export function ChipEnTracker({ estado, tracker, className }: { estado: EstadoEnTracker; tracker: string; className?: string }) {
  const { texto, clase, ayuda } = chipEnTracker(estado, tracker)
  return (
    <Tooltip content={ayuda}>
      <span className={className ? `${clase} ${className}` : clase} tabIndex={0}>{texto}</span>
    </Tooltip>
  )
}
