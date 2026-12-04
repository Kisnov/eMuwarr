import { confirmarPendiente, descartarPendiente, irAlAsistente, useSesionAsistente } from '../utils/asistenteSesion'
import { Modal } from './Modal'
import { t } from '../i18n'

// Se pulsa «Subir» en otro contenido con una subida a medias en el asistente: solo hay una a la vez, así que antes de
// dejarla se pregunta. Va una sola vez, en AppShell.
export function ConfirmarOtraSubida() {
  const { sesion, pendiente } = useSesionAsistente()
  if (!sesion || !pendiente) return null
  return (
    <Modal titulo={t('Ya hay una subida en preparación')} onClose={descartarPendiente} className="modal-estrecho">
      <div className="modal-body">
        <p className="text-muted">
          {t('Estás preparando «{current}». Si empiezas con «{next}» se pierde lo que hayas elegido y cambiado en ella.', { current: sesion.item.title, next: pendiente.item.title })}
        </p>
        <div className="modal-actions">
          {/* La acción segura lleva el foco: Intro sin mirar no tira el trabajo. */}
          <button type="button" className="btn btn-secondary" autoFocus onClick={() => { descartarPendiente(); irAlAsistente() }}>
            {t('Volver a la que estaba')}
          </button>
          <button type="button" className="btn btn-danger" onClick={confirmarPendiente}>{t('Dejarla y empezar esta')}</button>
        </div>
      </div>
    </Modal>
  )
}
