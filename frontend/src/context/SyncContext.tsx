import { createContext, useContext, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  startLibrarySync as apiStartLibrarySync,
  getLibrarySyncProgress,
  emuSync,
  getEmuSyncProgress,
  getEmuSyncStatus,
  type LibrarySyncProgress,
  type EmuSyncProgress,
  type EmuSyncStatus,
  type EmuSyncMode,
} from '../api/library'
import { syncRequests, getSyncStatus, getRequestsSyncProgress, type RequestsSyncProgress } from '../api/requests'
import { suscribirse, canalVivo } from '../api/eventos'
import type { RequestSyncStatusResponse } from '../types/api'
import { formatNumero } from '../utils/format'
import { ApiClientError } from '../api/client'
import { pasosDeSincronizarTodo, type PasoSincronizacion } from '../utils/sincronizarTodo'
import { t } from '../i18n'

// Failed progress reads in a row a follow loop lets go by before it gives up.
const FALLOS_SEGUIDOS_MAX = 5

// Wraps a progress read so a few failures in a row (a network blip, the server restarting) return null instead of
// ending the follow loop: giving up on the first one hid the bar and re-enabled the buttons while the sync went on.
// After FALLOS_SEGUIDOS_MAX in a row it throws the last error, as before. A 4xx (401 above all) is thrown at once.
function lectorTolerante<T>(leer: () => Promise<T>): () => Promise<T | null> {
  let fallos = 0
  return async () => {
    try {
      const p = await leer()
      fallos = 0
      return p
    } catch (e) {
      // A 4xx is an answer, not a blip: a 401 must reach the session handling at once, and retrying another won't help.
      if (e instanceof ApiClientError && e.status >= 400 && e.status < 500) throw e
      if (++fallos >= FALLOS_SEGUIDOS_MAX) throw e
      return null
    }
  }
}

// Global sync state, shared by every page (Dashboard / Biblioteca / Peticiones).
// The pages are unmounted when you switch tabs, so if this state lived inside a
// page a running sync would "disappear" on navigation and its button would let
// you launch it again. Hosting it here keeps one source of truth: the same
// progress card and the same disabled buttons show up on every tab, and the
// backend throttle is never bypassed.
//
// El progreso va aparte (`SyncProgressContext`): cambia en cada lectura, cada 800 ms mientras dura una sincronización,
// y lo pinta solo la barra de arriba. Junto con lo demás repintaba en cada lectura todas las secciones montadas,
// también las ocultas, que solo miran si hay algo sincronizándose y `lastInvalidatedAt`.
interface SyncContextValue {
  // Library (Radarr/Sonarr) sync
  libSyncing: boolean
  startLibrarySync: () => void
  // Catalog sync, of every tracker with a key
  catalogSyncing: boolean
  catalogStatus: EmuSyncStatus | null
  startCatalogSync: (mode?: EmuSyncMode) => void
  refreshCatalogStatus: () => void
  // Requests sync, of every tracker with a key
  requestsSyncing: boolean
  requestsStatus: RequestSyncStatusResponse | null
  startRequestsSync: (force: boolean) => void
  refreshRequestsStatus: () => void
  // True while any of the three syncs above is running — buttons for the
  // OTHER sync types use this to disable themselves, since running two syncs
  // at once caused a visual glitch in the top bar.
  isAnySyncing: boolean
  // «Sincronizar todo»: lanza la biblioteca, el catálogo y las peticiones una tras otra, con los mismos
  // arranques de arriba (misma barra, mismos avisos). `todoPendiente` es que aún queda algún paso por lanzar.
  startAllSync: () => void
  todoPendiente: boolean
  // Marca creciente: "lo que tengas cargado ya no vale, vuelve a pedirlo".
  // La sección que se esté viendo recarga al momento; las demás están
  // montadas pero ocultas y lo hacen al volver a ellas (ver SeccionVisible).
  // Sube por dos hechos, no por el paso del tiempo: termina una
  // sincronización, o vuelves a la pestaña del navegador.
  lastInvalidatedAt: number
}

// Lo que cambia mientras corre una sincronización: lo que lleva cada una y el aviso de cómo terminó.
interface SyncProgressValue {
  libProgress: LibrarySyncProgress | null
  catalogProgress: EmuSyncProgress | null
  requestsProgress: RequestsSyncProgress | null
  // Last completion message, shown as a toast in the topbar's sync row (see
  // SyncProgressBanner) — green on success, red on error, auto-dismissed
  // after 5s. Shared by Biblioteca/catálogo/Peticiones syncs alike, so it's
  // a single value rather than one per sync type.
  message: string | null
  messageIsError: boolean
  messageFadingOut: boolean
}

// Dos invalidaciones más juntas que esto se cuentan como una. No es un plazo
// de caducidad —eso se quitó a propósito— sino un aglutinador: ahora hay tres
// cosas que pueden pedir lo mismo casi a la vez (el aviso del servidor, el
// bucle que sigue la sincronización, y volver a la pestaña), y recargarlo todo
// tres veces seguidas no aporta nada. También cubre el alternar rápido entre
// ventanas, que es para lo que SWR tiene su propio estrangulamiento.
const AGLUTINAR_MS = 2000

export const SyncContext = createContext<SyncContextValue | null>(null)

export function useSync(): SyncContextValue {
  const ctx = useContext(SyncContext)
  if (!ctx) throw new Error('useSync must be used within <SyncProvider>')
  return ctx
}

export const SyncProgressContext = createContext<SyncProgressValue | null>(null)

export function useSyncProgress(): SyncProgressValue {
  const ctx = useContext(SyncProgressContext)
  if (!ctx) throw new Error('useSyncProgress must be used within <SyncProvider>')
  return ctx
}

export function SyncProvider({ children }: { children: React.ReactNode }) {
  const [libSyncing, setLibSyncing] = useState(false)
  const [libProgress, setLibProgress] = useState<LibrarySyncProgress | null>(null)
  const [catalogSyncing, setCatalogSyncing] = useState(false)
  const [catalogProgress, setCatalogProgress] = useState<EmuSyncProgress | null>(null)
  const [catalogStatus, setCatalogStatus] = useState<EmuSyncStatus | null>(null)
  const [requestsSyncing, setRequestsSyncing] = useState(false)
  const [requestsProgress, setRequestsProgress] = useState<RequestsSyncProgress | null>(null)
  const [requestsStatus, setRequestsStatus] = useState<RequestSyncStatusResponse | null>(null)
  const [message, setMessageText] = useState<string | null>(null)
  const [messageIsError, setMessageIsError] = useState(false)
  const [messageFadingOut, setMessageFadingOut] = useState(false)
  const [lastInvalidatedAt, setLastInvalidatedAt] = useState(0)
  const [pasosPendientes, setPasosPendientes] = useState<PasoSincronizacion[]>([])
  const isAnySyncing = libSyncing || catalogSyncing || requestsSyncing

  const messageTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const messageFadeTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  // Shows a completion toast for 5s (then a 300ms fade) — green on success,
  // red on error.
  const ultimoFue = useRef({ error: false })
  const showMessage = useCallback((text: string, isError: boolean) => {
    ultimoFue.current.error = isError
    if (messageTimer.current) clearTimeout(messageTimer.current)
    if (messageFadeTimer.current) clearTimeout(messageFadeTimer.current)
    setMessageFadingOut(false)
    setMessageIsError(isError)
    setMessageText(text)
    messageTimer.current = setTimeout(() => {
      setMessageFadingOut(true)
      messageFadeTimer.current = setTimeout(() => {
        setMessageText(null)
        setMessageFadingOut(false)
      }, 300)
    }, 5000)
  }, [])

  // Clears any toast still showing/fading right as a NEW sync starts, so it
  // can't linger on top of (or alongside) the fresh progress chip.
  const hideMessage = useCallback(() => {
    ultimoFue.current.error = false
    if (messageTimer.current) clearTimeout(messageTimer.current)
    if (messageFadeTimer.current) clearTimeout(messageFadeTimer.current)
    setMessageFadingOut(false)
    setMessageText(null)
  }, [])

  // Guards so a resume-on-mount check can't start a second polling loop, and a
  // double click can't fire two syncs.
  const libBusy = useRef(false)
  const catalogBusy = useRef(false)
  const requestsBusy = useRef(false)

  // "Nada de lo cargado vale ya, volved a pedirlo".
  //
  // Ojo con lo que NO hace: no borra nada de la pantalla. Hubo una versión que
  // sí, y fue un error — volver de otra pestaña del navegador dispara esto, y
  // dejaba a todas las secciones sin nada que enseñar, así que entrar en
  // cualquiera de ellas volvía a sacar "Cargando…". Revalidar es refrescar por
  // detrás, no vaciar y empezar de cero.
  //
  // Se avisa a TODAS y no solo a la que parece afectada: una sincronización
  // toca varias a la vez (el catálogo cambia el "Llena / Sin petición" de
  // Biblioteca, y los tres contadores del Panel).
  //
  // One that falls inside the window is not dropped: it leaves a single reload for the end of the window. The first
  // notice of a burst may have been read before the last one's data was committed (each upload that ends refreshes
  // its requests' readiness on its own), and nothing else would reload the page.
  const ultimaInvalidacion = useRef(0)
  const invalidacionPendiente = useRef<ReturnType<typeof setTimeout> | null>(null)
  const invalidarTodo = useCallback(() => {
    const falta = AGLUTINAR_MS - (Date.now() - ultimaInvalidacion.current)
    if (falta > 0) {
      invalidacionPendiente.current ??= setTimeout(() => {
        invalidacionPendiente.current = null
        ultimaInvalidacion.current = Date.now()
        setLastInvalidatedAt(ultimaInvalidacion.current)
      }, falta)
      return
    }
    // A trailing reload whose time came but hasn't run yet would only repeat this one.
    if (invalidacionPendiente.current) {
      clearTimeout(invalidacionPendiente.current)
      invalidacionPendiente.current = null
    }
    ultimaInvalidacion.current = Date.now()
    setLastInvalidatedAt(ultimaInvalidacion.current)
  }, [])
  useEffect(() => () => {
    if (invalidacionPendiente.current) clearTimeout(invalidacionPendiente.current)
  }, [])

  const refreshCatalogStatus = useCallback(() => {
    getEmuSyncStatus().then(setCatalogStatus).catch(() => { /* optional */ })
  }, [])
  const refreshRequestsStatus = useCallback(() => {
    getSyncStatus().then(setRequestsStatus).catch(() => { /* optional */ })
  }, [])

  // ---- Library sync ----
  const followLibrary = useCallback(async () => {
    try {
      const leer = lectorTolerante(getLibrarySyncProgress)
      for (let i = 0; i < 3600; i++) {
        const p = await leer()
        if (p) setLibProgress(p)
        if (p && (p.done || !p.active)) {
          showMessage(p.error
            ? t('Error durante la sincronización: {error}', { error: p.error })
            : t('Sincronizado: {imported} elementos; {missing} no disponibles', { imported: formatNumero(p.imported), missing: formatNumero(p.missing) }), !!p.error)
          invalidarTodo()
          break
        }
        await new Promise(r => setTimeout(r, 800))
      }
    } finally {
      setLibProgress(null)
      setLibSyncing(false)
      libBusy.current = false
    }
  }, [invalidarTodo, showMessage])

  const startLibrarySync = useCallback(() => {
    if (libBusy.current) return
    libBusy.current = true
    setLibSyncing(true)
    hideMessage()
    setLibProgress({ active: true, done: false, phase: t('Iniciando…'), imported: 0, missing: 0, total: 0, instance: '', instance_type: '', error: null })
    apiStartLibrarySync(true)
      .then(() => followLibrary())
      .catch(() => {
        showMessage(t('Error durante la sincronización'), true)
        setLibProgress(null)
        setLibSyncing(false)
        libBusy.current = false
      })
  }, [followLibrary, hideMessage, showMessage])

  // ---- Catalog sync ----
  const followCatalog = useCallback(async () => {
    try {
      const leer = lectorTolerante(getEmuSyncProgress)
      for (let i = 0; i < 3600; i++) {
        const p = await leer()
        if (p) setCatalogProgress(p)
        if (p && (p.done || !p.active)) {
          const otros = p.error_otros ? `. ${p.error_otros}` : ''
          showMessage((p.error
            ? t('Error al sincronizar el catálogo: {error}', { error: p.error })
            : ((p.trackers_read ?? 1) > 1
              ? t('Catálogo de {n} trackers: {torrents} torrents', { n: p.trackers_read ?? 1, torrents: p.torrents })
              : t('Catálogo {tracker}: {torrents} torrents', { tracker: p.tracker_nombre ?? 'eMuwarez', torrents: p.torrents }))
              + (p.items ? t(', {items} elementos comparados', { items: p.items }) : '')) + otros, !!(p.error || otros))
          invalidarTodo()
          break
        }
        await new Promise(r => setTimeout(r, 800))
      }
    } finally {
      setCatalogProgress(null)
      setCatalogSyncing(false)
      catalogBusy.current = false
      refreshCatalogStatus()
    }
  }, [invalidarTodo, refreshCatalogStatus, showMessage])

  const startCatalogSync = useCallback((mode: EmuSyncMode = 'incremental') => {
    if (catalogBusy.current) return
    catalogBusy.current = true
    setCatalogSyncing(true)
    hideMessage()
    setCatalogProgress({ active: true, done: false, phase: t('Iniciando…'), torrents: 0, items: 0, page: 0, total_pages: null, eta_seconds: null, error: null })
    emuSync(mode)
      .then(() => followCatalog())
      .catch((e: unknown) => {
        // El límite de 1 por hora (429) no es un fallo: «Sincronizar todo» sigue con lo demás.
        showMessage(e instanceof Error ? e.message : t('Error al sincronizar el catálogo'), !(e instanceof ApiClientError && e.status === 429))
        setCatalogProgress(null)
        setCatalogSyncing(false)
        catalogBusy.current = false
        refreshCatalogStatus()
      })
  }, [followCatalog, refreshCatalogStatus, hideMessage, showMessage])

  // ---- Requests sync (en segundo plano: se sigue su progreso, no una petición colgada) ----
  const followRequests = useCallback(async () => {
    try {
      const leer = lectorTolerante(getRequestsSyncProgress)
      for (let i = 0; i < 3600; i++) {
        const p = await leer()
        if (p) setRequestsProgress(p)
        if (p && (p.done || !p.active)) {
          const otros = p.error_otros ? ` ${p.error_otros}` : ''
          const texto = p.error ? t('Error al sincronizar las peticiones: {error}', { error: p.error }) : p.message || t('Peticiones sincronizadas')
          showMessage((otros && !/[.!?]$/.test(texto) ? `${texto}.` : texto) + otros,
            !!(p.error || otros))
          invalidarTodo()
          break
        }
        await new Promise(r => setTimeout(r, 800))
      }
    } finally {
      setRequestsProgress(null)
      setRequestsSyncing(false)
      requestsBusy.current = false
      refreshRequestsStatus()
    }
  }, [invalidarTodo, refreshRequestsStatus, showMessage])

  const startRequestsSync = useCallback((force: boolean) => {
    if (requestsBusy.current) return
    requestsBusy.current = true
    setRequestsSyncing(true)
    hideMessage()
    setRequestsProgress({ active: true, done: false, phase: t('Iniciando…'), page: 0, total_pages: null, imported: 0, message: '', error: null })
    const terminar = () => {
      setRequestsProgress(null)
      setRequestsSyncing(false)
      requestsBusy.current = false
      refreshRequestsStatus()
    }
    syncRequests(force)
      .then(res => {
        if (res.status === 'started') return followRequests()
        // "throttled" y "busy" llegan con ok: false y su propio mensaje.
        showMessage(res.message, !res.ok)
        terminar()
      })
      // Un fallo de verdad: el mensaje del servidor (el detail del 502).
      .catch((e: unknown) => {
        showMessage(e instanceof Error ? e.message : t('Error al sincronizar las peticiones'), true)
        terminar()
      })
  }, [followRequests, refreshRequestsStatus, hideMessage, showMessage])

  // ---- Sincronizar todo ----
  // Cada paso se lanza cuando no queda ninguna sincronización en marcha. Si el que acaba de terminar fue un error
  // (su aviso sigue en la barra), se para: el siguiente lo taparía.
  const startAllSync = useCallback(() => {
    if (libBusy.current || catalogBusy.current || requestsBusy.current) return
    ultimoFue.current.error = false
    setPasosPendientes(pasosDeSincronizarTodo(catalogStatus, requestsStatus))
  }, [catalogStatus, requestsStatus])

  useEffect(() => {
    if (!pasosPendientes.length || isAnySyncing) return
    const [paso, ...resto] = pasosPendientes
    if (ultimoFue.current.error) { setPasosPendientes([]); return }
    setPasosPendientes(resto)
    if (paso === 'biblioteca') startLibrarySync()
    else if (paso === 'catalogo') startCatalogSync('incremental')
    else startRequestsSync(false)
  }, [pasosPendientes, isAnySyncing, startLibrarySync, startCatalogSync, startRequestsSync])

  // Una sincronización de peticiones ya en marcha (la programada, otra pestaña o una recarga de página): se sigue.
  const checkAndResumeRequestsSync = useCallback(() => {
    if (requestsBusy.current) return
    getRequestsSyncProgress().then(p => {
      if (p.active && !p.done && !requestsBusy.current) {
        requestsBusy.current = true
        setRequestsSyncing(true)
        setRequestsProgress(p)
        // Returned so a loop that ends on an error (a 401) lands in the catch below, not as an unhandled rejection.
        return followRequests()
      }
    }).catch(() => { /* ignore */ })
  }, [followRequests])

  // Checks for a library (Radarr/Sonarr) sync already running server-side and
  // hands off to the normal follow loop if one is found — reused both on
  // mount (resuming one started before a page reload) and by the ambient
  // poll below (catching one a scheduled task started later, with nobody
  // having clicked anything in this tab).
  const checkAndResumeLibrarySync = useCallback(() => {
    if (libBusy.current) return
    getLibrarySyncProgress().then(p => {
      if (p.active && !p.done && !libBusy.current) {
        libBusy.current = true
        setLibSyncing(true)
        setLibProgress(p)
        return followLibrary()
      }
    }).catch(() => { /* ignore */ })
  }, [followLibrary])

  // A catalog sync already running (the scheduled one, MCP, another tab or a page reload): it is followed, so the bar
  // shows and its buttons stay off instead of a click getting the server's 429.
  const checkAndResumeCatalogSync = useCallback(() => {
    if (catalogBusy.current) return
    getEmuSyncProgress().then(p => {
      if (p.active && !p.done && !catalogBusy.current) {
        catalogBusy.current = true
        setCatalogSyncing(true)
        setCatalogProgress(p)
        return followCatalog()
      }
    }).catch(() => { /* ignore */ })
  }, [followCatalog])

  // Load throttle statuses once, and resume any sync already running in the
  // background (e.g. started on another tab, or before a page reload).
  useEffect(() => {
    refreshCatalogStatus()
    refreshRequestsStatus()
    checkAndResumeLibrarySync()
    checkAndResumeRequestsSync()
    checkAndResumeCatalogSync()
  }, [refreshCatalogStatus, refreshRequestsStatus, checkAndResumeLibrarySync, checkAndResumeRequestsSync, checkAndResumeCatalogSync])

  // Una tarea programada (el tic automático, o "Ejecutar ahora" en Tareas)
  // puede arrancar una sincronización sin que nadie toque nada en esta
  // pestaña. La comprobación al montar solo pilla las que YA estaban
  // corriendo, así que hacía falta enterarse de las que empiezan después: eso
  // era un sondeo cada 8 segundos, y ahora lo dice el servidor al empezar. En
  // cuanto se detecta, el bucle de seguimiento de siempre toma el relevo.
  //
  // El sondeo se queda de red de seguridad, muy espaciado: sin él, con el
  // canal caído la barra de arriba no aparecería nunca para una
  // sincronización que no hayas lanzado tú.
  // The notice names the sync that started (`que`): only that one's progress is read.
  useEffect(() => suscribirse('sync-empezada', aviso => {
    const que = aviso?.que
    if (que === 'biblioteca') { if (!libBusy.current) checkAndResumeLibrarySync() }
    else if (que === 'peticiones') { if (!requestsBusy.current) checkAndResumeRequestsSync() }
    else if (que === 'catalogo') { if (!catalogBusy.current) checkAndResumeCatalogSync() }
  }), [checkAndResumeLibrarySync, checkAndResumeRequestsSync, checkAndResumeCatalogSync])

  useEffect(() => {
    let vivo = true
    let timer: ReturnType<typeof setTimeout> | undefined
    // Encadenado en vez de setInterval: así cada vuelta vuelve a mirar si el
    // canal está en pie, sin tener que suscribirse también a eso aquí.
    const tic = () => {
      if (!libBusy.current) checkAndResumeLibrarySync()
      if (!requestsBusy.current) checkAndResumeRequestsSync()
      if (vivo) timer = setTimeout(tic, canalVivo() ? 60_000 : 8000)
    }
    timer = setTimeout(tic, canalVivo() ? 60_000 : 8000)
    return () => { vivo = false; if (timer) clearTimeout(timer) }
  }, [checkAndResumeLibrarySync, checkAndResumeRequestsSync])

  // Volver a la pestaña revalida. Es `refetchOnWindowFocus`, que SWR y TanStack
  // Query traen activado por defecto, y es lo que sustituye al plazo de
  // caducidad que tenía la caché: el caso que aquel intentaba cubrir a ciegas
  // era la pestaña abierta toda la noche, y esto lo cubre sabiendo cuándo pasa
  // en vez de suponerlo. Importa sobre todo para Biblioteca, que es la única
  // que no repide por su cuenta: sin esto se queda con lo de anoche hasta que
  // la toques.
  //
  // Se estrangula a 5 segundos (el valor por defecto de SWR): alternar entre
  // ventanas es algo que se hace muchas veces seguidas, y cada vuelta dispara
  // una recarga completa de la página montada.
  useEffect(() => {
    const alVolver = () => {
      if (document.visibilityState !== 'visible') return
      invalidarTodo()
    }
    document.addEventListener('visibilitychange', alVolver)
    return () => document.removeEventListener('visibilitychange', alVolver)
  }, [invalidarTodo])

  // El aviso del servidor cuando termina una sincronización, la haya lanzado
  // este navegador o no — la programada, o la de otra pestaña, que hasta ahora
  // se descubrían por casualidad cuando al sondeo de turno le tocaba pasar por
  // ahí. Si el canal no levanta, se reintenta solo y no se rompe nada.
  useEffect(() => suscribirse('sync-terminada', () => invalidarTodo()), [invalidarTodo])

  // Memorizados: un objeto nuevo en cada pintado del proveedor repintaría a todos los que lo leen.
  const todoPendiente = pasosPendientes.length > 0
  const value = useMemo<SyncContextValue>(() => ({
    libSyncing, startLibrarySync,
    catalogSyncing, catalogStatus, startCatalogSync, refreshCatalogStatus,
    requestsSyncing, requestsStatus, startRequestsSync, refreshRequestsStatus,
    isAnySyncing, startAllSync, todoPendiente, lastInvalidatedAt,
  }), [libSyncing, startLibrarySync, catalogSyncing, catalogStatus, startCatalogSync, refreshCatalogStatus,
    requestsSyncing, requestsStatus, startRequestsSync, refreshRequestsStatus, isAnySyncing, startAllSync,
    todoPendiente, lastInvalidatedAt])
  const progreso = useMemo<SyncProgressValue>(() => ({
    libProgress, catalogProgress, requestsProgress, message, messageIsError, messageFadingOut,
  }), [libProgress, catalogProgress, requestsProgress, message, messageIsError, messageFadingOut])
  return (
    <SyncContext.Provider value={value}>
      <SyncProgressContext.Provider value={progreso}>{children}</SyncProgressContext.Provider>
    </SyncContext.Provider>
  )
}
