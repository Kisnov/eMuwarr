import type { CurrentUserResponse } from '../types/api'
import { tapar, usePerfilEmu } from '../context/PerfilEmuContext'
import { cuentaPrincipal } from '../utils/cuentaEmu'
import { cerrarSesion } from '../utils/cerrarSesion'
import { IconoCampana, IconoCorreo, IconoOjo, IconoSalir, IconoUsuario } from './Iconos'
import { t } from '../i18n'

// Lo que en escritorio vive en la cabecera (usuario, enlaces al tracker principal, cerrar sesión) y en el móvil no cabe en ella:
// va al pie del cajón del menú.
export function CuentaDelCajon({ user, onLogout }: { user: CurrentUserResponse | null; onLogout: () => void }) {
  const { perfil, ocultarNombre, setOcultarNombre } = usePerfilEmu()
  const enlaces = cuentaPrincipal(perfil)

  return (
    <div className="cajon-cuenta">
      {user && (
        <div className="cajon-usuario">
          <IconoUsuario size={16} />
          <span className="cajon-usuario-nombre">{ocultarNombre ? tapar(user.username) : user.username}</span>
          <button
            type="button"
            className="cajon-ojo"
            onClick={() => setOcultarNombre(o => !o)}
            aria-label={ocultarNombre ? t('Mostrar usuario') : t('Ocultar usuario')}
          >
            <IconoOjo tachado={ocultarNombre} size={16} />
          </button>
        </div>
      )}
      {enlaces && (
        <>
          <a className="nav-item cajon-enlace" href={enlaces.mensajes} target="_blank" rel="noreferrer">
            <IconoCorreo size={18} /> {t('Mensajes en {tracker}', { tracker: enlaces.nombre })}<span className="solo-lector"> {t('(se abre en otra pestaña)')}</span>
          </a>
          <a className="nav-item cajon-enlace" href={enlaces.notificaciones} target="_blank" rel="noreferrer">
            <IconoCampana size={18} /> {t('Notificaciones en {tracker}', { tracker: enlaces.nombre })}<span className="solo-lector"> {t('(se abre en otra pestaña)')}</span>
          </a>
        </>
      )}
      <button type="button" className="nav-item cajon-salir" onClick={() => cerrarSesion(onLogout)}>
        <IconoSalir size={18} /> {t('Cerrar sesión')}
      </button>
    </div>
  )
}
