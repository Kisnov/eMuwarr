import { useEffect, useState } from 'react'
import { getNovedades, marcarNovedadesVistas, type NovedadesEstado } from '../api/maintenance'
import { useTour } from '../context/TourContext'
import { Modal } from './Modal'
import { t } from '../i18n'

// La primera vez que se abre la web tras actualizar enseña lo nuevo de la versión (el texto llega del servidor, ya en el
// idioma de la interfaz). Cerrarlo lo marca como visto; si falla la lectura o el guardado, no estorba. Va una sola vez, en AppShell.
export function NovedadesTrasActualizar() {
  const [estado, setEstado] = useState<NovedadesEstado | null>(null)
  // La visita guiada de la primera vez va primero: con las dos a la vez, el aviso queda atenuado detrás de ella.
  const { active: visitaEnCurso } = useTour()

  useEffect(() => {
    let vivo = true
    getNovedades().then(e => { if (vivo && e.pendiente) setEstado(e) }).catch(() => {})
    return () => { vivo = false }
  }, [])

  if (!estado || visitaEnCurso) return null
  const cerrar = () => { setEstado(null); marcarNovedadesVistas().catch(() => {}) }
  return (
    <Modal titulo={estado.versiones.length === 1 ? t('Novedades de la versión {version}', { version: estado.versiones[0].version }) : t('Novedades')} onClose={cerrar} className="modal-wide novedades-modal">
      <div className="modal-body">
        {estado.versiones.map(v => (
          <section key={v.version} className="novedades-version">
            {estado.versiones.length > 1 && <h3 className="novedades-version-titulo">{v.version}</h3>}
            <ul className="novedades-lista">
              {v.entradas.map(e => (
                <li key={e.titulo}><strong>{e.titulo}</strong> <span className="text-muted">{e.detalle}</span></li>
              ))}
            </ul>
          </section>
        ))}
        <div className="modal-actions">
          <button type="button" className="btn btn-primary" autoFocus onClick={cerrar}>{t('Entendido')}</button>
        </div>
      </div>
    </Modal>
  )
}
