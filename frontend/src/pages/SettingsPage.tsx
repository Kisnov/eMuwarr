import { useState, useEffect, useCallback, useRef } from 'react'
import { getMaintenanceStatus, type MaintenanceStatus } from '../api/maintenance'
import { useAlEntrar, useAlSalir } from '../context/SeccionVisible'
import {
  SettingsMessageContext, SettingsMessageSlot,
  type SettingsMsg, type TonoMensaje, type OpcionesMensaje,
} from './ajustes/mensajes'
import { CLAVE_IR_A_SECCION } from './ajustes/tipos'
import { ConfigTab, trackerAsked, validArea } from './ajustes/ConfigTab'
import { registerSectionPath } from '../utils/sectionPaths'
import { t } from '../i18n'

// The open area lives in the URL (/settings/<area>), so Back returns to the overview and a link can open an area.
function askedInPath(): string | null {
  const [page, area] = window.location.pathname.replace(/^\/+/, '').split('/')
  return page === 'settings' ? area ?? null : null
}
const areaFromPath = () => validArea(askedInPath())
const pathOf = (area: string | null) => (area ? `/settings/${area}` : '/settings')
// The address as it is now, query and fragment included: an alias (/settings/otros) stays as typed.
const fullAddress = () => window.location.pathname + window.location.search + window.location.hash

// ---------- Main page ----------
export function SettingsPage() {
  const [area, setArea] = useState<string | null>(areaFromPath)
  const [status, setStatus] = useState<MaintenanceStatus | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  // Al salir de la sección se descartan los formularios: ya se ha confirmado, y la página sigue montada,
  // así que sin esto seguirían con cambios y preguntarían al navegar desde cualquier otra sección.
  const [reinicio, setReinicio] = useState(0)
  useAlSalir(() => { setReinicio(n => n + 1); setArea(null) })
  // The section asked for from another screen (the upload wizard).
  const [seccionPedida, setSeccionPedida] = useState<string | null>(null)
  // The address this page is at, as the user reached it: what Back puts back if leaving is cancelled.
  const address = useRef(window.location.pathname.startsWith('/settings') ? fullAddress() : pathOf(area))
  useAlEntrar(() => {
    setArea(areaFromPath())
    if (window.location.pathname.startsWith('/settings')) address.current = fullAddress()
    let id: string | null = null
    try { id = sessionStorage.getItem(CLAVE_IR_A_SECCION); sessionStorage.removeItem(CLAVE_IR_A_SECCION) } catch { /* ignore */ }
    // A link opened in another tab brings its tracker in the address.
    const inPath = askedInPath()
    id ??= inPath && trackerAsked(inPath) ? inPath : null
    if (id) setSeccionPedida(id)
  })

  // Back/Forward between areas: the shell only looks at the first segment, this page at the second.
  useEffect(() => {
    const onPop = () => {
      if (!window.location.pathname.startsWith('/settings')) return
      address.current = fullAddress()
      setArea(areaFromPath())
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  // Where this page is, open area included: Back or Forward out of it with unsaved changes puts this address back
  // while it asks (AppShell), so the area stays open, at the address it had.
  useEffect(() => registerSectionPath('settings', () => address.current), [])

  const loadStatus = useCallback(async () => {
    try {
      const s = await getMaintenanceStatus()
      setStatus(s)
      setLoadError(null)
    } catch (e: unknown) {
      setLoadError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => { loadStatus() }, [loadStatus])

  // Dos mensajes a la vez, no uno: el permanente describe un estado que sigue
  // siendo cierto (hay una versión nueva) y el pasajero, algo que acaba de
  // ocurrir (has guardado). El pasajero se pone delante unos segundos y luego
  // vuelve a verse el permanente, en vez de borrarlo para siempre.
  const [msgPermanente, setMsgPermanente] = useState<SettingsMsg>(null)
  const [msgPasajero, setMsgPasajero] = useState<SettingsMsg>(null)
  const msgTimer = useRef<number | null>(null)

  const showMessage = useCallback((ok: boolean, text: string, opciones?: OpcionesMensaje) => {
    const tono: TonoMensaje = opciones?.tono ?? (ok ? 'ok' : 'error')
    if (opciones?.permanente) {
      setMsgPermanente({ text, tono, permanente: true })
      return
    }
    if (opciones?.borrarPermanente) setMsgPermanente(null)
    if (!text) return
    // El temporizador anterior se cancela: dos avisos seguidos no pueden dejar
    // que el primero apague al segundo.
    if (msgTimer.current) window.clearTimeout(msgTimer.current)
    setMsgPasajero({ text, tono })
    msgTimer.current = window.setTimeout(() => setMsgPasajero(null), 5000)
  }, [])
  useEffect(() => () => { if (msgTimer.current) window.clearTimeout(msgTimer.current) }, [])
  // The permanent one comes from Diagnóstico (the version) and is about that area: it shows only while it is open.
  const msg = msgPasajero ?? (area === 'diagnostico' ? msgPermanente : null)

  // Hopping between areas loses nothing (every area stays mounted once open), so it asks nothing either.
  const chooseArea = useCallback((id: string | null) => {
    setArea(id)
    setMsgPasajero(null)
    const path = pathOf(id)
    if (window.location.pathname !== path) window.history.pushState({}, '', path)
    address.current = fullAddress()
  }, [])

  return (
    // Fills the page's height and no more: the header stays at the top and the content scrolls inside.
    <div className="aj-marco" data-tour="settings-content">
      <div className="page-header aj-no-encoge aj-cabecera">
        <div>
          <h1 className="page-title">{t('Configuración')}</h1>
          <div className="page-subtitle">{t('Ajustes, diagnóstico y backup')}</div>
        </div>
        <SettingsMessageSlot
          msg={msg ?? (loadError
            ? { text: t('No se pudo cargar el estado de mantenimiento: {error}', { error: loadError }), tono: 'error' }
            : null)}
        />
      </div>

      <div className="aj-cuerpo" id="aj-panel" tabIndex={-1}>
        <SettingsMessageContext.Provider key={reinicio} value={showMessage}>
          <ConfigTab
            area={area}
            onArea={chooseArea}
            status={status}
            statusError={loadError}
            onRefreshStatus={loadStatus}
            seccionPedida={seccionPedida}
            onSeccionAtendida={() => setSeccionPedida(null)}
          />
        </SettingsMessageContext.Provider>
      </div>
    </div>
  )
}
