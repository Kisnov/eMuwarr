import { cerrarSesion } from '../utils/cerrarSesion'
import type { CurrentUserResponse } from '../types/api'
import { NotificationBell } from './NotificationBell'
import { SyncProgressBanner } from './SyncProgressBanner'
import { useTour } from '../context/TourContext'
import { pasosDelTour } from '../tour/steps'
import { useTooltip } from './Tooltip'
import { IconoAyuda, IconoBuscar, IconoCampana, IconoCorreo, IconoOjo, IconoSalir, IconoUsuario } from './Iconos'
import { LogoTracker } from './LogoTracker'
import { tapar, usePerfilEmu } from '../context/PerfilEmuContext'
import { cuentaPrincipal } from '../utils/cuentaEmu'
import { BotonMenu } from './BotonMenu'
import type { useMenuMovil } from '../hooks/useMenuMovil'
import { t } from '../i18n'

interface TopbarProps {
  user: CurrentUserResponse | null
  pageTitle: string
  onLogout: () => void
  onBuscar: () => void
  menu: Pick<ReturnType<typeof useMenuMovil>, 'abierto' | 'alternar' | 'botonRef' | 'movil'>
}

// ⌘ K en Mac, Ctrl K en el resto: es lo que se lee en el botón de búsqueda.
function textoDelAtajo(): string {
  return /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘\u00A0K' : 'Ctrl\u00A0K'
}

export function Topbar({ user, pageTitle, onLogout, onBuscar, menu }: TopbarProps) {
  const { start: startTour } = useTour()
  const { perfil, ocultarNombre: hideName, setOcultarNombre: setHideName } = usePerfilEmu()
  const tourTip = useTooltip(t('Ver el tour guiado'))
  const buscarTip = useTooltip(t('Buscar secciones y títulos de la Biblioteca'))
  const eyeTip = useTooltip(hideName ? t('Mostrar usuario') : t('Ocultar usuario'))
  const logoutTip = useTooltip(t('Cerrar sesión'))
  const cuenta = cuentaPrincipal(perfil)
  const tracker = cuenta?.nombre ?? ''
  const mensajesTip = useTooltip(t('Mensajes en {tracker}', { tracker }))
  const notificacionesTip = useTooltip(t('Notificaciones en {tracker}', { tracker }))

  return (
    <header className="topbar">
      <div className="topbar-left">
        <BotonMenu abierto={menu.abierto} onAlternar={menu.alternar} botonRef={menu.botonRef} />
        {/* Miga de pan, no encabezado: el h1 de la pantalla es el título de la página (o el de la ficha abierta), y
            el lector de pantalla no tiene por qué oír el nombre de la sección dos veces seguidas. */}
        <p className="topbar-title" aria-hidden="true">{pageTitle}</p>
      </div>
      {/* Center slot for live sync status — same row as the page title, so
          it never changes the topbar's height whether a sync is running or
          not (see SyncProgressBanner: it used to live in the page body and
          pushed every card/table down when it appeared). */}
      <div className="topbar-center">
        <SyncProgressBanner />
      </div>
      <div className="topbar-right" data-tour="topbar-buttons">
        {/* Búsqueda (la misma paleta que Ctrl+K): en el móvil es el único camino, no hay teclado */}
        <button
          type="button"
          className="topbar-btn topbar-buscar"
          aria-label={t('Buscar')}
          aria-haspopup="dialog"
          aria-keyshortcuts="Control+K Meta+K"
          onClick={onBuscar}
          {...buscarTip.triggerProps}
        >
          <IconoBuscar size={16} />
          <kbd className="topbar-atajo">{textoDelAtajo()}</kbd>
          {buscarTip.tooltipNode}
        </button>
        {/* Guided tour — relaunch any time (en el móvil está en el cajón) */}
        <button
          type="button"
          className="topbar-btn topbar-tour"
          aria-label={t('Ver el tour guiado')}
          onClick={() => startTour(pasosDelTour(menu.movil))}
          {...tourTip.triggerProps}
        >
          <IconoAyuda size={16} />
          {tourTip.tooltipNode}
        </button>
        {/* Mensajes y notificaciones del tracker principal, con su logo delante para no confundirlos con la campana de la app
            (en el móvil están en el cajón) */}
        {cuenta && (
          <div className="topbar-emu" role="group" aria-label={t('Tu cuenta en {name}', { name: tracker })}>
            <LogoTracker tracker={cuenta.tracker} nombre={cuenta.nombre} size={18} />
            <a className="topbar-emu-enlace" href={cuenta.mensajes} target="_blank" rel="noreferrer"
              aria-label={t('Mensajes en {tracker} (se abre en otra pestaña)', { tracker })} {...mensajesTip.triggerProps}>
              <IconoCorreo size={16} />
              {mensajesTip.tooltipNode}
            </a>
            <a className="topbar-emu-enlace" href={cuenta.notificaciones} target="_blank" rel="noreferrer"
              aria-label={t('Notificaciones en {tracker} (se abre en otra pestaña)', { tracker })} {...notificacionesTip.triggerProps}>
              <IconoCampana size={16} />
              {notificacionesTip.tooltipNode}
            </a>
          </div>
        )}
        {/* Notifications */}
        <NotificationBell />
        {/* User info — username only, with a toggle to obfuscate it (en el móvil, en el cajón) */}
        {user && (
          <div className="topbar-user">
            <IconoUsuario size={15} />
            <span className="topbar-username">
              {hideName ? tapar(user.username) : user.username}
            </span>
            <button
              type="button"
              className="topbar-eye"
              onClick={() => setHideName(h => !h)}
              aria-label={hideName ? t('Mostrar usuario') : t('Ocultar usuario')}
              {...eyeTip.triggerProps}
            >
              <IconoOjo tachado={hideName} size={15} />
              {eyeTip.tooltipNode}
            </button>
          </div>
        )}
        {/* Logout (en el móvil, en el cajón) */}
        <button type="button" className="topbar-btn topbar-salir" onClick={() => cerrarSesion(onLogout)} aria-label={t('Cerrar sesión')} {...logoutTip.triggerProps}>
          <IconoSalir size={16} />
          {logoutTip.tooltipNode}
        </button>
      </div>
    </header>
  )
}
