import { useState, useEffect, useCallback, useRef } from 'react'
import { getMaintenanceStatus, type MaintenanceStatus } from '../api/maintenance'
import { useAlEntrar, useAlSalir } from '../context/SeccionVisible'
import {
  SettingsMessageContext, SettingsMessageSlot,
  type SettingsMsg, type TonoMensaje, type OpcionesMensaje,
} from './ajustes/mensajes'
import { CLAVE_IR_A_SECCION } from './ajustes/tipos'
import { ConfigTab, areaValida } from './ajustes/ConfigTab'
import { t } from '../i18n'

// The open area lives in the URL (/settings/<area>), so Back returns to the overview and a link can open an area.
function areaDeLaRuta(): string | null {
  const [pagina, area] = window.location.pathname.replace(/^\/+/, '').split('/')
  return pagina === 'settings' ? areaValida(area) : null
}

// ---------- Main page ----------
export function SettingsPage() {
  const [area, setArea] = useState<string | null>(areaDeLaRuta)
  const [status, setStatus] = useState<MaintenanceStatus | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  // Al salir de la sección se descartan los formularios: ya se ha confirmado, y la página sigue montada,
  // así que sin esto seguirían con cambios y preguntarían al navegar desde cualquier otra sección.
  const [reinicio, setReinicio] = useState(0)
  useAlSalir(() => { setReinicio(n => n + 1); setArea(null) })
  // La sección a la que se pidió ir desde otra pantalla (el asistente de subida).
  const [seccionPedida, setSeccionPedida] = useState<string | null>(null)
  useAlEntrar(() => {
    setArea(areaDeLaRuta())
    let id: string | null = null
    try { id = sessionStorage.getItem(CLAVE_IR_A_SECCION); sessionStorage.removeItem(CLAVE_IR_A_SECCION) } catch { /* ignore */ }
    if (id) setSeccionPedida(id)
  })

  // Back/Forward between areas: the shell only looks at the first segment, this page at the second.
  useEffect(() => {
    const onPop = () => { if (window.location.pathname.startsWith('/settings')) setArea(areaDeLaRuta()) }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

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
    // El temporizador anterior se cancela: dos avisos seguidos no pueden dejar
    // que el primero apague al segundo.
    if (msgTimer.current) window.clearTimeout(msgTimer.current)
    setMsgPasajero({ text, tono })
    msgTimer.current = window.setTimeout(() => setMsgPasajero(null), 5000)
  }, [])
  useEffect(() => () => { if (msgTimer.current) window.clearTimeout(msgTimer.current) }, [])
  const msg = msgPasajero ?? msgPermanente

  // Hopping between areas loses nothing (every form stays mounted), so it asks nothing either.
  const elegirArea = useCallback((id: string | null) => {
    setArea(id)
    setMsgPasajero(null)
    // El permanente lo pone Diagnóstico (versión) y habla de esa área: no se lleva a las demás.
    setMsgPermanente(null)
    const ruta = id ? `/settings/${id}` : '/settings'
    if (window.location.pathname !== ruta) window.history.pushState({}, '', ruta)
  }, [])

  return (
    // Llena el alto de la página y no más: la cabecera se queda fija arriba y el contenido se desplaza por dentro.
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
            onArea={elegirArea}
            status={status}
            errorEstado={loadError}
            onRefreshStatus={loadStatus}
            seccionPedida={seccionPedida}
            onSeccionAtendida={() => setSeccionPedida(null)}
          />
        </SettingsMessageContext.Provider>
      </div>
    </div>
  )
}
