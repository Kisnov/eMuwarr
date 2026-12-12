// @vitest-environment jsdom
// Fija el comportamiento de Configuración (guardar, cambios sin guardar, secretos enmascarados,
// confirmaciones de VACUUM y de restaurar) para poder partir la página sin cambiarlo. The page is an overview of
// areas and one area per address (/settings/<area>); every config area stays mounted, hidden, so most tests can
// reach a field without opening its area first.
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SettingsData } from '../../api/settings'
import type { IntegrationTestResult } from '../../api/integrationTests'

vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn(), updateSettings: vi.fn() }))
vi.mock('../../api/maintenance', () => ({
  getMaintenanceStatus: vi.fn(), createBackup: vi.fn(), listBackups: vi.fn(), downloadBackup: vi.fn(),
  uploadBackup: vi.fn(), restoreBackup: vi.fn(), runIntegrityCheck: vi.fn(), runVacuum: vi.fn(),
  getVersionInfo: vi.fn(), getDiagnosticoRuntime: vi.fn(),
}))
vi.mock('../../api/integrationTests', () => ({
  testTmdbConnection: vi.fn(), testEmuwarezConnection: vi.fn(), testQbitConnection: vi.fn(), testImghostConnection: vi.fn(),
  testTrackerConnection: vi.fn(),
}))
vi.mock('../../api/notifications', () => ({ testDiscordNotification: vi.fn(), testTelegramNotification: vi.fn() }))
vi.mock('../../api/auth', () => ({
  getMe: vi.fn(), changeCredentials: vi.fn(), getSessions: vi.fn(), closeOtherSessions: vi.fn(),
}))
vi.mock('../../api/system', () => ({ getUploadConcurrencyEstimate: vi.fn() }))
vi.mock('../../api/widget', () => ({
  getWidgetKeyStatus: vi.fn(), generateWidgetKey: vi.fn(), removeWidgetKey: vi.fn(),
}))

import { fetchSettings, updateSettings } from '../../api/settings'
import {
  getMaintenanceStatus, listBackups, getVersionInfo, getDiagnosticoRuntime, runVacuum, restoreBackup,
} from '../../api/maintenance'
import { testEmuwarezConnection, testImghostConnection, testQbitConnection, testTrackerConnection } from '../../api/integrationTests'
import { testDiscordNotification } from '../../api/notifications'
import { getMe, changeCredentials, getSessions, closeOtherSessions } from '../../api/auth'
import { getWidgetKeyStatus, generateWidgetKey, removeWidgetKey } from '../../api/widget'
import { hasUnsavedChanges, setLeavePrompt } from '../../utils/unsavedGuard'
import { SettingsPage } from '../SettingsPage'
import { formatDate } from '../../utils/format'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const AJUSTES: SettingsData = {
  default_release_tag: 'GRUPO',
  upload_tags: ['GRUPO', 'OTRO'],
  provider_priority_order: ['netflix'],
  tmdb_watch_region: 'ES',
  tmdb_localize_series_titles: true,
  qbit_url: 'http://qbit:8080',
  qbit_tag: 'Subidas',
  qbit_public_url: null,
  source_engine_enabled: false,
  emu_add_logo: true,
  upload_sin_grupo: false,
  requests_exclude_groups: true,
  requests_excluded_groups: 'HDZ, TLD, TMD, HDTEAM, GSA',
  emu_per_episode_screens: false,
  descripcion_plantilla: null,
  remux_track_mode: 'solo_renombrar',
  remux_no_reflink_copies: false,
  qbit_username: 'admin',
  qbit_password_configured: true,
  qbit_qui_configured: false,
  qbit_configured: true,
  image_hosts_available: [
    { id: 'imgbox', label: 'imgbox', needs_key: false, url: 'https://imgbox.com' },
    { id: 'imgbb', label: 'imgbb', needs_key: true, url: 'https://imgbb.com' },
  ],
  image_hosts_enabled: ['imgbb'],
  image_host_keys_configured: [],
  tmdb_api_key_configured: true,
  tmdb_api_key_masked: 'tmdb****1234',
  emu_api_key_configured: true,
  emu_api_key_masked: 'emu****5678',
  other_trackers: [
    { id: 'nobs', nombre: 'N.O.B.S', url: 'https://nobs.rawsmoke.net', configured: true, masked: 'nobs…1234' },
    { id: 'mnv', nombre: 'Milnueve', url: 'https://tracker.milnueve.cc', configured: false, masked: null },
  ],
  marcas_por_tracker: { nobs: null, mnv: { personal_release: ['OTRO'], anonimos: [] } },
  emu_username: 'gabriel',
  uploadrr_path: null,
  uploadrr_runtime_type: 'uploadrr_emu',
  uploadrr_python_path: null,
  uploadrr_timeout: 600,
  uploadrr_allowed_roots: ['/data'],
  notify_discord_enabled: true,
  notify_discord_webhook_configured: true,
  notify_discord_webhook_masked: 'https://discord****abcd',
  notify_telegram_enabled: false,
  notify_telegram_bot_token_configured: false,
  notify_telegram_bot_token_masked: null,
  notify_telegram_chat_id: '',
  notify_ui_enabled: true,
  notify_event_types: [{ code: 'upload_done', label: 'Subida terminada' }],
  notify_ui_events: ['upload_done'],
  notify_discord_events: [],
  notify_telegram_events: [],
  notify_lote_modo: 'por_subida',
  series_ignore_specials: true,
  sincronizar_al_volver_instancia: true,
  recent_activity_limit: 100,
  ui_language: 'es',
  upload_max_concurrent: 1,
  path_mappings: [],
}

const COPIA = {
  name: 'copia-1.tar.gz', path: '/b/copia-1.tar.gz', size_bytes: 2048,
  created_at: '2026-11-01T10:00:00', tipo: 'manual' as const, con_claves: false,
}

let raiz: Root
let contenedor: HTMLDivElement

async function esperar() {
  await act(async () => { await new Promise(r => setTimeout(r, 0)) })
}

async function montar(estricto = false, ruta = '/settings') {
  window.history.replaceState({}, '', ruta)
  contenedor = document.createElement('div')
  document.body.appendChild(contenedor)
  raiz = createRoot(contenedor)
  await act(async () => { raiz.render(estricto ? <StrictMode><SettingsPage /></StrictMode> : <SettingsPage />) })
  await esperar()
}

// Inside one area (`[data-area]`), or anywhere when no area is given.
const dentro = (area?: string): ParentNode => (area ? document.querySelector(`[data-area="${area}"]`)! : document.body)

function boton(texto: string, area?: string): HTMLButtonElement {
  const b = [...dentro(area).querySelectorAll('button')].find(x => x.textContent?.trim() === texto)
  if (!b) throw new Error(`No hay botón «${texto}»`)
  return b as HTMLButtonElement
}

function porPlaceholder(texto: string): HTMLInputElement {
  const i = [...document.body.querySelectorAll('input')].find(x => x.placeholder.startsWith(texto))
  if (!i) throw new Error(`No hay campo con placeholder «${texto}»`)
  return i
}

// El campo de la etiqueta que empieza por `texto`: el control de su misma fila.
function campo(texto: string, area?: string): HTMLInputElement {
  const l = [...dentro(area).querySelectorAll('label')].find(x => x.textContent?.trim().startsWith(texto))
  const i = l?.closest('.form-group')?.querySelector('input')
  if (!i) throw new Error(`No hay campo «${texto}»`)
  return i
}

// The «Probar conexión» buttons of an area, in its order.
const probarEn = (area: string) => [...dentro(area).querySelectorAll<HTMLButtonElement>('button')].filter(b => b.textContent === 'Probar conexión')

async function pulsar(el: Element) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })) })
  await esperar()
}

// Opens an area the way a person does: its row on the overview or, inside an area, its link in the side list.
async function abrirArea(id: string) {
  const enlace = [...document.querySelectorAll<HTMLAnchorElement>(`a[href="/settings/${id}"]`)]
    .find(a => !a.closest('[hidden]') && (a.matches('.aj-fila-area') || a.matches('.aj-lateral__enlace')))
  if (!enlace) throw new Error(`No hay enlace a «${id}»`)
  await pulsar(enlace)
  await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
}

const abierta = () => [...document.querySelectorAll<HTMLElement>('[data-area]')].filter(e => !e.hidden).map(e => e.dataset.area)

async function escribir(el: HTMLInputElement | HTMLSelectElement, valor: string) {
  await act(async () => {
    const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
    Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, valor)
    el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
  })
}

const texto = () => document.body.textContent ?? ''
// La barra de guardado de Configuración, con su contador.
const hayCambios = () => /campos? (ha|han) cambiado/.test(texto())

beforeEach(() => {
  vi.mocked(fetchSettings).mockImplementation(async () => structuredClone(AJUSTES))
  // Como el servidor: devuelve los ajustes ya guardados, y las rutas permitidas como lista.
  vi.mocked(updateSettings).mockImplementation(async p => ({
    ...structuredClone(AJUSTES), ...p, clear: undefined,
    uploadrr_allowed_roots: typeof p.uploadrr_allowed_roots === 'string' ? p.uploadrr_allowed_roots.split(',').map(x => x.trim()) : AJUSTES.uploadrr_allowed_roots,
  } as unknown as SettingsData))
  vi.mocked(getMaintenanceStatus).mockResolvedValue({
    ok: true,
    config_inventory: { config_dir: '/config', exists: true, files: [], total_size_bytes: 0 },
    database: { ok: true, db_path: '/config/app.db', size_bytes: 4096, page_count: 4, freelist_count: 0, fragmentation_pct: 0 },
    backups_count: 1,
    latest_backup: null,
  })
  vi.mocked(listBackups).mockResolvedValue({ ok: true, backups: [COPIA], count: 1, backup_dir: '/b' })
  vi.mocked(getVersionInfo).mockResolvedValue({ version: '0.14.0', estado: 'al_dia', ultima: {} })
  vi.mocked(getDiagnosticoRuntime).mockResolvedValue({ ok: true, checks: [], warnings: [], errors: [] })
  vi.mocked(getMe).mockResolvedValue({ username: 'admin' } as Awaited<ReturnType<typeof getMe>>)
  vi.mocked(getWidgetKeyStatus).mockResolvedValue({ configurada: false })
  vi.mocked(getSessions).mockResolvedValue({
    sessions: [
      { id: 1, current: true, created_at: '2026-11-01T10:00:00', last_used_at: '2026-11-01T10:00:00', user_agent: null, ip_address: '1.1.1.1' },
      { id: 2, current: false, created_at: '2026-10-01T10:00:00', last_used_at: '2026-10-02T10:00:00', user_agent: null, ip_address: '2.2.2.2' },
    ],
    inactive_days: 30,
  })
})

afterEach(async () => {
  await act(async () => { raiz.unmount() })
  contenedor.remove()
  setLeavePrompt(null)
  vi.clearAllMocks()
  window.history.replaceState({}, '', '/')
})

describe('Configuración: el formulario compartido', () => {
  it('carga los ajustes, enseña las claves enmascaradas y no vuelca ningún secreto en los campos', async () => {
    await montar()
    expect(fetchSettings).toHaveBeenCalledTimes(1)  // the notifications area reuses the page's read
    expect(texto()).toContain('emu****5678')
    expect(texto()).toContain('tmdb****1234')
    expect(porPlaceholder('API key de eMuwarez').value).toBe('')
    expect(porPlaceholder('API key de TMDb').value).toBe('')
    // qBittorrent: hay contraseña guardada, el campo solo lo insinúa
    const pass = campo('Contraseña', 'qbittorrent')
    expect(pass.value).toBe('')
    expect(pass.placeholder).toBe('••••••••')
    expect(dentro('qbittorrent').textContent).toContain('dejar vacío para mantener la actual')
    expect(campo('Tag').value).toBe('Subidas')
    expect(document.querySelector('[data-tour="settings-content"]')).not.toBeNull()
    expect(hayCambios()).toBe(false)
  })

  it('el paso «Configuración» del tour encuentra su marco en la vista general y en cada área', async () => {
    await montar()
    expect(document.querySelectorAll('[data-tour="settings-content"]')).toHaveLength(1)
    for (const id of ['emuwarez', 'notificaciones', 'diagnostico', 'backup']) {
      await abrirArea(id)
      expect(document.querySelectorAll('[data-tour="settings-content"]')).toHaveLength(1)
    }
  })

  it('un cambio marca «Cambios sin guardar», registra el guardián y guardar envía solo lo cambiado más el resto del formulario', async () => {
    await montar()
    expect(hasUnsavedChanges()).toBe(false)
    await escribir(campo('Tag'), 'Nuevo')
    expect(hayCambios()).toBe(true)
    expect(hasUnsavedChanges()).toBe(true)

    await pulsar(boton('Guardar'))
    expect(updateSettings).toHaveBeenCalledTimes(1)
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload).toMatchObject({
      default_release_tag: 'GRUPO',
      upload_tags: ['GRUPO', 'OTRO'],
      tmdb_watch_region: 'ES',
      tmdb_localize_series_titles: true,
      qbit_url: 'http://qbit:8080',
      qbit_public_url: '',
      qbit_tag: 'Nuevo',
      qbit_username: 'admin',
      image_hosts_enabled: ['imgbb'],
      uploadrr_allowed_roots: '/data',
      remux_track_mode: 'solo_renombrar',
      upload_max_concurrent: 1,
    })
    // sin escribir una clave nueva no viaja ninguna
    for (const k of ['tmdb_api_key', 'emu_api_key', 'tracker_api_keys', 'qbit_password', 'qbit_qui_proxy_url', 'clear']) {
      expect(payload).not.toHaveProperty(k)
    }
    expect(texto()).toContain('✓ Configuración guardada')
    expect(hayCambios()).toBe(false)
    expect(hasUnsavedChanges()).toBe(false)
  })

  it('una clave nueva viaja al guardar y el campo se vacía después', async () => {
    await montar()
    await escribir(porPlaceholder('API key de eMuwarez'), '  clave-nueva  ')
    await escribir(porPlaceholder('API key de TMDb'), 'tmdb-nueva')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.emu_api_key).toBe('clave-nueva')
    expect(payload.tmdb_api_key).toBe('tmdb-nueva')
    expect(porPlaceholder('API key de eMuwarez').value).toBe('')
    expect(porPlaceholder('API key de TMDb').value).toBe('')
    expect(hayCambios()).toBe(false)
  })

  it('quitar la contraseña de qBittorrent la manda en `clear` y se puede deshacer', async () => {
    await montar()
    await pulsar(boton('Quitar la contraseña'))
    expect(campo('Contraseña', 'qbittorrent').placeholder).toBe('Se quitará al guardar')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('No quitarla'))
    expect(hayCambios()).toBe(false)
    await pulsar(boton('Quitar la contraseña'))
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toMatchObject({ clear: ['qbit_password'] })
  })

  it('la clave de N.O.B.S viaja al guardar sin espacios, y la de Milnueve no si no se escribe', async () => {
    await montar()
    expect(texto()).toContain('nobs…1234')
    expect(porPlaceholder('API key de N.O.B.S').value).toBe('')
    await escribir(porPlaceholder('API key de N.O.B.S'), '  nobs-nueva  ')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.tracker_api_keys).toEqual({ nobs: 'nobs-nueva' })
    expect(payload).not.toHaveProperty('clear')
    expect(porPlaceholder('API key de N.O.B.S').value).toBe('')
    expect(hayCambios()).toBe(false)
  })

  it('a tracker the server adds gets its key field and travels by its id', async () => {
    vi.mocked(fetchSettings).mockResolvedValue({ ...structuredClone(AJUSTES), other_trackers: [...AJUSTES.other_trackers,
      { id: 'lt', nombre: 'Lat-Team', url: 'https://lat-team.com', configured: false, masked: null }] } as SettingsData)
    await montar()
    expect(texto()).toContain('Para subir también a N.O.B.S, Milnueve y Lat-Team')
    await escribir(porPlaceholder('API key de Lat-Team'), 'clave-lt')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].tracker_api_keys).toEqual({ lt: 'clave-lt' })
  })

  it('a tracker without a key shows it in a neutral tone: it is optional, nothing is blocked', async () => {
    await montar()
    const estado = (id: string) => document.querySelector(`[aria-controls="aj-tracker-${id}"] .aj-tracker__estado`)!
    expect(estado('nobs').className).toContain('aj-estado--ok')
    expect(estado('mnv').className).toContain('aj-estado--neutro')
    expect(estado('mnv').textContent).toBe('Sin clave')
    expect(dentro('otros-trackers').querySelector('.aj-estado--falta')).toBeNull()
  })

  it('las marcas de un tracker siguen a eMuwarez hasta marcarlas aparte', async () => {
    await montar()
    const igual = () => [...document.body.querySelectorAll<HTMLLabelElement>('label')]
      .filter(l => l.textContent?.trim() === 'Las mismas que en eMuwarez').map(l => l.querySelector('input')!)
    expect(igual().map(i => i.checked)).toEqual([true, false])  // N.O.B.S las de eMuwarez, Milnueve las suyas
    const deMilnueve = document.body.querySelector('[aria-label="Marcas de los grupos en Milnueve"]')!
    expect([...deMilnueve.querySelectorAll('input')].map(i => i.checked)).toEqual([false, false, true, false])
    await pulsar(igual()[0])
    expect(document.body.querySelector('[aria-label="Marcas de los grupos en N.O.B.S"]')).not.toBeNull()
    await pulsar(igual()[1])
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].marcas_por_tracker).toEqual({
      nobs: { personal_release: [], anonimos: [] }, mnv: null,
    })
  })

  it('«Quitar la clave» de N.O.B.S la manda en `clear`; Milnueve, sin clave guardada, no tiene el botón', async () => {
    await montar()
    expect([...document.body.querySelectorAll('button')].filter(x => x.textContent?.trim() === 'Quitar la clave')).toHaveLength(1)
    await pulsar(boton('Quitar la clave'))
    expect(campo('API key de N.O.B.S').placeholder).toBe('Se quitará al guardar')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.clear).toEqual(['nobs_api_key'])
    expect(payload).not.toHaveProperty('tracker_api_keys')
  })

  it('una URL de qBittorrent inválida no se guarda', async () => {
    await montar()
    await escribir(campo('URL del WebUI'), 'qbit.local')
    await pulsar(boton('Guardar'))
    expect(updateSettings).not.toHaveBeenCalled()
    expect(texto()).toContain('La URL de qBittorrent debe empezar por http:// o https://')
  })

  it('guardar con un campo mal escrito en un área cerrada abre esa área', async () => {
    await montar()
    await abrirArea('tmdb')
    await escribir(campo('URL del WebUI'), 'qbit.local')
    await pulsar(boton('Guardar'))
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(updateSettings).not.toHaveBeenCalled()
    expect(abierta()).toEqual(['qbittorrent'])
    expect(window.location.pathname).toBe('/settings/qbittorrent')
  })

  it('la URL pública de qBittorrent viaja al guardar, sin espacios', async () => {
    await montar()
    expect(campo('URL pública del WebUI').value).toBe('')
    await escribir(campo('URL pública del WebUI'), '  https://qbit.midominio.es  ')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toMatchObject({
      qbit_url: 'http://qbit:8080', qbit_public_url: 'https://qbit.midominio.es',
    })
  })

  it.each(['qbit.local', 'ftp://qbit.local', 'http://admin:clave@qbit.local:8080'])(
    'la URL pública «%s» no se guarda: sin http(s) o con usuario y contraseña', async (mala) => {
      await montar()
      await escribir(campo('URL pública del WebUI'), mala)
      await pulsar(boton('Guardar'))
      expect(updateSettings).not.toHaveBeenCalled()
      expect(texto()).toContain('La URL pública debe empezar por http:// o https://')
      expect(campo('URL pública del WebUI').getAttribute('aria-invalid')).toBe('true')
    })

  it('un grupo escrito sin pulsar «Añadir» también se guarda', async () => {
    await montar()
    await escribir(porPlaceholder('Añadir otro grupo'), 'TERCERO')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].upload_tags).toEqual(['GRUPO', 'OTRO', 'TERCERO'])
    expect(porPlaceholder('Añadir otro grupo').value).toBe('')
  })

  it('el botón Probar de qBittorrent usa lo escrito y enseña el resultado', async () => {
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await escribir(campo('Contraseña', 'qbittorrent'), 'secreta')
    await pulsar(probarEn('qbittorrent')[0])
    expect(testQbitConnection).toHaveBeenCalledWith({
      url: 'http://qbit:8080', username: 'admin', password: 'secreta', qui_proxy_url: undefined,
    })
  })

  it('el resultado de qBittorrent deja de verse al cambiar lo probado', async () => {
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await pulsar(probarEn('qbittorrent')[0])
    expect(texto()).toContain('✓ Conectado')
    await escribir(campo('Contraseña', 'qbittorrent'), 'otra')
    expect(texto()).not.toContain('✓ Conectado')
  })

  it('el resultado de eMuwarez es el de la clave probada: dice lo que no comprueba y se va al cambiarla', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({
      ok: true, service: 'emuwarez', status: 'connected', message: 'Lectura correcta; el permiso de subida no se comprueba',
      details: { solo_lectura: true },
    })
    await montar()
    await escribir(porPlaceholder('API key de eMuwarez'), ' nueva ')
    await pulsar(probarEn('emuwarez')[0])
    expect(testEmuwarezConnection).toHaveBeenCalledWith({ api_key: 'nueva' })
    expect(texto()).toContain('✓ Lectura correcta; el permiso de subida no se comprueba')
    await escribir(porPlaceholder('API key de eMuwarez'), 'otra')
    expect(texto()).not.toContain('Lectura correcta')
  })

  it('«Probar conexión» de N.O.B.S sin clave escrita prueba la guardada, y se puede repetir enseguida', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: false, service: 'nobs', status: 'invalid_key', message: 'N.O.B.S no acepta la API key: no es válida o ha caducado',
    })
    await montar()
    await pulsar(probarEn('otros-trackers')[0])
    expect(testTrackerConnection).toHaveBeenCalledWith('nobs', undefined)
    expect(texto()).toContain('✗ API key inválida')
    // sin espera: se puede volver a probar enseguida
    expect(probarEn('otros-trackers')[0].disabled).toBe(false)
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('el resultado de N.O.B.S se enseña y se va al cambiar la clave; Milnueve, sin clave, no se puede probar', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: false, service: 'nobs', status: 'rejected', message: 'N.O.B.S pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar',
    })
    await montar()
    // eMuwarez, N.O.B.S, Milnueve, TMDb y qBittorrent
    expect([...document.body.querySelectorAll('button')].filter(b => b.textContent === 'Probar conexión')).toHaveLength(5)
    const [nobs, milnueve] = probarEn('otros-trackers')
    expect(milnueve.disabled).toBe(true)
    await escribir(porPlaceholder('API key de N.O.B.S'), 'escrita')
    await pulsar(nobs)
    expect(testTrackerConnection).toHaveBeenCalledWith('nobs', 'escrita')
    expect(texto()).toContain('N.O.B.S pide una comprobación anti-bot desde esta IP')
    await escribir(porPlaceholder('API key de N.O.B.S'), 'escrita2')
    expect(texto()).not.toContain('comprobación anti-bot')
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('probar la clave guardada y guardar otra no deja a la vista el resultado de la anterior', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: true, service: 'nobs', status: 'connected', message: 'Lectura correcta; el permiso de subida no se comprueba',
      details: { solo_lectura: true },
    })
    await montar()
    await pulsar(probarEn('otros-trackers')[0])
    expect(texto()).toContain('Lectura correcta')
    vi.mocked(updateSettings).mockImplementationOnce(async p => ({
      ...structuredClone(AJUSTES), ...p, clear: undefined,
      other_trackers: AJUSTES.other_trackers.map(t => (t.id === 'nobs' ? { ...t, masked: 'nobs…9999' } : t)),
    } as unknown as SettingsData))
    await escribir(porPlaceholder('API key de N.O.B.S'), 'otra')
    await pulsar(boton('Guardar'))
    expect(porPlaceholder('API key de N.O.B.S').value).toBe('')
    expect(texto()).not.toContain('Lectura correcta')
  })

  it('el resultado de qBittorrent deja de verse al quitar el proxy de qui guardado (la prueba ya va sin él)', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_qui_configured: true }))
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await pulsar(probarEn('qbittorrent')[0])
    expect(texto()).toContain('✓ Conectado')
    await pulsar(boton('Quitar el proxy de qui'))
    expect(texto()).not.toContain('✓ Conectado')
  })

  it('el resultado de qBittorrent deja de verse al pulsar «Quitar la contraseña» y no vuelve al deshacerlo', async () => {
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await pulsar(probarEn('qbittorrent')[0])
    expect(texto()).toContain('✓ Conectado')
    await pulsar(boton('Quitar la contraseña'))
    expect(texto()).not.toContain('✓ Conectado')
    await pulsar(boton('No quitarla'))
    expect(texto()).not.toContain('✓ Conectado')
  })

  it('una prueba de qBittorrent en curso no enseña su resultado si entretanto se quita y se deja la contraseña', async () => {
    let responder!: (r: IntegrationTestResult) => void
    vi.mocked(testQbitConnection).mockReturnValue(new Promise(r => { responder = r }))
    await montar()
    await pulsar(probarEn('qbittorrent')[0])
    await pulsar(boton('Quitar la contraseña'))
    await pulsar(boton('No quitarla'))
    await act(async () => { responder({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' }) })
    await esperar()
    expect(texto()).not.toContain('✓ Conectado')
    expect(probarEn('qbittorrent')[0]).toBeTruthy()
  })

  it('una prueba en curso de la clave guardada de N.O.B.S no enseña su resultado si entretanto se guarda otra', async () => {
    let responder!: (r: IntegrationTestResult) => void
    vi.mocked(testTrackerConnection).mockReturnValue(new Promise(r => { responder = r }))
    await montar()
    await pulsar(probarEn('otros-trackers')[0])
    await escribir(porPlaceholder('API key de N.O.B.S'), 'otra')
    await pulsar(boton('Guardar'))
    expect(porPlaceholder('API key de N.O.B.S').value).toBe('')
    await act(async () => { responder({ ok: false, service: 'nobs', status: 'invalid_key', message: 'x' }) })
    await esperar()
    expect(texto()).not.toContain('✗ API key inválida')
  })

  it('corregir la clave guardada y guardarla no devuelve el resultado de la anterior, aunque la máscara sea la misma', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: false, service: 'nobs', status: 'invalid_key', message: 'N.O.B.S no acepta la API key: no es válida o ha caducado',
    })
    await montar()
    // la guardada (nobs…1234) no vale; se escribe otra con la misma máscara y se guarda
    await pulsar(probarEn('otros-trackers')[0])
    expect(texto()).toContain('✗ API key inválida')
    await escribir(porPlaceholder('API key de N.O.B.S'), 'nobsBBBB1234')
    await pulsar(boton('Guardar'))  // la máscara sigue siendo nobs…1234
    expect(porPlaceholder('API key de N.O.B.S').value).toBe('')
    expect(texto()).not.toContain('✗ API key inválida')
  })

  it('la clave de un proveedor de imágenes se comprueba antes de guardarla y se guarda aparte del botón global', async () => {
    vi.mocked(testImghostConnection).mockResolvedValue({ ok: true, service: 'imghost', status: 'ok', message: 'ok' })
    await montar()
    await pulsar(boton('API key'))
    const entrada = porPlaceholder('API key de imgbb')
    await escribir(entrada, ' kk ')
    // la clave sin guardar cuenta como cambio pendiente aunque el formulario no lo sea
    expect(hasUnsavedChanges()).toBe(true)
    await pulsar(boton('Guardar', 'proveedores-imagenes'))
    expect(testImghostConnection).toHaveBeenCalledWith('imgbb', 'kk')
    expect(updateSettings).toHaveBeenCalledWith({ image_host_keys: { imgbb: 'kk' } })
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    expect(hasUnsavedChanges()).toBe(false)
  })

  it('si la clave del proveedor de imágenes no vale, no se guarda y se queda el modal', async () => {
    vi.mocked(testImghostConnection).mockResolvedValue({ ok: false, service: 'imghost', status: 'invalid_key', message: 'Clave inválida' })
    await montar()
    await pulsar(boton('API key'))
    await escribir(porPlaceholder('API key de imgbb'), 'mala')
    await pulsar(boton('Guardar', 'proveedores-imagenes'))
    expect(updateSettings).not.toHaveBeenCalled()
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()
  })

  it('cambiar de área con cambios no pregunta ni pierde nada: lo escrito sigue y se guarda con lo demás', async () => {
    const preguntar = vi.fn()
    setLeavePrompt(preguntar)
    await montar()
    await abrirArea('qbittorrent')
    await escribir(campo('Tag'), 'Nuevo')
    await abrirArea('notificaciones')
    expect(preguntar).not.toHaveBeenCalled()
    expect(abierta()).toEqual(['notificaciones'])
    expect(texto()).toContain('Mostrar avisos en la campana')
    await abrirArea('qbittorrent')
    expect(campo('Tag').value).toBe('Nuevo')
    expect(hasUnsavedChanges()).toBe(true)
  })

  it('un fallo al guardar enseña el error y deja los cambios pendientes', async () => {
    vi.mocked(updateSettings).mockRejectedValueOnce(new Error('boom'))
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(boton('Guardar'))
    expect(texto()).toContain('✗ boom')
    expect(hayCambios()).toBe(true)
  })
})

describe('Configuración: vista general, áreas y dirección', () => {
  const fila = (id: string) => document.querySelector<HTMLAnchorElement>(`a.aj-fila-area[href="/settings/${id}"]`)!
  const datos = (id: string) => document.getElementById(`aj-fila-${id}-datos`)?.textContent ?? ''
  const estado = (id: string) => document.getElementById(`aj-fila-${id}-estado`)
  const franja = () => document.querySelector<HTMLElement>('.aj-pendiente')

  it('la vista general enseña cada área con su estado y sus datos, y el nombre accesible de la fila es solo el área', async () => {
    await montar()
    expect(abierta()).toEqual([])
    expect([...document.querySelectorAll('.aj-resumen__titulo')].map(h => h.textContent))
      .toEqual(['Conexiones', 'Subida y biblioteca', 'Esta instalación', 'Mantenimiento'])
    // Conexiones holds four rows; image hosts sit beside video providers.
    const conexiones = document.querySelector('[aria-labelledby="aj-grupo-conexiones"]')!
    expect([...conexiones.querySelectorAll('.aj-fila-area__nombre')].map(n => n.textContent))
      .toEqual(['eMuwarez', 'Otros trackers', 'TMDb', 'qBittorrent'])
    const subida = document.querySelector('[aria-labelledby="aj-grupo-subida"]')!
    expect([...subida.querySelectorAll('.aj-fila-area__nombre')].map(n => n.textContent))
      .toEqual(['Subida', 'Proveedores de vídeo', 'Proveedores de imágenes', 'Biblioteca'])

    expect(estado('emuwarez')?.textContent).toBe('Configurada')
    expect(datos('emuwarez')).toContain('gabriel')
    expect(datos('emuwarez')).toContain('GRUPO, OTRO')
    expect(estado('otros-trackers')?.textContent).toBe('1 de 2 con clave')
    expect(datos('tmdb')).toContain('(ES)')
    expect(estado('qbittorrent')?.textContent).toBe('Configurado')
    expect(datos('qbittorrent')).toContain('http://qbit:8080')
    expect(estado('proveedores-imagenes')?.textContent).toBe('Falta una clave')
    expect(datos('biblioteca')).toContain('/data')
    expect(datos('biblioteca')).toContain('Deja fuera los grupos de otros trackers')
    expect(datos('backup')).toContain('Copias 1')

    const a = fila('emuwarez')
    expect(document.getElementById(a.getAttribute('aria-labelledby')!)?.textContent).toBe('eMuwarez')
    expect(a.getAttribute('aria-describedby')!.split(' ')).toEqual(['aj-fila-emuwarez-estado', 'aj-fila-emuwarez-datos'])
    // Everything is set: nothing blocks an upload, so there is no strip.
    expect(franja()).toBeNull()
  })

  it('la franja de lo que falta solo nombra lo que de verdad bloquea una subida: qBittorrent no', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null, image_hosts_enabled: [],
      uploadrr_allowed_roots: [], qbit_url: null, qbit_configured: false,
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, configured: false, masked: null })),
    }))
    await montar()
    expect(franja()?.querySelector('[role="status"]')?.textContent).toBe('Faltan 3 ajustes para poder subir.')
    expect([...franja()!.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])).toEqual([
      // Any tracker's key clears it, so the button doesn't ask for eMuwarez's in particular; its area is where it goes.
      ['API key de un tracker', '/settings/emuwarez'],
      ['Un proveedor de imágenes', '/settings/proveedores-imagenes'],
      ['Rutas permitidas', '/settings/biblioteca'],
    ])
    // Only the sentence is announced, not the buttons.
    expect(franja()!.getAttribute('role')).toBeNull()
    expect(estado('emuwarez')?.className).toContain('aj-estado--falta')
    // qBittorrent is optional (the backend skips it): a warning, never a missing piece.
    expect(estado('qbittorrent')?.textContent).toBe('Sin URL')
    expect(estado('qbittorrent')?.className).toContain('aj-estado--aviso')
    expect(datos('qbittorrent')).toBe('Sin él, nada de lo que subes se siembra.')
    // Its own header says the same, in the same amber, and why.
    const cabQbit = dentro('qbittorrent').querySelector('.aj-cab')!
    expect(cabQbit.querySelector('.aj-estado')?.textContent).toBe('Sin URL')
    expect(cabQbit.querySelector('.aj-estado')?.className).toContain('aj-estado--aviso')
    expect(cabQbit.querySelector('.aj-cab__desc')?.textContent).toContain('nada de lo que subes se siembra')

    await pulsar(franja()!.querySelector('a')!)
    expect(abierta()).toEqual(['emuwarez'])
  })

  it('without the eMuwarez key but with another tracker\'s, the strip does not ask for it: that upload goes ahead', async () => {
    // The backend asks each upload for its own tracker's key (upload_preflight.errores_de_claves): N.O.B.S has one.
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null,
    }))
    await montar()
    expect(franja()).toBeNull()
    // eMuwarez's own row still says its key is missing, in the same word as its area and the side list.
    expect(estado('emuwarez')?.textContent).toBe('Sin clave')
    expect(estado('emuwarez')?.className).toContain('aj-estado--falta')
    expect(dentro('emuwarez').querySelector('.aj-cab .aj-estado')?.textContent).toBe('Sin clave')
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/emuwarez"] .aj-lateral__marca')?.textContent).toBe('Sin clave')
  })

  it('qBittorrent with only qui\'s proxy counts as set up, as the backend counts it', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_url: '', qbit_qui_configured: true }))
    await montar()
    expect(estado('qbittorrent')?.textContent).toBe('Configurado')
    expect(datos('qbittorrent')).toContain('qui')
    expect(dentro('qbittorrent').querySelector('.aj-cab .aj-estado--ok')?.textContent).toBe('Configurado')
  })

  it('Diagnóstico y Backup enseñan un esqueleto mientras llega el estado, y un error en su fila si no llega', async () => {
    let responder!: (s: Awaited<ReturnType<typeof getMaintenanceStatus>>) => void
    vi.mocked(getMaintenanceStatus).mockReturnValueOnce(new Promise(r => { responder = r }))
    await montar()
    expect(document.querySelector('#aj-fila-diagnostico-datos .aj-esqueleto')).not.toBeNull()
    expect(document.querySelector('#aj-fila-backup-datos .aj-esqueleto')).not.toBeNull()
    await act(async () => {
      responder({
        ok: true, config_inventory: { config_dir: '/config', exists: true, files: [], total_size_bytes: 0 },
        database: { ok: true, db_path: '/config/app.db', size_bytes: 4096, page_count: 4, freelist_count: 0, fragmentation_pct: 0 },
        backups_count: 3, latest_backup: null,
      })
    })
    await esperar()
    expect(document.querySelector('.aj-esqueleto')).toBeNull()
    expect(datos('backup')).toContain('Copias 3')

    await act(async () => { raiz.unmount() })
    contenedor.remove()
    vi.mocked(getMaintenanceStatus).mockRejectedValueOnce(new Error('sin red'))
    await montar()
    expect(datos('diagnostico')).toBe('No se pudo leer el estado.')
    expect(datos('backup')).toBe('No se pudo leer el estado.')
  })

  it('una fila abre su área: cambia la dirección, enfoca el área y la lista lateral la marca', async () => {
    await montar()
    await pulsar(fila('tmdb'))
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(window.location.pathname).toBe('/settings/tmdb')
    expect(abierta()).toEqual(['tmdb'])
    expect(document.activeElement).toBe(document.querySelector('[data-area="tmdb"]'))
    const nav = document.querySelector('nav[aria-label="Áreas de Configuración"]')!
    expect([...nav.querySelectorAll('[aria-current="page"]')].map(a => a.textContent)).toEqual(['TMDb'])
    expect(document.querySelector('nav[aria-label="Estás en"] [aria-current="page"]')?.textContent).toBe('TMDb')
  })

  it('la lista lateral enseña un enlace por área, agrupados, y lo que le falta a cada una en palabras', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), tmdb_api_key_configured: false, qbit_url: null }))
    await montar(false, '/settings/emuwarez')
    const nav = document.querySelector('nav[aria-label="Áreas de Configuración"]')!
    expect([...nav.querySelectorAll('.aj-lateral__titulo')].map(p => p.textContent))
      .toEqual(['Conexiones', 'Subida y biblioteca', 'Esta instalación', 'Mantenimiento'])
    expect([...nav.querySelectorAll('.aj-lateral__nombre')].map(a => a.textContent)).toEqual([
      'eMuwarez', 'Otros trackers', 'TMDb', 'qBittorrent', 'Subida', 'Proveedores de vídeo', 'Proveedores de imágenes',
      'Biblioteca', 'Notificaciones', 'Interfaz', 'Cuenta', 'Widget para Homepage', 'Diagnóstico', 'Backup',
    ])
    const marca = (id: string) => nav.querySelector(`a[href="/settings/${id}"] .aj-lateral__marca`)?.textContent
    expect(marca('tmdb')).toBe('Sin clave')
    expect(marca('qbittorrent')).toBe('Sin URL')
    expect(marca('emuwarez')).toBeUndefined()
    // The narrow-screen picker says the same in its options.
    const opciones = [...document.querySelectorAll<HTMLOptionElement>('.aj-lateral__selector option')].map(o => o.textContent)
    expect(opciones).toContain('TMDb (Sin clave)')
    expect(document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!.value).toBe('emuwarez')
  })

  it('el selector de áreas del móvil abre el área elegida y «Vista general» vuelve', async () => {
    await montar(false, '/settings/emuwarez')
    const selector = document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!
    await escribir(selector, 'backup')
    expect(abierta()).toEqual(['backup'])
    expect(window.location.pathname).toBe('/settings/backup')
    await escribir(selector, '')
    expect(abierta()).toEqual([])
    expect(window.location.pathname).toBe('/settings')
  })

  it('un área con cambios lo dice en la vista general y en la lista lateral', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    expect(document.getElementById('aj-fila-qbittorrent-cambios')?.textContent).toBe('Sin guardar')
    expect(fila('qbittorrent').getAttribute('aria-describedby')).toContain('aj-fila-qbittorrent-cambios')
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/qbittorrent"] .aj-lateral__cambio')).not.toBeNull()
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/tmdb"] .aj-lateral__cambio')).toBeNull()
  })

  it('la dirección abre su área, y Atrás o «Vista general» vuelven a la vista general', async () => {
    await montar(false, '/settings/qbittorrent')
    expect(abierta()).toEqual(['qbittorrent'])
    await pulsar(document.querySelector('nav[aria-label="Estás en"] a')!)
    expect(abierta()).toEqual([])
    expect(window.location.pathname).toBe('/settings')
    await abrirArea('widget')
    // Back (or the main menu's «Configuración», which sets /settings the same way: utils/inicioDeSeccion)
    await act(async () => {
      window.history.replaceState({}, '', '/settings')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(abierta()).toEqual([])
  })

  it('an unknown area in the address opens the overview', async () => {
    await montar(false, '/settings/no-existe')
    expect(abierta()).toEqual([])
    expect(document.querySelector<HTMLElement>('.aj-resumen')!.hidden).toBe(false)
  })

  it('una sección pedida desde otra pantalla (el asistente) se abre en Configuración con el foco', async () => {
    Element.prototype.scrollIntoView = vi.fn()
    sessionStorage.setItem('emuwarez_ajustes_seccion', 'qbittorrent')
    await montar()
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(document.activeElement).toBe(document.querySelector('[data-seccion="qbittorrent"]'))
    expect(sessionStorage.getItem('emuwarez_ajustes_seccion')).toBeNull()
  })

  it.each([['otros', 'subida'], ['avanzado', 'biblioteca'], ['sesiones', 'cuenta'], ['proveedores-imagenes', 'proveedores-imagenes']])(
    'la sección antigua «%s» abre el área «%s»', async (pedida, area) => {
      sessionStorage.setItem('emuwarez_ajustes_seccion', pedida)
      await montar()
      expect(abierta()).toEqual([area])
      expect(window.location.pathname).toBe(`/settings/${area}`)
    })
})

describe('Configuración: buscador y barra de guardado', () => {
  const buscar = (q: string) => escribir(document.querySelector<HTMLInputElement>('.aj-resumen input[aria-label="Buscar en Configuración"]')!, q)
  const resultados = () => document.querySelector<HTMLElement>('.aj-resultados')
  const areasHalladas = () => [...(resultados()?.querySelectorAll(':scope > ul > li > a.aj-fila-area .aj-fila-area__nombre') ?? [])].map(n => n.textContent)
  const camposHallados = (area: string) => [...(resultados()?.querySelectorAll(`ul[aria-label="En ${area}"] .aj-resultado__texto`) ?? [])].map(n => n.textContent)
  const intro = () => act(async () => {
    document.querySelector<HTMLInputElement>('input[aria-label="Buscar en Configuración"]:not([hidden] *)')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  })
  const frames = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
  const cambios = () => document.querySelector('[role="status"].aj-guardado__cuenta')?.textContent

  it('el buscador encuentra áreas por su nombre y campos por su etiqueta, bajo su área, y avisa si no hay nada', async () => {
    await montar()
    await buscar('qbit')
    expect(areasHalladas()).toContain('qBittorrent')
    // a field label, without accents or capitals
    await buscar('REGION')
    expect(areasHalladas()).toEqual(['TMDb'])
    expect(camposHallados('TMDb')).toEqual(['Región'])
    // a tracker by its name alone, not glued to its state
    await buscar('milnueve')
    expect(camposHallados('Otros trackers')).toContain('Milnueve')
    await buscar('zzz')
    expect(texto()).toContain('Ningún ajuste coincide con «zzz».')
    await buscar('')
    expect(resultados()).toBeNull()
    expect(document.querySelector('.aj-resumen__grupos')).not.toBeNull()
  })

  it('el buscador también lee ayudas, botones y sinónimos: «clave», «token» e «imgbox» encuentran sus áreas', async () => {
    await montar()
    await buscar('clave')
    expect(areasHalladas()).toEqual(expect.arrayContaining(['eMuwarez', 'TMDb', 'Proveedores de imágenes', 'Widget para Homepage']))
    await buscar('token')
    expect(areasHalladas()).toEqual(expect.arrayContaining(['eMuwarez', 'TMDb', 'Widget para Homepage']))
    await buscar('imgbox')
    expect(areasHalladas()).toEqual(['Proveedores de imágenes'])
    // una ayuda de campo: «Usada para leer el catálogo y las peticiones de eMuwarez»
    await buscar('catalogo')
    expect(areasHalladas()).toContain('eMuwarez')
  })

  it('Diagnóstico y Backup se encuentran por sus apartados aunque no estén montados', async () => {
    await montar()
    await buscar('vacuum')
    expect(areasHalladas()).toEqual(['Diagnóstico'])
    expect(camposHallados('Diagnóstico')).toEqual(['Base de datos'])
    await buscar('restaurar')
    expect(camposHallados('Backup')).toContain('Restaurar backup')
    await intro()
    expect(abierta()).toEqual(['backup'])
  })

  it('Intro abre el resultado más concreto: el campo, con el foco en su control y marcado', async () => {
    await montar()
    await buscar('region')
    await intro()
    await frames()
    expect(abierta()).toEqual(['tmdb'])
    // Región is a select: the focus lands on it, not on the area's first field
    const region = [...document.querySelectorAll('[data-area="tmdb"] label')].find(l => l.textContent?.trim().startsWith('Región'))!
      .closest('.form-group')!.querySelector('select')
    expect(region).not.toBeNull()
    expect(document.activeElement).toBe(region)
  })

  it('Intro sobre un campo lo enfoca y lo marca', async () => {
    await montar()
    await buscar('Tag')
    expect(resultados()?.querySelector('.aj-resultado--principal')?.textContent).toContain('Tag')
    await intro()
    await frames()
    expect(abierta()).toEqual(['qbittorrent'])
    expect(document.activeElement).toBe(campo('Tag'))
    expect(campo('Tag').closest('.form-group')!.classList.contains('aj-coincide')).toBe(true)
    // the search is cleared once it has taken you there
    expect(resultados()).toBeNull()
  })

  it('a search for a field inside a collapsed tracker row opens that row and focuses its key', async () => {
    await montar()
    const cabecera = () => document.querySelector<HTMLButtonElement>('[aria-controls="aj-tracker-mnv"]')!
    const cuerpo = () => cabecera().closest('.aj-tracker')!.querySelector('.aj-tracker__cuerpo')!
    expect(cuerpo().hasAttribute('hidden')).toBe(true)
    await buscar('API key de Milnueve')
    await intro()
    await frames()
    expect(abierta()).toEqual(['otros-trackers'])
    expect(cuerpo().hasAttribute('hidden')).toBe(false)
    expect(cabecera().getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).toBe(porPlaceholder('API key de Milnueve'))
  })

  it('el filtrado no desmonta las áreas: lo escrito en una oculta se conserva', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await buscar('tmdb')
    await buscar('')
    expect(campo('Tag').value).toBe('Nuevo')
  })

  it('la barra de guardado cuenta los campos que han cambiado de verdad', async () => {
    await montar()
    expect(cambios()).toBeUndefined()
    await escribir(campo('Tag'), 'Nuevo')
    expect(cambios()).toBe('1 campo ha cambiado')
    await escribir(porPlaceholder('API key de TMDb'), 'k')
    await escribir(campo('URL del WebUI'), 'http://otro')
    expect(cambios()).toBe('3 campos han cambiado')
    // volver al valor cargado no cuenta
    await escribir(campo('Tag'), 'Subidas')
    expect(cambios()).toBe('2 campos han cambiado')
    await escribir(porPlaceholder('API key de TMDb'), '')
    await escribir(campo('URL del WebUI'), 'http://qbit:8080')
    expect(cambios()).toBeUndefined()
    expect(() => boton('Guardar')).toThrow()
  })

  it('each tracker key counts as its own change', async () => {
    await montar()
    await escribir(porPlaceholder('API key de N.O.B.S'), 'a')
    await escribir(porPlaceholder('API key de Milnueve'), 'b')
    expect(cambios()).toBe('2 campos han cambiado')
    await escribir(porPlaceholder('API key de Milnueve'), '')
    expect(cambios()).toBe('1 campo ha cambiado')
  })

  it('guardar desde la barra envía el formulario y la barra desaparece; no hay un segundo botón en la cabecera', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    expect([...document.querySelectorAll('button')].filter(b => b.textContent === 'Guardar')).toHaveLength(1)
    expect(() => boton('Guardar configuración')).toThrow()
    await pulsar(boton('Guardar'))
    expect(updateSettings).toHaveBeenCalledTimes(1)
    expect(cambios()).toBeUndefined()
  })

  it('una sola barra guarda a la vez los cambios de la configuración y los de las notificaciones', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(document.querySelector('input[aria-label="Subida terminada en Discord"]')!)
    expect(document.querySelectorAll('.aj-guardado')).toHaveLength(1)
    expect(cambios()).toBe('1 campo y las notificaciones han cambiado')
    expect(document.getElementById('aj-fila-notificaciones-cambios')).not.toBeNull()
    await pulsar(boton('Guardar'))
    const enviados = vi.mocked(updateSettings).mock.calls.map(c => c[0])
    expect(enviados).toHaveLength(2)
    expect(enviados.find(p => 'notify_discord_events' in p)?.notify_discord_events).toEqual(['upload_done'])
    expect(enviados.find(p => 'qbit_tag' in p)?.qbit_tag).toBe('Nuevo')
    expect(cambios()).toBeUndefined()
  })

  it('Rutas permitidas (lo que era Avanzado) vive en Biblioteca y se guarda con el resto', async () => {
    await montar()
    expect(campo('Rutas permitidas').closest('[data-area]')?.getAttribute('data-area')).toBe('biblioteca')
    await escribir(campo('Rutas permitidas'), '/data, /media')
    expect(cambios()).toBe('1 campo ha cambiado')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].uploadrr_allowed_roots).toBe('/data, /media')
  })

  it('«Descartar» vuelve a lo guardado: el campo recupera su valor y la barra desaparece', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await escribir(porPlaceholder('API key de TMDb'), 'k')
    expect(cambios()).toBe('2 campos han cambiado')
    await pulsar(boton('Descartar'))
    expect(campo('Tag').value).toBe('Subidas')
    expect(porPlaceholder('API key de TMDb').value).toBe('')
    expect(cambios()).toBeUndefined()
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('«Descartar» también deshace los cambios de las notificaciones, solos o junto a los demás', async () => {
    await montar()
    const discord = () => document.querySelector<HTMLInputElement>('input[aria-label="Subida terminada en Discord"]')!
    await pulsar(discord())
    expect(cambios()).toBe('Las notificaciones han cambiado')
    await pulsar(boton('Descartar'))
    expect(discord().checked).toBe(false)
    expect(cambios()).toBeUndefined()

    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(discord())
    await pulsar(boton('Descartar'))
    expect(campo('Tag').value).toBe('Subidas')
    expect(discord().checked).toBe(false)
    expect(cambios()).toBeUndefined()
    expect(hasUnsavedChanges()).toBe(false)
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('una URL mala se marca en su campo al salir de él, y se limpia al corregirla', async () => {
    await montar()
    const url = campo('URL del WebUI')
    expect(url.getAttribute('aria-invalid')).toBeNull()
    await escribir(url, 'qbit.local')
    expect(url.getAttribute('aria-invalid')).toBeNull()
    await act(async () => { url.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    expect(url.getAttribute('aria-invalid')).toBe('true')
    const error = document.getElementById(url.getAttribute('aria-describedby')!.split(' ')[0])!
    expect(error.getAttribute('role')).toBe('alert')
    expect(error.textContent).toContain('debe empezar por http://')
    await escribir(url, 'http://qbit:8080')
    expect(url.getAttribute('aria-invalid')).toBeNull()
  })

  it('las etiquetas de los campos están ligadas a su control, y el «?» va pegado a la última palabra', async () => {
    await montar()
    for (const texto of ['URL del WebUI', 'URL pública del WebUI', 'Tag', 'Rutas permitidas']) {
      const etiqueta = [...document.querySelectorAll('label')].find(l => l.textContent?.trim().startsWith(texto))!
      expect(document.getElementById(etiqueta.htmlFor)).toBe(campo(texto))
    }
    const usuario = [...document.querySelectorAll('label')].find(l => l.textContent?.startsWith('Mi usuario de eMuwarez'))!
    expect(usuario.querySelector('.aj-pegado')?.textContent).toBe('eMuwarez?')
  })

  it('every row of a config area has its one-line description', async () => {
    await montar()
    const sinDescripcion = [...document.querySelectorAll<HTMLElement>('[data-area] .aj-campo--fila')]
      .filter(f => !f.querySelector('.aj-campo__texto .form-hint'))
      .map(f => `${f.closest('[data-area]')?.getAttribute('data-area')}: ${f.querySelector('.aj-campo__etiqueta')?.textContent}`)
    expect(sinDescripcion).toEqual([])
  })
})

describe('Configuración: cuenta y sesiones', () => {
  it('cambiar el usuario pide la contraseña actual', async () => {
    vi.mocked(changeCredentials).mockResolvedValue({ username: 'nuevo', message: 'ok' })
    await montar()
    expect(boton('Guardar cambios', 'cuenta').disabled).toBe(true)
    await escribir(campo('Nuevo usuario'), 'nuevo')
    expect(hasUnsavedChanges()).toBe(true)
    await pulsar(boton('Guardar cambios', 'cuenta'))
    expect(changeCredentials).not.toHaveBeenCalled()
    expect(texto()).toContain('Introduce tu contraseña actual para confirmar el cambio.')
    await escribir(campo('Contraseña actual'), 'actual')
    await pulsar(boton('Guardar cambios', 'cuenta'))
    expect(changeCredentials).toHaveBeenCalledWith({ current_password: 'actual', new_username: 'nuevo', new_password: undefined })
    expect(texto()).toContain('✓ Credenciales actualizadas correctamente.')
    expect(campo('Nuevo usuario').value).toBe('')
  })

  it('«Cerrar las demás» cierra las otras sesiones y recarga la lista', async () => {
    vi.mocked(closeOtherSessions).mockResolvedValue({ closed: 1 })
    await montar()
    expect(texto()).toContain('Esta sesión')
    await pulsar(boton('Cerrar las demás'))
    expect(closeOtherSessions).toHaveBeenCalledTimes(1)
    expect(getSessions).toHaveBeenCalledTimes(2)
    expect(texto()).toContain('✓ Se ha cerrado 1 sesión.')
  })

  it('si no se pueden leer las sesiones ni el usuario, lo dice y deja reintentar en vez de quedarse cargando', async () => {
    vi.mocked(getSessions).mockRejectedValueOnce(new Error('sin red'))
    vi.mocked(getMe).mockRejectedValueOnce(new Error('sin red'))
    await montar()
    expect(texto()).toContain('No se pudo cargar la lista de sesiones.')
    expect(texto()).toContain('No se pudo leer el usuario actual.')
    const reintentar = [...document.body.querySelectorAll('button')].filter(b => b.textContent === 'Reintentar')
    expect(reintentar).toHaveLength(2)
    for (const b of reintentar) await pulsar(b)
    expect(texto()).toContain('Esta sesión')
    expect(campo('Usuario actual').value).toBe('admin')
    expect(texto()).not.toContain('No se pudo')
  })

  it('«Nuevo usuario» no lleva el usuario actual de placeholder: parecía ya relleno', async () => {
    await montar()
    expect(campo('Nuevo usuario').placeholder).toBe('')
  })

  it('sin clave guardada, el campo se llama «API key» sin la nota de mantener la actual', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null }))
    await montar()
    const emu = porPlaceholder('API key de eMuwarez')
    expect(emu.labels?.[0]?.textContent).toBe('API key')
    expect(emu.getAttribute('aria-describedby') ?? '').not.toContain('-nota')
    const tmdb = porPlaceholder('API key de TMDb')
    expect(tmdb.labels?.[0]?.textContent).toContain('Nueva API key')
    const nota = document.getElementById(tmdb.getAttribute('aria-describedby')!.split(' ').find(id => id.endsWith('-nota'))!)
    expect(nota?.textContent).toBe('dejar vacío para mantener la actual')
  })
})


describe('Configuración: widget para Homepage', () => {
  // Optional (no upload needs it): neutral, never red.
  const marca = () => document.querySelector('[data-seccion="widget"] .aj-cab .aj-estado--neutro')?.textContent

  it('genera la clave, la enseña entera y no la vuelve a mostrar al recargar', async () => {
    vi.mocked(generateWidgetKey).mockResolvedValue({ clave: 'emuw_clave-de-prueba' })
    await montar()
    expect(marca()).toBe('Sin clave')
    await pulsar(boton('Generar clave'))
    expect(generateWidgetKey).toHaveBeenCalledTimes(1)
    expect((document.querySelector('input[aria-label="Clave del widget"]') as HTMLInputElement).value).toBe('emuw_clave-de-prueba')
    expect(texto()).toContain('no se vuelve a mostrar')
    expect(boton('Regenerar clave')).toBeTruthy()

    // Otra visita a Configuración: solo se sabe que hay clave.
    await act(async () => { raiz.unmount() })
    contenedor.remove()
    vi.mocked(getWidgetKeyStatus).mockResolvedValue({ configurada: true })
    await montar()
    expect(document.querySelector('input[aria-label="Clave del widget"]')).toBeNull()
    expect(document.querySelector('[data-area="widget"] .aj-cab .aj-estado')?.textContent).toBe('Configurada')
    expect(texto()).not.toContain('emuw_clave-de-prueba')
  })

  it('si no se puede leer el estado de la clave, lo dice y deja reintentar', async () => {
    vi.mocked(getWidgetKeyStatus).mockRejectedValueOnce(new Error('sin red')).mockResolvedValue({ configurada: true })
    await montar()
    expect(texto()).toContain('No se pudo cargar el estado de la clave.')
    expect(texto()).not.toContain('Cargando…')
    await pulsar(boton('Reintentar'))
    expect(document.querySelector('[data-area="widget"] .aj-cab .aj-estado')?.textContent).toBe('Configurada')
  })

  it('regenerar y quitar piden confirmación en un diálogo de la app, no con window.confirm', async () => {
    vi.mocked(getWidgetKeyStatus).mockResolvedValue({ configurada: true })
    vi.mocked(generateWidgetKey).mockResolvedValue({ clave: 'emuw_otra' })
    vi.mocked(removeWidgetKey).mockResolvedValue({ configurada: false })
    const confirmarNativo = vi.spyOn(window, 'confirm')
    await montar()
    await abrirArea('widget')
    const dialogo = () => document.body.querySelector<HTMLElement>('[role="dialog"]')
    const enDialogo = (t: string) => [...dialogo()!.querySelectorAll('button')].find(x => x.textContent?.trim() === t)!

    // Cancelar no toca la clave; el foco empieza en Cancelar.
    await pulsar(boton('Regenerar clave'))
    expect(dialogo()?.textContent).toContain('Homepage dejará de ver el widget')
    expect(document.activeElement?.textContent).toBe('Cancelar')
    await pulsar(enDialogo('Cancelar'))
    expect(dialogo()).toBeNull()
    await pulsar(boton('Quitar clave'))
    await pulsar(enDialogo('Cancelar'))
    expect(generateWidgetKey).not.toHaveBeenCalled()
    expect(removeWidgetKey).not.toHaveBeenCalled()

    await pulsar(boton('Regenerar clave'))
    await pulsar(enDialogo('Regenerar clave'))
    expect(generateWidgetKey).toHaveBeenCalledTimes(1)
    expect(dialogo()).toBeNull()
    await pulsar(boton('Quitar clave'))
    expect(dialogo()?.textContent).toContain('El widget dejará de responder')
    await pulsar(enDialogo('Quitar clave'))
    expect(removeWidgetKey).toHaveBeenCalledTimes(1)
    expect(marca()).toBe('Sin clave')
    expect(document.querySelector('input[aria-label="Clave del widget"]')).toBeNull()
    expect(confirmarNativo).not.toHaveBeenCalled()
    confirmarNativo.mockRestore()
  })

  it('generar la primera clave no pregunta, y un fallo sale en la propia tarjeta', async () => {
    vi.mocked(generateWidgetKey).mockRejectedValue(new Error('sin red'))
    await montar()
    await pulsar(boton('Generar clave'))
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    expect(generateWidgetKey).toHaveBeenCalledTimes(1)
    expect(document.body.querySelector('.widget-aviso')?.textContent).toBe('sin red')
  })
})

describe('Configuración: notificaciones', () => {
  const cambios = () => document.querySelector('[role="status"].aj-guardado__cuenta')?.textContent
  async function notificaciones(estricto = false) {
    await montar(estricto)
    await abrirArea('notificaciones')
    expect(abierta()).toEqual(['notificaciones'])
  }

  it('enseña el webhook enmascarado y guardar no lo envía si no se toca', async () => {
    await notificaciones()
    expect(texto()).toContain('https://discord****abcd')
    expect(porPlaceholder('https://discord.com/api/webhooks/').value).toBe('')
    expect(cambios()).toBeUndefined()

    await pulsar(boton('Quitar el webhook'))
    expect(cambios()).toBe('Las notificaciones han cambiado')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.clear).toEqual(['notify_discord_webhook_url'])
    expect(payload).not.toHaveProperty('notify_discord_webhook_url')
    expect(payload).toMatchObject({ notify_ui_enabled: true, notify_ui_events: ['upload_done'], notify_discord_enabled: true })
    expect(texto()).toContain('✓ Notificaciones guardadas')
    expect(cambios()).toBeUndefined()
  })

  it('reads the settings the page already loaded instead of asking for them again', async () => {
    await notificaciones()
    expect(fetchSettings).toHaveBeenCalledTimes(1)
  })

  it('un webhook nuevo viaja recortado y la prueba usa lo escrito', async () => {
    vi.mocked(testDiscordNotification).mockResolvedValue({ ok: true, service: 'discord', status: 'ok', message: 'ok' })
    await notificaciones()
    await escribir(porPlaceholder('https://discord.com/api/webhooks/'), ' https://hook ')
    await pulsar(boton('Probar notificación'))
    expect(testDiscordNotification).toHaveBeenCalledWith({ webhook_url: 'https://hook' })
    expect(texto()).toContain('Discord: Notificación de prueba enviada')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].notify_discord_webhook_url).toBe('https://hook')
  })

  it('elegir «Una por lote» se guarda y marca el aviso del lote donde se avisaba de las subidas', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES),
      notify_event_types: [
        { code: 'upload_completed', label: 'Subida completada' },
        { code: 'upload_failed', label: 'Subida fallida' },
        { code: 'upload_batch_done', label: 'Lote de subidas terminado' },
      ],
      notify_ui_events: ['upload_completed', 'upload_failed', 'upload_batch_done'],
      notify_discord_events: ['upload_failed'],
      notify_telegram_events: [],
    }))
    await notificaciones()
    const selector = document.getElementById('aviso-lote') as HTMLSelectElement
    expect(selector.value).toBe('por_subida')
    expect([...selector.options].map(o => o.textContent)).toEqual(['Una por subida', 'Una por lote'])
    expect(cambios()).toBeUndefined()

    await escribir(selector, 'por_lote')
    expect(cambios()).toBe('Las notificaciones han cambiado')
    expect(texto()).toContain('El aviso del lote sale por los canales que tengan marcado «Lote de subidas terminado».')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.notify_lote_modo).toBe('por_lote')
    // Discord avisaba de las fallidas: ahora también del lote. Telegram no avisaba de ninguna subida: sigue igual.
    expect(payload.notify_discord_events).toEqual(['upload_failed', 'upload_batch_done'])
    expect(payload.notify_telegram_events).toEqual([])
    expect(payload.notify_ui_events).toEqual(['upload_completed', 'upload_failed', 'upload_batch_done'])
    expect(texto()).toContain('✓ Notificaciones guardadas')
    expect(cambios()).toBeUndefined()
  })

  it('volver a «Una por subida» no toca los eventos', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), notify_lote_modo: 'por_lote' }))
    await notificaciones()
    const selector = document.getElementById('aviso-lote') as HTMLSelectElement
    expect(selector.value).toBe('por_lote')
    await escribir(selector, 'por_subida')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.notify_lote_modo).toBe('por_subida')
    expect(payload.notify_ui_events).toEqual(['upload_done'])
    expect(payload.notify_discord_events).toEqual([])
  })

  it('marcar un evento cambia lo que se envía', async () => {
    await notificaciones()
    await pulsar(document.querySelector('input[aria-label="Subida terminada en Discord"]')!)
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].notify_discord_events).toEqual(['upload_done'])
  })

  it('the matrix: each checkbox fills a labelled cell, channel logos are hidden from screen readers', async () => {
    await notificaciones()
    const matriz = document.querySelector<HTMLElement>('[data-area="notificaciones"] table')!
    expect(matriz).not.toBeNull()
    const casillas = [...matriz.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
    expect(casillas.map(c => c.getAttribute('aria-label'))).toEqual([
      'Subida terminada en Campana', 'Subida terminada en Discord', 'Subida terminada en Telegram',
    ])
    for (const c of casillas) expect(c.closest('label.aj-matriz__celda')).not.toBeNull()
    const cabeceras = [...matriz.querySelectorAll('thead th .aj-matriz__canal')]
    expect(cabeceras.length).toBe(3)
    for (const th of cabeceras) {
      const icono = th.querySelector('svg, img')
      expect(icono?.closest('[aria-hidden]') ?? (icono?.getAttribute('aria-hidden') ? icono : null)).not.toBeNull()
    }
  })

  it('one line over the matrix names the channels that are off (the narrowest phones show it instead of each column\'s note)', async () => {
    await notificaciones()
    const area = dentro('notificaciones')
    const linea = () => area.querySelector('.aj-matriz__apagados')?.textContent
    // Telegram is off in the fixture.
    expect(linea()).toBe('Telegram: desactivado')
    expect([...area.querySelectorAll('.aj-matriz__nota')].length).toBe(1)
    await pulsar(area.querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    expect(linea()).toBe('Discord y Telegram: desactivados')
    await pulsar(area.querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    await pulsar(area.querySelector('#aj-notif-telegram')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    // Every channel on: no line.
    expect(area.querySelector('.aj-matriz__apagados')).toBeNull()
  })

  it('«Qué avisa cada canal» comes before the Discord and Telegram set-up', async () => {
    await notificaciones()
    const titulos = [...document.querySelectorAll('[data-area="notificaciones"] .aj-grupo__titulo, [data-area="notificaciones"] h3, [data-area="notificaciones"] h4')]
      .map(h => h.textContent?.trim() ?? '')
    const matriz = titulos.findIndex(x => x.startsWith('Qué avisa cada canal'))
    const discord = titulos.findIndex(x => x.startsWith('Discord'))
    const telegram = titulos.findIndex(x => x.startsWith('Telegram'))
    expect(matriz).toBeGreaterThanOrEqual(0)
    expect(discord).toBeGreaterThan(matriz)
    expect(telegram).toBeGreaterThan(matriz)
  })
})

describe('Configuración: diagnóstico', () => {
  async function diagnostico() {
    await montar()
    await abrirArea('diagnostico')
    expect(abierta()).toEqual(['diagnostico'])
  }

  it('enseña su título, su descripción, la versión y los datos de la base de datos', async () => {
    await diagnostico()
    const area = dentro('diagnostico') as HTMLElement
    expect(area.querySelector('h2')?.textContent).toBe('Diagnóstico')
    expect(texto()).toContain('0.14.0')
    expect(texto()).toContain('/config/app.db')
    expect(texto()).toContain('Estás en la última versión publicada')
  })

  it('el aviso permanente de versión se queda en Diagnóstico: no sigue en Backup y vuelve al regresar', async () => {
    vi.mocked(getVersionInfo).mockResolvedValue({ version: '0.14.0', estado: 'hay_novedad', ultima: { version: '0.15.0' } } as Awaited<ReturnType<typeof getVersionInfo>>)
    await diagnostico()
    const aviso = () => document.querySelector('.aj-mensaje')?.textContent ?? ''
    expect(aviso()).toContain('Hay una versión más nueva: v0.15.0')
    await abrirArea('backup')
    expect(aviso()).not.toContain('Hay una versión más nueva')
    await abrirArea('diagnostico')
    expect(aviso()).toContain('Hay una versión más nueva')
  })

  it('VACUUM real exige escribir MANTENIMIENTO_DB; la previsualización no', async () => {
    vi.mocked(runVacuum).mockResolvedValue({ ok: true, message: 'Hecho' })
    await diagnostico()
    const antes = vi.mocked(getMaintenanceStatus).mock.calls.length
    await pulsar(boton('Ejecutar VACUUM'))
    expect(runVacuum).not.toHaveBeenCalled()
    expect(texto()).toContain('Escribe MANTENIMIENTO_DB para confirmar')

    await pulsar(boton('Previsualizar VACUUM'))
    expect(runVacuum).toHaveBeenLastCalledWith({ dry_run: true, apply: false, confirmation: undefined })

    const confirmacion = document.body.querySelector<HTMLInputElement>('input[aria-label="Confirmación de VACUUM"]')!
    await escribir(confirmacion, 'MANTENIMIENTO_DB')
    await pulsar(boton('Ejecutar VACUUM'))
    expect(runVacuum).toHaveBeenLastCalledWith({ dry_run: false, apply: true, confirmation: 'MANTENIMIENTO_DB' })
    expect(texto()).toContain('✓ Hecho')
    // al terminar recarga el estado de mantenimiento
    expect(vi.mocked(getMaintenanceStatus).mock.calls.length).toBeGreaterThan(antes)
  })

  it('el mapeo de rutas se guarda por su cuenta, sin el botón global', async () => {
    await diagnostico()
    expect(boton('Guardar cambios', 'diagnostico').disabled).toBe(true)
    await pulsar(boton('+ Añadir regla'))
    expect(hasUnsavedChanges()).toBe(true)
    await escribir(porPlaceholder('Ruta de Radarr/Sonarr'), ' /data/media ')
    await escribir(porPlaceholder('Ruta local'), '/mnt/media')
    await pulsar(boton('Guardar cambios', 'diagnostico'))
    expect(updateSettings).toHaveBeenCalledWith({ path_mappings: [{ from: '/data/media', to: '/mnt/media' }] })
    expect(texto()).toContain('✓ Mapeo de rutas guardado')
    expect(hasUnsavedChanges()).toBe(false)
  })
})

describe('Configuración: backup', () => {
  async function backup() {
    await montar()
    await abrirArea('backup')
    expect(abierta()).toEqual(['backup'])
  }

  it('lista los backups existentes', async () => {
    await backup()
    expect((dentro('backup') as HTMLElement).querySelector('h2')?.textContent).toBe('Backup')
    expect(texto()).toContain('Backups existentes (1)')
    expect(texto()).toContain('copia-1.tar.gz')
    // Tamaño y fecha con los formatos de toda la app; la tabla va en una caja que se desplaza en el móvil.
    expect(texto()).toContain('2,0 KB')
    expect(texto()).toContain(formatDate(COPIA.created_at))
    expect(document.querySelector('.aj-desborde-x > table')).not.toBeNull()
  })

  it('restaurar exige elegir backup y escribir RESTAURAR_CONFIG; previsualizar solo lo primero', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, message: 'Restaurado' })
    await backup()
    await pulsar(boton('Restaurar', 'backup'))
    expect(restoreBackup).not.toHaveBeenCalled()
    expect(texto()).toContain('Elige un backup')

    const selector = document.body.querySelector<HTMLSelectElement>('[data-area="backup"] select')!
    await escribir(selector, 'copia-1.tar.gz')
    await pulsar(boton('Restaurar', 'backup'))
    expect(restoreBackup).not.toHaveBeenCalled()
    expect(texto()).toContain('Escribe RESTAURAR_CONFIG para confirmar')

    await pulsar(boton('Previsualizar', 'backup'))
    expect(restoreBackup).toHaveBeenLastCalledWith('copia-1.tar.gz', { dry_run: true, apply: false, confirmation: undefined })

    await escribir(porPlaceholder('Confirmación: RESTAURAR_CONFIG'), 'RESTAURAR_CONFIG')
    await pulsar(boton('Restaurar', 'backup'))
    expect(restoreBackup).toHaveBeenLastCalledWith('copia-1.tar.gz', { dry_run: false, apply: true, confirmation: 'RESTAURAR_CONFIG' })
    expect(texto()).toContain('✓ Restaurado')
  })
})

describe('Configuración: no guardar sin haber cargado ni pisar lo editado durante el guardado', () => {
  it('si falla la carga no se puede guardar los valores por defecto encima de los ajustes reales', async () => {
    vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
    await montar()
    expect(texto()).toContain('sin conexión')
    expect(() => boton('Guardar')).toThrow()
    expect(updateSettings).not.toHaveBeenCalled()

    // «Reintentar» vuelve a cargar y, ya con los ajustes reales, se puede guardar
    await pulsar(boton('Reintentar'))
    expect(fetchSettings).toHaveBeenCalledTimes(2)
    expect(campo('Tag').value).toBe('Subidas')
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toMatchObject({ upload_tags: ['GRUPO', 'OTRO'], qbit_tag: 'Nuevo' })
  })

  it('si una carga buena va seguida de una que falla, tampoco se puede guardar lo de la primera', async () => {
    // StrictMode ejecuta la carga dos veces: la primera sale bien y la segunda falla.
    vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
    vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
    await montar(true)
    expect(texto()).toContain('sin conexión')
    expect(() => boton('Guardar')).toThrow()
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('un error sin mensaje cuenta igual como fallo de carga', async () => {
    vi.mocked(fetchSettings).mockRejectedValueOnce(new Error(''))
    await montar()
    expect(texto()).toContain('No se pudo cargar la configuración')
    expect(() => boton('Guardar')).toThrow()
  })

  describe('mapeo de rutas', () => {
    const REGLA = { from: '/data/media', to: '/mnt/media' }

    async function diagnostico() {
      // La configuración carga bien; la tarjeta de rutas, la segunda lectura, falla.
      vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
      vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
      await montar()
      await abrirArea('diagnostico')
    }

    it('si falla la carga no enseña «No hay reglas», bloquea el editor y reintenta', async () => {
      await diagnostico()
      expect(texto()).toContain('sin conexión')
      expect(texto()).not.toContain('No hay reglas')
      expect(() => boton('+ Añadir regla')).toThrow()
      expect(() => boton('Guardar cambios', 'diagnostico')).toThrow()

      vi.mocked(fetchSettings).mockResolvedValueOnce({ ...structuredClone(AJUSTES), path_mappings: [REGLA] })
      await pulsar(boton('Reintentar', 'diagnostico'))
      expect(porPlaceholder('Ruta de Radarr/Sonarr').value).toBe('/data/media')
      await pulsar(boton('+ Añadir regla'))
      const [, desde] = document.body.querySelectorAll<HTMLInputElement>('input[placeholder^="Ruta de Radarr/Sonarr"]')
      const [, hasta] = document.body.querySelectorAll<HTMLInputElement>('input[placeholder^="Ruta local"]')
      await escribir(desde, '/data/series')
      await escribir(hasta, '/mnt/series')
      await pulsar(boton('Guardar cambios', 'diagnostico'))
      // la regla que ya existía viaja con la nueva: no se sustituye por una lista incompleta
      expect(updateSettings).toHaveBeenCalledWith({ path_mappings: [REGLA, { from: '/data/series', to: '/mnt/series' }] })
    })

    it('un error sin mensaje tampoco deja el editor vacío', async () => {
      vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
      vi.mocked(fetchSettings).mockRejectedValueOnce(new Error(''))
      await montar()
      await abrirArea('diagnostico')
      expect(texto()).toContain('No se pudieron cargar las reglas')
      expect(() => boton('+ Añadir regla')).toThrow()
    })

    it('mientras se guarda no se puede editar, así la respuesta no borra lo escrito entretanto', async () => {
      vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
      vi.mocked(fetchSettings).mockResolvedValueOnce({ ...structuredClone(AJUSTES), path_mappings: [REGLA] })
      let terminar!: (s: SettingsData) => void
      vi.mocked(updateSettings).mockReturnValueOnce(new Promise<SettingsData>(r => { terminar = r }))
      await montar()
      await abrirArea('diagnostico')
      await escribir(porPlaceholder('Ruta de Radarr/Sonarr'), '/data/otra')
      await pulsar(boton('Guardar cambios', 'diagnostico'))
      expect(boton('Guardando…', 'diagnostico').disabled).toBe(true)
      expect(porPlaceholder('Ruta de Radarr/Sonarr').disabled).toBe(true)
      expect(porPlaceholder('Ruta local').disabled).toBe(true)
      expect(boton('+ Añadir regla').disabled).toBe(true)
      expect(document.querySelector<HTMLButtonElement>('button[aria-label="Quitar regla"]')!.disabled).toBe(true)

      await act(async () => { terminar({ ...structuredClone(AJUSTES), path_mappings: [{ from: '/data/otra', to: '/mnt/media' }] }) })
      await esperar()
      expect(porPlaceholder('Ruta de Radarr/Sonarr').disabled).toBe(false)
      expect(porPlaceholder('Ruta de Radarr/Sonarr').value).toBe('/data/otra')
    })
  })
})

describe('Configuración: foco, estados opcionales y lo que pide una subida', () => {
  const frames = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
  const buscar = (q: string) => escribir(document.querySelector<HTMLInputElement>('.aj-resumen input[aria-label="Buscar en Configuración"]')!, q)
  const intro = () => act(async () => {
    document.querySelector<HTMLInputElement>('input[aria-label="Buscar en Configuración"]:not([hidden] *)')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  })

  it('Discord and Telegram without their secret are optional: a neutral pill, never the red of what blocks an upload', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), notify_discord_webhook_configured: false, notify_discord_webhook_masked: null,
    }))
    await montar(false, '/settings/notificaciones')
    const area = dentro('notificaciones')
    const pastilla = (id: string) => area.querySelector(`#${id} .aj-estado`)!
    for (const id of ['aj-notif-discord', 'aj-notif-telegram']) {
      expect(pastilla(id).textContent).toBe('Sin configurar')
      expect(pastilla(id).className).toContain('aj-estado--neutro')
    }
    expect(area.querySelector('.aj-estado--falta')).toBeNull()
  })

  it('on the narrow-screen picker the focus stays on it after a change, so the arrows reach every area', async () => {
    await montar(false, '/settings/emuwarez')
    const selector = document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!
    selector.focus()
    for (const id of ['otros-trackers', 'tmdb', 'diagnostico', 'backup']) {
      await escribir(selector, id)
      await frames()
      expect(abierta()).toEqual([id])
      expect(document.activeElement).toBe(selector)
    }
    // A row or a link still moves the focus to the area it opens.
    await abrirArea('tmdb')
    await frames()
    expect(document.activeElement).toBe(dentro('tmdb'))
  })

  it('a side-list name cut by its ellipsis shows the whole name on hover; one that fits gets no tooltip', async () => {
    await montar(false, '/settings/tmdb')
    const enlace = document.querySelector<HTMLAnchorElement>('a.aj-lateral__enlace[href="/settings/proveedores-imagenes"]')!
    const nombre = enlace.querySelector<HTMLElement>('.aj-lateral__nombre')!
    const medir = (scroll: number, client: number) => {
      Object.defineProperty(nombre, 'scrollWidth', { configurable: true, value: scroll })
      Object.defineProperty(nombre, 'clientWidth', { configurable: true, value: client })
    }
    const pasar = () => act(async () => {
      enlace.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: enlace }))
      enlace.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, relatedTarget: document.body }))
    })
    medir(180, 120)
    await pasar()
    expect(enlace.title).toBe('Proveedores de imágenes')
    medir(120, 120)
    await pasar()
    expect(enlace.hasAttribute('title')).toBe(false)
  })

  it('an open area is a region named by its title', async () => {
    await montar(false, '/settings/tmdb')
    const region = dentro('tmdb') as HTMLElement
    expect(region.getAttribute('role')).toBe('region')
    expect(region.getAttribute('aria-label')).toBe('TMDb')
  })

  it('back on the overview, the row of the area you were in takes the focus; not when the focus went elsewhere', async () => {
    await montar(false, '/settings/qbittorrent')
    await pulsar(document.querySelector('nav[aria-label="Estás en"] a')!)
    await frames()
    expect(document.activeElement).toBe(document.querySelector('.aj-resumen__grupos a[href="/settings/qbittorrent"]'))

    await abrirArea('widget')
    await frames()
    // The main menu's «Configuración» keeps its own focus: the page does not take it.
    const menu = document.createElement('button')
    document.body.appendChild(menu)
    menu.focus()
    await act(async () => {
      window.history.pushState({}, '', '/settings')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await frames()
    expect(abierta()).toEqual([])
    expect(document.activeElement).toBe(menu)
    menu.remove()
  })

  it('Enter on a group heading focuses the first control under it, and the hit is named without its state', async () => {
    await montar()
    await buscar('discord')
    const principal = document.querySelector('.aj-resultado--principal .aj-resultado__texto')
    expect(principal?.textContent).toBe('Discord')
    await intro()
    await frames()
    expect(abierta()).toEqual(['notificaciones'])
    const interruptor = dentro('notificaciones').querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector('input')
    expect(document.activeElement).toBe(interruptor)
  })

  it('Enter on an area\'s own name opens it with the focus on its first control, never a destructive confirmation', async () => {
    await montar()
    // A field found by its help text («…en TMDb») does not win over the area named by the search.
    await buscar('tmdb')
    await intro()
    await frames()
    expect(abierta()).toEqual(['tmdb'])
    expect(document.activeElement).toBe(dentro('tmdb').querySelector('input[placeholder="API key de TMDb"]'))

    // Cuenta: its current user is read-only (disabled), so the first field to fill in takes it.
    await act(async () => { window.history.pushState({}, '', '/settings'); window.dispatchEvent(new PopStateEvent('popstate')) })
    await buscar('cuenta')
    await intro()
    await frames()
    expect(abierta()).toEqual(['cuenta'])
    const activo = document.activeElement as HTMLInputElement
    expect(activo.tagName).toBe('INPUT')
    expect(activo.disabled).toBe(false)
    expect(dentro('cuenta').contains(activo)).toBe(true)

    // Backup: the list to restore from, not the box that confirms the restore.
    await act(async () => { window.history.pushState({}, '', '/settings'); window.dispatchEvent(new PopStateEvent('popstate')) })
    await buscar('backup')
    await intro()
    await frames()
    expect(abierta()).toEqual(['backup'])
    expect(document.activeElement).toBe(document.querySelector('select[aria-label="Backup que restaurar"]'))
  })

  it('Enter on a part whose first box confirms something destructive focuses its heading, never that box', async () => {
    await montar()
    await buscar('fragmentacion')
    await intro()
    await frames()
    expect(abierta()).toEqual(['diagnostico'])
    const activo = document.activeElement as HTMLElement
    expect(activo.matches('.aj-cab__titulo')).toBe(true)
    expect(activo.textContent).toContain('Base de datos')
    expect(document.querySelector('input[aria-label="Confirmación de VACUUM"]')).not.toBe(activo)

    // Restoring a backup: its first control is the backup list, not the confirmation.
    await buscar('restaurar backup')
    await intro()
    await frames()
    expect(abierta()).toEqual(['backup'])
    expect(document.activeElement).toBe(document.querySelector('select[aria-label="Backup que restaurar"]'))
  })
})
