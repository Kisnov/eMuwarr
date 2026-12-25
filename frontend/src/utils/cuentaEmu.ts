import { EMU_URL } from '../constants/emu'
import { language } from '../i18n'
import type { EmuPerfil } from '../types/api'

// Las páginas de tu cuenta en eMuwarez, u otro UNIT3D en `base` (rutas de UNIT3D). Mensajes y
// notificaciones no están en la API: de ellos solo se puede dar el enlace.
export function enlacesCuentaEmu(usuario: string, base = EMU_URL) {
  const perfil = `${base}/users/${encodeURIComponent(usuario)}`
  return {
    perfil,
    mensajes: `${perfil}/conversations`,
    notificaciones: `${perfil}/notifications`,
    subidas: `${perfil}/uploads`,
  }
}

// The principal tracker's account, for the message and notification links; null until its username is known.
export function cuentaPrincipal(perfil: EmuPerfil | null) {
  if (!perfil) return null
  const id = perfil.principal ?? 'emu'
  const suya = [perfil, ...(perfil.otros ?? [])].find(c => (c.tracker ?? 'emu') === id)
  return suya?.username
    ? { tracker: id, nombre: suya.nombre ?? 'eMuwarez', ...enlacesCuentaEmu(suya.username, suya.url) }
    : null
}

// Por debajo de 1 eMuwarez desactiva la API key (FAQ 1.9). "∞" es no haber bajado nada.
export function ratioBajo(ratio: string | null): boolean {
  return ratio != null && Number(ratio) < 1
}

// UNIT3D escribe "1.23 TiB" y "4.1"; en la app la coma es el decimal (also in Catalan). English keeps the point.
export function decimalEs(valor: string): string {
  return language() === 'en' ? valor : valor.replace(/(\d)\.(\d)/, '$1,$2')
}
