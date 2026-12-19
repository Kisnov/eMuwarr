import { useEffect, useState } from 'react'
import { getNovedades, marcarNovedadesVistas, type NovedadesEstado } from '../api/maintenance'
import { useTour } from '../context/TourContext'
import { NovedadesModal } from './NovedadesModal'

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
  return <NovedadesModal versiones={estado.versiones} onClose={cerrar} />
}
