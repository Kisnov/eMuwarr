import { Modal } from './Modal'
import { t, tj } from '../i18n'

// Antes de reintentar o volver a subir algo cuya subida se cortó mientras se enviaba al tracker: puede estar ya en él.
// `esperando`: aún no se puede (las comprobaciones se rehacen), y el «sí» espera.
export function ConfirmarIncierta({ titulo, tracker, verbo, esperando = false, onNo, onSi }: {
  titulo?: string; tracker: string; verbo: 'reintentar' | 'subir'; esperando?: boolean; onNo: () => void; onSi: () => void
}) {
  const reintentar = verbo === 'reintentar'
  return (
    <Modal titulo={reintentar ? t('Reintentar una subida que puede estar ya en el tracker') : t('Subir de nuevo algo que puede estar ya en el tracker')}
      onClose={onNo} className="sub-modal-520">
      <div className="modal-body">
        <p className="sub-t13">
          {tj('{title} se cortó mientras se enviaba a {tracker}: puede haberse subido aunque no llegara la respuesta.',
            { title: <strong>«{titulo}»</strong>, tracker })}
        </p>
        <p className="sub-muted sub-t13">
          {reintentar
            ? t('Compruébalo en {tracker} antes de reintentar. Una subida pendiente de moderación no sale en la búsqueda, y si cambiaste el nombre se subiría dos veces.', { tracker })
            : t('Compruébalo en {tracker} antes de subir. Una subida pendiente de moderación no sale en la búsqueda, y si cambiaste el nombre se subiría dos veces.', { tracker })}
        </p>
        <div className="sub-modal-pie">
          <button className="btn btn-secondary" type="button" autoFocus onClick={onNo}>{reintentar ? t('No reintentar') : t('No subir')}</button>
          <button className="btn btn-primary" type="button" disabled={esperando} onClick={onSi}>{reintentar ? t('Ya lo he comprobado: reintentar') : t('Ya lo he comprobado: subir')}</button>
        </div>
      </div>
    </Modal>
  )
}
