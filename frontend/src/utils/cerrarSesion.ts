import { logout } from '../api/auth'
import { guardedLeave } from './unsavedGuard'

/**
 * Cerrar sesión: avisa al servidor y, pase lo que pase, la aplicación vuelve al login. Si el aviso falla (sin red) la
 * sesión local se cierra igual y el error no queda sin atender. Lo comparten la cabecera y el cajón del móvil.
 *
 * Like any other way out, it asks first when a form has unsaved changes: logging out would drop them.
 */
export function cerrarSesion(alSalir: () => void) {
  guardedLeave(() => { void salir(alSalir) })
}

async function salir(alSalir: () => void) {
  try {
    await logout()
  } catch (e) {
    console.warn('No se pudo avisar al servidor del cierre de sesión:', e)
  } finally {
    alSalir()
  }
}
