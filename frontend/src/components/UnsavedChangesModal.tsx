import { useState, useEffect } from 'react'
import { setLeavePrompt } from '../utils/unsavedGuard'
import { Modal } from './Modal'
import { t } from '../i18n'

// Card-styled confirmation shown when the user tries to leave a form with
// unsaved changes. Rendered once (in AppShell); it registers itself as the
// guard's "leave prompt" opener.
export function UnsavedChangesModal() {
  const [pending, setPending] = useState<{ proceed: () => void } | null>(null)

  useEffect(() => {
    setLeavePrompt((proceed) => setPending({ proceed }))
    return () => setLeavePrompt(null)
  }, [])

  if (!pending) return null

  const cancel = () => setPending(null)
  const confirm = () => {
    const p = pending.proceed
    setPending(null)
    p()
  }

  return (
    <Modal titulo={t('Cambios sin guardar')} onClose={cancel} className="modal-estrecho">
      <div className="modal-body">
        <p className="menores-sin-guardar-texto">
          {t('Tienes cambios sin guardar en Configuración. Si sales ahora se perderán.')}
        </p>
        <div className="menores-sin-guardar-acciones">
          {/* La acción segura lleva el foco: Intro sin mirar no tira el trabajo. */}
          <button type="button" className="btn btn-secondary" onClick={cancel} autoFocus>{t('Seguir editando')}</button>
          <button type="button" className="btn btn-danger" onClick={confirm}>{t('Salir sin guardar')}</button>
        </div>
      </div>
    </Modal>
  )
}
