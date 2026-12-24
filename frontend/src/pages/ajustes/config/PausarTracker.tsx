import { Interruptor } from '../Campo'
import { alternar, type ConfigForm } from './useConfigForm'
import { t } from '../../../i18n'

// «Pausar» of a tracker with its key saved: nothing is read from it nor uploaded to it until it is resumed.
export function PausarTracker({ id, nombre, form }: { id: string; nombre: string; form: ConfigForm }) {
  const { pausedTrackers, setPausedTrackers } = form
  return (
    <Interruptor
      etiqueta={t('Pausar {name}', { name: nombre })}
      ayuda={t('No se lee nada de él ni se le sube hasta que lo reanudes. Su clave y sus datos se guardan.')}
      marcado={pausedTrackers.includes(id)}
      onCambio={si => setPausedTrackers(prev => alternar(prev, id, si))}
    />
  )
}
