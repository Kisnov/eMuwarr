// @vitest-environment jsdom
// Pins down how Configuración behaves (saving, unsaved changes, masked secrets, the VACUUM and restore
// confirmations) so the page can be reshaped without changing it. The page is an overview of areas and one area per
// address (/settings/<area>); every config area stays mounted, hidden, so most tests can reach a field without
// opening its area first.
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SettingsData } from '../../api/settings'
import type { IntegrationTestResult } from '../../api/integrationTests'

vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn(), updateSettings: vi.fn() }))
vi.mock('../../api/maintenance', () => ({
  getMaintenanceStatus: vi.fn(), createBackup: vi.fn(), listBackups: vi.fn(), downloadBackup: vi.fn(),
  uploadBackup: vi.fn(), restoreBackup: vi.fn(), runIntegrityCheck: vi.fn(), runVacuum: vi.fn(),
  previewVacuum: vi.fn(), getMaintenanceRuns: vi.fn(async () => ({ backup: null, integrity_check: null, vacuum: null })),
  getVersionInfo: vi.fn(), getDiagnosticoRuntime: vi.fn(),
}))
vi.mock('../../api/integrationTests', () => ({
  testTmdbConnection: vi.fn(), testQbitConnection: vi.fn(), testImghostConnection: vi.fn(),
  testTrackerConnection: vi.fn(),
}))
vi.mock('../../api/notifications', () => ({ testDiscordNotification: vi.fn(), testTelegramNotification: vi.fn() }))
vi.mock('../../api/auth', () => ({
  getMe: vi.fn(), changeCredentials: vi.fn(), getSessions: vi.fn(), closeOtherSessions: vi.fn(),
}))
vi.mock('../../api/system', () => ({ getUploadConcurrencyEstimate: vi.fn() }))
// The provider order picker reads its list on its own: answered, so its retry doesn't join the page's.
vi.mock('../../api/nomenclature', () => ({ getEmuProviders: vi.fn(async () => ({ providers: [] })) }))
vi.mock('../../api/widget', () => ({
  getWidgetKeyStatus: vi.fn(), generateWidgetKey: vi.fn(), removeWidgetKey: vi.fn(),
}))
vi.mock('../../api/mcp', () => ({
  getMcp: vi.fn(async () => ({
    enabled: false, path: '/mcp', local_hosts: ['localhost'], env_hosts: [], allowed_hosts: [], scopes: ['read'], tokens: [],
  })),
  updateMcp: vi.fn(), createMcpToken: vi.fn(), revokeMcpToken: vi.fn(), revokeAllMcpTokens: vi.fn(),
}))
vi.mock('../../api/ai', () => ({
  getAi: vi.fn(async () => ({
    enabled: false, api_type: 'openai-chat', base_url: '', model: '', api_key_configured: false, api_key_masked: null,
    api_types: ['openai-chat', 'anthropic-messages'],
  })),
  updateAi: vi.fn(), testAi: vi.fn(),
}))

import { fetchSettings, updateSettings } from '../../api/settings'
import {
  getMaintenanceRuns, getMaintenanceStatus, listBackups, getVersionInfo, getDiagnosticoRuntime, previewVacuum, runVacuum, restoreBackup, createBackup,
} from '../../api/maintenance'
import { testImghostConnection, testQbitConnection, testTrackerConnection } from '../../api/integrationTests'
import { testDiscordNotification } from '../../api/notifications'
import { getMe, changeCredentials, getSessions, closeOtherSessions } from '../../api/auth'
import { getWidgetKeyStatus, generateWidgetKey, removeWidgetKey } from '../../api/widget'
import { getUploadConcurrencyEstimate, type UploadConcurrencyEstimate } from '../../api/system'
import { hasUnsavedChanges, setLeavePrompt } from '../../utils/unsavedGuard'
import { restoreSectionPath, returnToSectionStart, sectionPath } from '../../utils/sectionPaths'
import { SettingsPage } from '../SettingsPage'
import { formatBytes, formatDate } from '../../utils/format'
import { api, getToken, setToken, setUnauthorizedHandler } from '../../api/client'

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
  // imgbox needs no key, so uploads have a host; imgbb still lacks its key (its area warns).
  image_hosts_enabled: ['imgbox', 'imgbb'],
  image_host_keys_configured: [],
  tmdb_api_key_configured: true,
  tmdb_api_key_masked: 'tmdb****1234',
  emu_api_key_configured: true,
  emu_api_key_masked: 'emu****5678',
  other_trackers: [
    { id: 'nobs', nombre: 'N.O.B.S', url: 'https://nobs.rawsmoke.net', configured: true, masked: 'nobs…1234', ids_checked: true },
    { id: 'mnv', nombre: 'Milnueve', url: 'https://tracker.milnueve.cc', configured: false, masked: null, ids_checked: true },
  ],
  marcas_por_tracker: { nobs: null, mnv: { personal_release: ['OTRO'], anonimos: [] } },
  emu_username: 'gabriel',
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
  notify_peticiones_modo: 'al_momento',
  notify_app_url: null,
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

async function montar(estricto = false, path = '/settings') {
  window.history.replaceState({}, '', path)
  contenedor = document.createElement('div')
  document.body.appendChild(contenedor)
  raiz = createRoot(contenedor)
  await act(async () => { raiz.render(estricto ? <StrictMode><SettingsPage /></StrictMode> : <SettingsPage />) })
  await esperar()
}

// Inside one area (`[data-area]`), or anywhere when no area is given.
const within = (area?: string): ParentNode => (area ? document.querySelector(`[data-area="${area}"]`)! : document.body)

function boton(texto: string, area?: string): HTMLButtonElement {
  const b = [...within(area).querySelectorAll('button')].find(x => x.textContent?.trim() === texto)
  if (!b) throw new Error(`No hay botón «${texto}»`)
  return b as HTMLButtonElement
}

function porPlaceholder(texto: string): HTMLInputElement {
  const i = [...document.body.querySelectorAll('input')].find(x => x.placeholder.startsWith(texto))
  if (!i) throw new Error(`No hay campo con placeholder «${texto}»`)
  return i
}

// The field whose label starts with `texto`: the control in its row, inside `area` when given.
function campo(texto: string, area?: string): HTMLInputElement {
  const l = [...within(area).querySelectorAll('label')].find(x => x.textContent?.trim().startsWith(texto))
  const i = l?.closest('.form-group')?.querySelector('input')
  if (!i) throw new Error(`No hay campo «${texto}»`)
  return i
}

// The «Probar conexión» buttons of an area, in its order.
const testButtonsIn = (area: string) => [...within(area).querySelectorAll<HTMLButtonElement>('button')].filter(b => b.textContent === 'Probar conexión')

async function pulsar(el: Element) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })) })
  await esperar()
}

// Opens an area the way a person does: its row on the overview or, inside an area, its link in the side list.
async function openArea(id: string) {
  const enlace = [...document.querySelectorAll<HTMLAnchorElement>(`a[href="/settings/${id}"]`)]
    .find(a => !a.closest('[hidden]') && (a.matches('.aj-fila-area') || a.matches('.aj-lateral__enlace')))
  if (!enlace) throw new Error(`No hay enlace a «${id}»`)
  await pulsar(enlace)
  await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
}

const searchBox = () => [...document.querySelectorAll<HTMLInputElement>('input[aria-label="Buscar en Configuración"]')].find(i => !i.closest('[hidden]'))!

const openAreas = () => [...document.querySelectorAll<HTMLElement>('[data-area]')].filter(e => !e.hidden).map(e => e.dataset.area)

async function escribir(el: HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, valor: string) {
  await act(async () => {
    const proto = Object.getPrototypeOf(el)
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
    library_additional_roots: p.library_additional_roots ?? [],
    uploadrr_allowed_roots: typeof p.uploadrr_allowed_roots === 'string' ? p.uploadrr_allowed_roots.split(',').map(x => x.trim()) : AJUSTES.uploadrr_allowed_roots,
  } as unknown as SettingsData))
  vi.mocked(getMaintenanceStatus).mockResolvedValue({
    ok: true,
    config_inventory: { config_dir: '/config', exists: true, files: [], total_size_bytes: 0 },
    database: { ok: true, db_path: '/config/app.db', size_bytes: 4096, page_count: 4, freelist_count: 0, fragmentation_pct: 0 },
    backups_count: 1,
    latest_backup: null,
  })
  vi.mocked(getMaintenanceRuns).mockResolvedValue({ backup: null, integrity_check: null, vacuum: null })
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

describe('Configuración: the shared form', () => {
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
    expect(within('qbittorrent').textContent).toContain('dejar vacío para mantener la actual')
    expect(campo('Tag').value).toBe('Subidas')
    expect(document.querySelector('[data-tour="settings-content"]')).not.toBeNull()
    expect(hayCambios()).toBe(false)
  })

  it('the tour\'s «Configuración» step finds its frame on the overview and in every area', async () => {
    await montar()
    expect(document.querySelectorAll('[data-tour="settings-content"]')).toHaveLength(1)
    for (const id of ['trackers', 'notificaciones', 'diagnostico', 'backup']) {
      await openArea(id)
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
      image_hosts_enabled: ['imgbox', 'imgbb'],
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
    expect(texto()).toContain('Lat-Team')
    await escribir(porPlaceholder('API key de Lat-Team'), 'clave-lt')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].tracker_api_keys).toEqual({ lt: 'clave-lt' })
  })

  it('a tracker without a key shows it in a neutral tone: it is optional, nothing is blocked', async () => {
    await montar()
    const state = (id: string) => document.querySelector(`[aria-controls="aj-tracker-${id}"] .aj-tracker__estado`)!
    expect(state('nobs').className).toContain('aj-estado--ok')
    expect(state('mnv').className).toContain('aj-estado--neutro')
    expect(state('mnv').textContent).toBe('Sin clave')
    expect(within('trackers').querySelector('.aj-estado--falta')).toBeNull()
  })

  it('las marcas de un tracker son las generales hasta marcarlas aparte; las de eMuwarez, siempre', async () => {
    await montar()
    const igual = () => [...document.body.querySelectorAll<HTMLLabelElement>('label')]
      .filter(l => l.textContent?.trim() === 'Las generales, que están en Subida').map(l => l.querySelector('input')!)
    expect(igual().map(i => i.checked)).toEqual([true, false])  // N.O.B.S las generales, Milnueve las suyas
    expect(document.querySelector('[data-tracker="emu"]')?.textContent).toContain('Usa las generales, que están en Subida.')
    expect(within('subida').querySelector('.aj-grupos')).not.toBeNull()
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
    const quitar = [...document.querySelectorAll<HTMLButtonElement>('[data-area="trackers"] button')].filter(x => x.textContent?.trim() === 'Quitar la clave')
    expect(quitar).toHaveLength(2)  // eMuwarez's and N.O.B.S's
    await pulsar(quitar[1])
    expect(campo('API key de N.O.B.S').placeholder).toBe('Se quitará al guardar')
    expect(hayCambios()).toBe(true)
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.clear).toEqual(['nobs_api_key'])
    expect(payload).not.toHaveProperty('tracker_api_keys')
  })

  it("eMuwarez's key can be removed too; typing a new one takes that back", async () => {
    await montar()
    const area = document.querySelector('[data-tracker="emu"]')!
    const quitar = () => [...area.querySelectorAll('button')].find(x => /^(Quitar la clave|No quitarla)$/.test(x.textContent!.trim()))
    await pulsar(quitar()!)
    const clave = area.querySelector<HTMLInputElement>('input[type="password"]')!
    expect(clave.placeholder).toBe('Se quitará al guardar')
    expect(hayCambios()).toBe(true)
    const unsaved = (id: string) => !!document.querySelector(`a.aj-lateral__enlace[href="/settings/${id}"] .aj-lateral__cambio`)
    expect([unsaved('trackers'), unsaved('subida')]).toEqual([true, false])
    await escribir(clave, 'nueva')
    expect(quitar()).toBeUndefined()
    await escribir(clave, '')
    expect(hayCambios()).toBe(false)

    await pulsar(quitar()!)
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.clear).toEqual(['emu_api_key'])
    expect(payload).not.toHaveProperty('emu_api_key')
  })

  it('«Pausar» of a tracker travels alone, and its row says so once saved', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), paused_trackers: ['nobs'] }))
    vi.mocked(updateSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), paused_trackers: ['emu'] }))
    await montar()
    const pausar = (id: string) => [...document.querySelectorAll<HTMLInputElement>(`[data-tracker="${id}"] input[role="switch"]`)]
      .filter(x => document.querySelector(`label[for="${x.id}"]`)?.textContent?.startsWith('Pausar'))
    const state = (id: string) => document.querySelector(`[data-tracker="${id}"] .aj-tracker__estado`)?.textContent
    // Milnueve has no key: nothing to pause.
    expect(['emu', 'nobs', 'mnv'].map(id => pausar(id).length)).toEqual([1, 1, 0])
    expect(pausar('nobs')[0].checked).toBe(true)
    expect(state('nobs')).toBe('En pausa')
    expect(hayCambios()).toBe(false)

    await pulsar(pausar('nobs')[0])
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/trackers"] .aj-lateral__cambio')).not.toBeNull()
    await pulsar(pausar('emu')[0])
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].tracker_paused).toEqual({ emu: true, nobs: false })
    expect([state('emu'), state('nobs')]).toEqual(['En pausa', 'Configurada'])
    expect(hayCambios()).toBe(false)

    // Saving anything else leaves the pauses alone: another tab may have changed them since.
    await escribir(campo('URL del WebUI'), 'http://qbit.local:8080')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[1][0]).not.toHaveProperty('tracker_paused')
  })

  it('the principal tracker is chosen in Trackers, travels only when changed and says when it cannot be used', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => (
      { ...structuredClone(AJUSTES), principal_tracker: '', principal_in_use: 'emu' }))
    vi.mocked(updateSettings).mockImplementation(async () => (
      { ...structuredClone(AJUSTES), principal_tracker: 'nobs', principal_in_use: 'emu', paused_trackers: ['nobs'] }))
    await montar()
    const principal = () => [...document.querySelectorAll('[data-area="trackers"] label')]
      .find(l => l.textContent?.startsWith('Tracker principal'))!.closest('.form-group')!.querySelector('select')!
    const opciones = () => [...principal().options].map(o => o.textContent)
    const marked = () => [...document.querySelectorAll('.aj-tracker__principal')].map(m => m.closest('li')!.dataset.tracker)
    // None chosen yet: it doesn't pass for a choice of eMuwarez, but its row says it is the one in use.
    expect(marked()).toEqual(['emu'])
    expect(principal().value).toBe('')
    expect(opciones()).toEqual(['Automático (eMuwarez)', 'eMuwarez', 'N.O.B.S'])  // Milnueve has no key
    await escribir(campo('URL del WebUI'), 'http://qbit.local:8080')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).not.toHaveProperty('principal_tracker')

    // Another tab chose N.O.B.S and paused it: this form takes it, and says which one stands in.
    expect(principal().value).toBe('nobs')
    expect(opciones()).toEqual(['Automático', 'eMuwarez', 'N.O.B.S (en pausa)'])
    const area = document.querySelector('[data-area="trackers"]')!
    expect(marked()).toEqual(['emu'])
    expect(area.querySelector('.aj-campo__aviso')?.textContent)
      .toBe('N.O.B.S no se puede usar ahora (en pausa): mientras tanto se usa eMuwarez. Elige otro si no va a volver.')
    expect(principal().getAttribute('aria-describedby')).toContain(area.querySelector('.aj-campo__aviso')!.id)
    const overview = () => [...document.querySelectorAll('#aj-fila-trackers-datos .aj-dato')].map(d => d.textContent)
    expect(overview().slice(0, 2)).toEqual(['Principal N.O.B.S', 'Mientras tanto eMuwarez'])
    await escribir(principal(), 'emu')
    expect(area.querySelector('.aj-campo__aviso')).toBeNull()
    // Another one picked: the overview stops talking about the stand-in before saving.
    expect(overview().slice(0, 2)).toEqual(['Principal eMuwarez', 'En pausa N.O.B.S'])
    expect(document.getElementById('aj-fila-trackers-estado')?.textContent).toBe('2 de 3 con clave')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[1][0].principal_tracker).toBe('emu')
  })

  it('the «Principal» mark follows the choice in the form, before saving', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => (
      { ...structuredClone(AJUSTES), principal_tracker: '', principal_in_use: 'emu' }))
    await montar()
    const marked = () => [...document.querySelectorAll('.aj-tracker__principal')].map(m => m.closest('li')!.dataset.tracker)
    expect(marked()).toEqual(['emu'])
    await escribir(within('trackers').querySelector('select')!, 'nobs')
    expect(marked()).toEqual(['nobs'])
  })

  it('with every tracker paused, the chosen principal has no stand-in to name', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => (
      { ...structuredClone(AJUSTES), principal_tracker: 'nobs', principal_in_use: 'emu', paused_trackers: ['emu', 'nobs'] }))
    await montar()
    expect(document.querySelector('[data-area="trackers"] .aj-campo__aviso')?.textContent)
      .toBe('N.O.B.S no se puede usar ahora (en pausa) y no hay otro que lo sustituya.')
    expect(document.querySelector('#aj-fila-trackers-datos')?.textContent).toContain('Mientras tanto Ninguno')
  })

  it('with a single tracker there is no principal to choose', async () => {
    const solo = structuredClone(AJUSTES)
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...solo, principal_tracker: '', principal_in_use: 'emu', other_trackers: solo.other_trackers!.map(o => ({ ...o, configured: false })) }))
    await montar()
    expect([...document.querySelectorAll('label')].some(l => l.textContent?.startsWith('Tracker principal'))).toBe(false)
    expect(document.querySelector('.aj-tracker__principal')).toBeNull()
  })

  it('a closed tracker says so and only lets its saved key be removed', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), closed_trackers: ['emu', 'nobs'] }))
    await montar()
    const nobs = document.querySelector('.aj-tracker[data-name="N.O.B.S"]')!
    expect(nobs.querySelector('.aj-tracker__estado')?.textContent).toBe('Cerrado')
    const emu = document.querySelector('[data-tracker="emu"]')!
    expect(emu.querySelector('.aj-tracker__estado')?.textContent).toBe('Cerrado')
    expect(nobs.querySelector('input')).toBeNull()
    expect(nobs.textContent).toContain('N.O.B.S ha cerrado')
    // Nothing of eMuwarez's either; the groups you upload with aren't its own and stay.
    expect(emu.querySelector('input')).toBeNull()
    expect(within('subida').querySelector('.aj-grupos')).not.toBeNull()

    await pulsar([...nobs.querySelectorAll('button')].find(b => b.textContent === 'Quitar la clave')!)
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].clear).toEqual(['nobs_api_key'])
  })

  it('una URL de qBittorrent inválida no se guarda', async () => {
    await montar()
    await escribir(campo('URL del WebUI'), 'qbit.local')
    await pulsar(boton('Guardar'))
    expect(updateSettings).not.toHaveBeenCalled()
    expect(texto()).toContain('La URL de qBittorrent debe empezar por http:// o https://')
  })

  it('saving with a wrong field in a closed area opens that area', async () => {
    await montar()
    await openArea('tmdb')
    await escribir(campo('URL del WebUI'), 'qbit.local')
    await pulsar(boton('Guardar'))
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(updateSettings).not.toHaveBeenCalled()
    expect(openAreas()).toEqual(['qbittorrent'])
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
    await pulsar(testButtonsIn('qbittorrent')[0])
    expect(testQbitConnection).toHaveBeenCalledWith({
      url: 'http://qbit:8080', username: 'admin', password: 'secreta', qui_proxy_url: undefined,
    })
  })

  it('el resultado de qBittorrent deja de verse al cambiar lo probado', async () => {
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await pulsar(testButtonsIn('qbittorrent')[0])
    expect(texto()).toContain('✓ Conectado')
    await escribir(campo('Contraseña', 'qbittorrent'), 'otra')
    expect(texto()).not.toContain('✓ Conectado')
  })

  it('el resultado de eMuwarez es el de la clave probada: dice lo que no comprueba y se va al cambiarla', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: true, service: 'emu', status: 'connected', message: 'Lectura correcta; el permiso de subida no se comprueba',
      details: { solo_lectura: true },
    })
    await montar()
    await escribir(porPlaceholder('API key de eMuwarez'), ' nueva ')
    await pulsar(testButtonsIn('trackers')[0])
    expect(testTrackerConnection).toHaveBeenCalledWith('emu', 'nueva')
    expect(texto()).toContain('✓ Lectura correcta; el permiso de subida no se comprueba')
    await escribir(porPlaceholder('API key de eMuwarez'), 'otra')
    expect(texto()).not.toContain('Lectura correcta')
  })

  it('«Probar conexión» de N.O.B.S sin clave escrita prueba la guardada, y se puede repetir enseguida', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: false, service: 'nobs', status: 'invalid_key', message: 'N.O.B.S no acepta la API key: no es válida o ha caducado',
    })
    await montar()
    await pulsar(testButtonsIn('trackers')[1])
    expect(testTrackerConnection).toHaveBeenCalledWith('nobs', undefined)
    expect(texto()).toContain('✗ API key inválida')
    // sin espera: se puede volver a probar enseguida
    expect(testButtonsIn('trackers')[1].disabled).toBe(false)
    expect(updateSettings).not.toHaveBeenCalled()
  })

  it('el resultado de N.O.B.S se enseña y se va al cambiar la clave; Milnueve, sin clave, no se puede probar', async () => {
    vi.mocked(testTrackerConnection).mockResolvedValue({
      ok: false, service: 'nobs', status: 'rejected', message: 'N.O.B.S pide una comprobación anti-bot desde esta IP; la API key no se ha llegado a probar',
    })
    await montar()
    // eMuwarez, N.O.B.S, Milnueve, TMDb, qBittorrent and the AI assistant
    expect([...document.body.querySelectorAll('button')].filter(b => b.textContent === 'Probar conexión')).toHaveLength(6)
    const [, nobs, milnueve] = testButtonsIn('trackers')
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
    await pulsar(testButtonsIn('trackers')[1])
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
    await pulsar(testButtonsIn('qbittorrent')[0])
    expect(texto()).toContain('✓ Conectado')
    await pulsar(boton('Quitar el proxy de qui'))
    expect(texto()).not.toContain('✓ Conectado')
  })

  it('el resultado de qBittorrent deja de verse al pulsar «Quitar la contraseña» y no vuelve al deshacerlo', async () => {
    vi.mocked(testQbitConnection).mockResolvedValue({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' })
    await montar()
    await pulsar(testButtonsIn('qbittorrent')[0])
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
    await pulsar(testButtonsIn('qbittorrent')[0])
    await pulsar(boton('Quitar la contraseña'))
    await pulsar(boton('No quitarla'))
    await act(async () => { responder({ ok: true, service: 'qbittorrent', status: 'ok', message: 'Conectado' }) })
    await esperar()
    expect(texto()).not.toContain('✓ Conectado')
    expect(testButtonsIn('qbittorrent')[0]).toBeTruthy()
  })

  it('una prueba en curso de la clave guardada de N.O.B.S no enseña su resultado si entretanto se guarda otra', async () => {
    let responder!: (r: IntegrationTestResult) => void
    vi.mocked(testTrackerConnection).mockReturnValue(new Promise(r => { responder = r }))
    await montar()
    await pulsar(testButtonsIn('trackers')[1])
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
    await pulsar(testButtonsIn('trackers')[1])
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

  it('changing area with changes neither asks nor loses anything: what was typed stays and is saved with the rest', async () => {
    const preguntar = vi.fn()
    setLeavePrompt(preguntar)
    await montar()
    await openArea('qbittorrent')
    await escribir(campo('Tag'), 'Nuevo')
    await openArea('notificaciones')
    expect(preguntar).not.toHaveBeenCalled()
    expect(openAreas()).toEqual(['notificaciones'])
    expect(texto()).toContain('Mostrar avisos en la campana')
    await openArea('qbittorrent')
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

describe('Configuración: overview, areas and address', () => {
  const fila = (id: string) => document.querySelector<HTMLAnchorElement>(`a.aj-fila-area[href="/settings/${id}"]`)!
  const facts = (id: string) => document.getElementById(`aj-fila-${id}-datos`)?.textContent ?? ''
  const state = (id: string) => document.getElementById(`aj-fila-${id}-estado`)
  const franja = () => document.querySelector<HTMLElement>('.aj-pendiente')

  it('the overview shows every area with its state and facts, and a row\'s accessible name is the area alone', async () => {
    await montar()
    expect(openAreas()).toEqual([])
    expect([...document.querySelectorAll('.aj-resumen__titulo')].map(h => h.textContent))
      .toEqual(['Conexiones', 'Subida y biblioteca', 'Esta instalación', 'Mantenimiento'])
    // Conexiones holds four rows; image hosts sit beside video providers.
    const connections = document.querySelector('[aria-labelledby="aj-grupo-conexiones"]')!
    expect([...connections.querySelectorAll('.aj-fila-area__nombre')].map(n => n.textContent))
      .toEqual(['Trackers', 'TMDb', 'qBittorrent', 'Asistente de IA'])
    const upload = document.querySelector('[aria-labelledby="aj-grupo-subida"]')!
    expect([...upload.querySelectorAll('.aj-fila-area__nombre')].map(n => n.textContent))
      .toEqual(['Subida', 'Proveedores de vídeo', 'Proveedores de imágenes', 'Biblioteca'])

    expect(state('trackers')?.textContent).toBe('2 de 3 con clave')
    expect(state('trackers')?.className).toContain('aj-estado--ok')
    expect(facts('trackers')).toContain('N.O.B.S')
    expect(facts('subida')).toContain('GRUPO, OTRO')
    expect(facts('tmdb')).toContain('(ES)')
    expect(state('qbittorrent')?.textContent).toBe('Configurado')
    expect(facts('qbittorrent')).toContain('http://qbit:8080')
    expect(state('proveedores-imagenes')?.textContent).toBe('Falta una clave')
    expect(facts('biblioteca')).toContain('/data')
    expect(facts('biblioteca')).toContain('Deja fuera los grupos de otros trackers')
    expect(facts('backup')).toContain('Copias 1')

    const a = fila('trackers')
    expect(document.getElementById(a.getAttribute('aria-labelledby')!)?.textContent).toBe('Trackers')
    expect(a.getAttribute('aria-describedby')!.split(' ')).toEqual(['aj-fila-trackers-estado', 'aj-fila-trackers-datos'])
    // Everything is set: nothing blocks an upload, so there is no strip.
    expect(franja()).toBeNull()
  })

  it('the strip of what is missing names only what really blocks an upload: not qBittorrent', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null, image_hosts_enabled: [],
      uploadrr_allowed_roots: [], qbit_url: null, qbit_configured: false,
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, configured: false, masked: null })),
    }))
    await montar()
    expect(franja()?.querySelector('[role="status"]')?.textContent).toBe('Faltan 3 ajustes para poder subir.')
    expect([...franja()!.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])).toEqual([
      ['API key de un tracker', '/settings/trackers'],
      ['Un proveedor de imágenes', '/settings/proveedores-imagenes'],
      ['Rutas permitidas', '/settings/biblioteca'],
    ])
    // Only the sentence is announced, not the buttons.
    expect(franja()!.getAttribute('role')).toBeNull()
    expect(state('trackers')?.className).toContain('aj-estado--falta')
    // qBittorrent is optional (the backend skips it): a warning, never a missing piece.
    expect(state('qbittorrent')?.textContent).toBe('Sin URL')
    expect(state('qbittorrent')?.className).toContain('aj-estado--aviso')
    expect(facts('qbittorrent')).toBe('Sin él, nada de lo que subes se siembra.')
    // Its own header says the same, in the same amber, and why.
    const qbitHeader = within('qbittorrent').querySelector('.aj-cab')!
    expect(qbitHeader.querySelector('.aj-estado')?.textContent).toBe('Sin URL')
    expect(qbitHeader.querySelector('.aj-estado')?.className).toContain('aj-estado--aviso')
    expect(qbitHeader.querySelector('.aj-cab__desc')?.textContent).toContain('nada de lo que subes se siembra')

    await pulsar(franja()!.querySelector('a')!)
    expect(openAreas()).toEqual(['trackers'])
  })

  it('with no key left at all, the trackers row says so instead of asking for another main one', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), principal_tracker: 'nobs', principal_in_use: 'emu', emu_api_key_configured: false, emu_api_key_masked: null,
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, configured: false, masked: null })),
    }))
    await montar()
    expect(state('trackers')?.textContent).toBe('0 de 3 con clave')
    expect(state('trackers')?.className).toContain('aj-estado--falta')
  })

  it('without the eMuwarez key but with another tracker\'s, the strip does not ask for it: that upload goes ahead', async () => {
    // The backend asks each upload for its own tracker's key (upload_preflight.errores_de_claves): N.O.B.S has one.
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null,
    }))
    await montar()
    expect(franja()).toBeNull()
    // eMuwarez's own row still says it has no key, without red: it is not required.
    expect(state('trackers')?.textContent).toBe('1 de 3 con clave')
    expect(state('trackers')?.className).toContain('aj-estado--ok')
    const emu = document.querySelector('[data-tracker="emu"] .aj-tracker__estado')!
    expect(emu.textContent).toBe('Sin clave')
    expect(emu.className).toContain('aj-estado--neutro')
    expect(within('trackers').querySelector('.aj-cab .aj-estado')).toBeNull()
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/trackers"] .aj-lateral__marca')).toBeNull()
  })

  it('with eMuwarez closed and no other key, the strip asks for one, and the closed one is not counted', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), closed_trackers: ['emu'],
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, configured: false })),
    }))
    await montar()
    expect([...franja()!.querySelectorAll('a')].map(a => a.getAttribute('href'))).toEqual(['/settings/trackers'])
    expect(state('trackers')?.className).toContain('aj-estado--falta')
    expect(state('trackers')?.textContent).toBe('0 de 2 con clave')
  })

  it('a key of a tracker that can\'t be uploaded to yet does not replace the eMuwarez one', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null,
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, ids_checked: false })),
    }))
    await montar()
    expect(franja()).not.toBeNull()
    expect(state('trackers')?.className).toContain('aj-estado--falta')
  })

  it('qBittorrent with only qui\'s proxy counts as set up, as the backend counts it', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_url: '', qbit_qui_configured: true }))
    await montar()
    expect(state('qbittorrent')?.textContent).toBe('Configurado')
    expect(facts('qbittorrent')).toContain('qui')
    expect(within('qbittorrent').querySelector('.aj-cab .aj-estado--ok')?.textContent).toBe('Configurado')
  })

  it('image hosts that all need a key and have none count as missing, as the pre-upload check fails them', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), image_hosts_enabled: ['imgbb'] }))
    await montar()
    expect(franja()?.querySelector('[role="status"]')?.textContent).toBe('Falta un ajuste para poder subir.')
    expect([...franja()!.querySelectorAll('a')].map(a => a.getAttribute('href'))).toEqual(['/settings/proveedores-imagenes'])
    expect(state('proveedores-imagenes')?.textContent).toBe('Falta una clave')

    // With its key saved, it is enough.
    await act(async () => { raiz.unmount() })
    contenedor.remove()
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), image_hosts_enabled: ['imgbb'], image_host_keys_configured: ['imgbb'],
    }))
    await montar()
    expect(franja()).toBeNull()
  })

  it('the qBittorrent row shows only the origin: never the user, password, path or query, saved or typed', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_url: 'http://admin:secreto@qbit:8080' }))
    await montar()
    expect(facts('qbittorrent')).toContain('http://qbit:8080')
    expect(facts('qbittorrent')).not.toContain('secreto')
    await escribir(campo('URL del WebUI'), 'http://otro:clave@qbit2:9090')
    expect(facts('qbittorrent')).toContain('http://qbit2:9090')
    expect(facts('qbittorrent')).not.toContain('clave')
    await escribir(campo('URL del WebUI'), 'https://qbit.local/qbt?token=ejemplo')
    expect(facts('qbittorrent')).toContain('https://qbit.local')
    expect(facts('qbittorrent')).not.toContain('token')
    await escribir(campo('URL del WebUI'), 'http://otro:clave@qbit2:9090')
    // The field itself keeps what was typed: it is what the connection uses.
    expect(campo('URL del WebUI').value).toBe('http://otro:clave@qbit2:9090')
  })

  it('Diagnóstico and Backup show a skeleton while the status arrives, and an error in their row if it does not', async () => {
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
    expect(facts('backup')).toContain('Copias 3')

    await act(async () => { raiz.unmount() })
    contenedor.remove()
    vi.mocked(getMaintenanceStatus).mockRejectedValueOnce(new Error('sin red'))
    await montar()
    expect(facts('diagnostico')).toBe('No se pudo leer el estado.')
    expect(facts('backup')).toBe('No se pudo leer el estado.')
  })

  it('a row opens its area: the address changes, the area takes the focus and the side list marks it', async () => {
    await montar()
    await pulsar(fila('tmdb'))
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(window.location.pathname).toBe('/settings/tmdb')
    expect(openAreas()).toEqual(['tmdb'])
    expect(document.activeElement).toBe(document.querySelector('[data-area="tmdb"]'))
    const nav = document.querySelector('nav[aria-label="Áreas de Configuración"]')!
    // Named by the area alone (its state describes it).
    expect([...nav.querySelectorAll('[aria-current="page"]')].map(a => document.getElementById(a.getAttribute('aria-labelledby')!)?.textContent)).toEqual(['TMDb'])
    expect(document.querySelector('nav[aria-label="Estás en"] [aria-current="page"]')?.textContent).toBe('TMDb')
  })

  it('the side list shows one link per area, grouped, and what each one lacks in words', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), tmdb_api_key_configured: false, qbit_url: null }))
    await montar(false, '/settings/trackers')
    const nav = document.querySelector('nav[aria-label="Áreas de Configuración"]')!
    expect([...nav.querySelectorAll('.aj-lateral__titulo')].map(p => p.textContent))
      .toEqual(['Conexiones', 'Subida y biblioteca', 'Esta instalación', 'Mantenimiento'])
    expect([...nav.querySelectorAll('.aj-lateral__nombre')].map(a => a.textContent)).toEqual([
      'Trackers', 'TMDb', 'qBittorrent', 'Asistente de IA', 'Subida', 'Proveedores de vídeo', 'Proveedores de imágenes',
      'Biblioteca', 'Notificaciones', 'Interfaz', 'Cuenta', 'Widget para Homepage', 'Integración MCP', 'Diagnóstico', 'Backup',
    ])
    const flag = (id: string) => nav.querySelector(`a[href="/settings/${id}"] .aj-lateral__marca`)?.textContent
    expect(flag('tmdb')).toBe('Sin clave')
    expect(flag('qbittorrent')).toBe('Sin URL')
    expect(flag('trackers')).toBeUndefined()
    // The narrow-screen picker says the same in its options.
    const options = [...document.querySelectorAll<HTMLOptionElement>('.aj-lateral__selector option')].map(o => o.textContent)
    expect(options).toContain('TMDb (Sin clave)')
    expect(document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!.value).toBe('trackers')
    // Open, an area's missing state is in its own header: its row doesn't repeat the pill, nor describe itself with it.
    const tmdb = nav.querySelector<HTMLAnchorElement>('a[href="/settings/tmdb"]')!
    await act(async () => { tmdb.click() })
    expect(flag('tmdb')).toBeUndefined()
    expect(tmdb.hasAttribute('aria-describedby')).toBe(false)
    expect(flag('qbittorrent')).toBe('Sin URL')
  })

  it('the side list repeats the overview\'s good states quietly, never on the open area, and names a link by its area alone', async () => {
    await montar(false, '/settings/tmdb')
    const nav = document.querySelector('nav[aria-label="Áreas de Configuración"]')!
    const link = (id: string) => nav.querySelector<HTMLAnchorElement>(`a[href="/settings/${id}"]`)!
    const state = (id: string) => link(id).querySelector('.aj-lateral__estado')
    // With a key that works it carries the green dot (`--ok`).
    expect(state('trackers')?.textContent).toBe('2 de 3 con clave')
    expect(state('trackers')?.className).toContain('aj-lateral__estado--ok')
    // What is missing stays the pill, never also a quiet state; an area the overview gives no state says nothing.
    expect(state('qbittorrent')?.textContent).toBe('Configurado')
    expect(link('proveedores-imagenes').querySelector('.aj-lateral__marca')?.textContent).toBe('Falta una clave')
    expect(state('proveedores-imagenes')).toBeNull()
    for (const id of ['subida', 'biblioteca', 'notificaciones', 'interfaz', 'cuenta', 'backup']) expect(state(id)).toBeNull()
    // The name names the link; the state (pill or quiet line) describes it.
    const trackers = link('trackers')
    expect(document.getElementById(trackers.getAttribute('aria-labelledby')!)?.textContent).toBe('Trackers')
    expect(trackers.getAttribute('aria-describedby')).toBe(state('trackers')!.id)
    expect(document.getElementById(link('proveedores-imagenes').getAttribute('aria-describedby')!)?.textContent).toBe('Falta una clave')
    // The open area's header already says its state: its row doesn't repeat it.
    await act(async () => { link('trackers').click() })
    expect(state('trackers')).toBeNull()
    expect(link('trackers').hasAttribute('aria-describedby')).toBe(false)
  })

  it('the side list sticks at the top when it fits, and one taller than the room sticks that much higher', async () => {
    // jsdom has no layout: the list is 700 px tall and the scroller as tall as the test says. The save bar spans only
    // the content column (ajustes.css), so no room is kept for it.
    let room = 900
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-lateral') ? 700 : 0 })
    const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-cuerpo') ? room : 0 })
    try {
      await montar(false, '/settings/trackers')
      expect(document.querySelector<HTMLElement>('.aj-lateral')!.style.top).toBe('')
      await act(async () => { raiz.unmount() })
      contenedor.remove()
      room = 600
      await montar(false, '/settings/trackers')
      expect(document.querySelector<HTMLElement>('.aj-lateral')!.style.top).toBe('-100px')
      // Nothing moves when the save bar shows.
      await escribir(campo('Tag'), 'Nuevo')
      expect(document.querySelector('.aj-guardado')).not.toBeNull()
      expect(document.querySelector<HTMLElement>('.aj-lateral')!.style.top).toBe('-100px')
    } finally {
      height.mockRestore()
      client.mockRestore()
    }
  })

  it('a lifted side list comes down to show a row the keyboard focuses above the scroller, and goes back up after', async () => {
    // A stuck list in jsdom: the scroller spans y 100-700; the list (700 px) sits at the scroller's top plus its `top`,
    // with its search at 0 and each row 32 px below the one before, from 70.
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-lateral') ? 700 : 0 })
    const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-cuerpo') ? 600 : 0 })
    const rect = (top: number, h: number) => ({ top, bottom: top + h, left: 0, right: 200, width: 200, height: h, x: 0, y: top, toJSON: () => ({}) })
    const box = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const aside = document.querySelector<HTMLElement>('.aj-lateral')!
      const asideTop = 100 + (parseFloat(aside.style.top) || 0)
      if (this.classList.contains('aj-cuerpo')) return rect(100, 600) as DOMRect
      if (this === aside) return rect(asideTop, 700) as DOMRect
      const rows = [...aside.querySelectorAll('.aj-lateral__enlace')]
      if (rows.includes(this)) return rect(asideTop + 70 + rows.indexOf(this) * 32, 32) as DOMRect
      if (aside.contains(this)) return rect(asideTop, 36) as DOMRect
      return rect(0, 0) as DOMRect
    })
    try {
      await montar(false, '/settings/notificaciones')
      const aside = document.querySelector<HTMLElement>('.aj-lateral')!
      const scroller = document.querySelector<HTMLElement>('.aj-cuerpo')!
      expect(aside.style.top).toBe('-100px')
      // Trackers, the first row, would be at y 70: the list comes down until it is 8 px inside the scroller's top.
      const first = aside.querySelector<HTMLElement>('a[href="/settings/trackers"]')!
      await act(async () => { first.focus() })
      expect(aside.style.top).toBe('-62px')
      expect(first.getBoundingClientRect().top).toBeGreaterThanOrEqual(scroller.getBoundingClientRect().top)
      // A row that already shows doesn't move it.
      await act(async () => { aside.querySelector<HTMLElement>('a[href="/settings/tmdb"]')!.focus() })
      expect(aside.style.top).toBe('-62px')
      // The search, at the list's top, brings it all the way down (never past 0).
      await act(async () => { aside.querySelector<HTMLElement>('input[type="search"]')!.focus() })
      expect(aside.style.top).toBe('')
      // Once the focus leaves the list, it goes back to its lift.
      await act(async () => {
        document.querySelector<HTMLElement>('[data-area="notificaciones"]')!.focus()
        await new Promise(r => setTimeout(r, 0))
      })
      expect(aside.style.top).toBe('-100px')
    } finally {
      height.mockRestore()
      client.mockRestore()
      box.mockRestore()
    }
  })

  it('a focus that also has to scroll the area places the list again afterwards, so the search stays in view', async () => {
    // The area's grid row (750 px) holds the stuck list (700 px) in a 500 px scroller: the list's place is clamped by
    // that row, which moves with the area's scroll.
    let scrolled = 0
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-lateral') ? 700 : 0 })
    const client = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-cuerpo') ? 500 : 0 })
    const rect = (top: number, h: number) => ({ top, bottom: top + h, left: 0, right: 200, width: 200, height: h, x: 0, y: top, toJSON: () => ({}) })
    const box = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      const aside = document.querySelector<HTMLElement>('.aj-lateral')!
      const rowTop = 100 - scrolled
      const asideTop = Math.max(rowTop, Math.min(100 + (parseFloat(aside.style.top) || 0), rowTop + 750 - 700))
      if (this.classList.contains('aj-cuerpo')) return rect(100, 500) as DOMRect
      if (this === aside) return rect(asideTop, 700) as DOMRect
      if (aside.contains(this)) return rect(asideTop, 36) as DOMRect
      return rect(0, 0) as DOMRect
    })
    try {
      // Whatever the area's scroll when Shift+Tab reaches the search, it ends whole inside the scroller.
      for (const [i, at] of [150, 110, 60].entries()) {
        if (i > 0) {
          await act(async () => { raiz.unmount() })
          contenedor.remove()
        }
        scrolled = 0
        await montar(false, '/settings/notificaciones')
        const aside = document.querySelector<HTMLElement>('.aj-lateral')!
        const scroller = document.querySelector<HTMLElement>('.aj-cuerpo')!
        Object.defineProperty(scroller, 'scrollTop', {
          configurable: true, get: () => scrolled, set: (v: number) => { scrolled = Math.max(0, Math.min(250, v)) },
        })
        expect(aside.style.top).toBe('-200px')
        await act(async () => { aside.querySelector<HTMLElement>('a[href="/settings/trackers"]')!.focus() })
        await act(async () => { scroller.scrollTop = at; scroller.dispatchEvent(new Event('scroll')) })
        const search = aside.querySelector<HTMLElement>('input[type="search"]')!
        await act(async () => { search.focus() })
        expect(search.getBoundingClientRect().top).toBeGreaterThanOrEqual(scroller.getBoundingClientRect().top)
      }
    } finally {
      height.mockRestore()
      client.mockRestore()
      box.mockRestore()
    }
  })

  it('the room kept under an open area follows the save bar\'s real height when it wraps', async () => {
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-guardado') ? 81 : 0 })
    try {
      await montar(false, '/settings/qbittorrent')
      const scroller = document.querySelector<HTMLElement>('.aj-cuerpo')!
      expect(scroller.style.getPropertyValue('--aj-guardado-real')).toBe('')
      await escribir(campo('Tag'), 'Nuevo')
      expect(scroller.style.getPropertyValue('--aj-guardado-real')).toBe('81px')
    } finally {
      height.mockRestore()
    }
  })

  it('a quiet state that doesn\'t fit beside its name is left out of the link\'s description, as it is out of sight', async () => {
    // jsdom has no layout: each line is 17 px tall at y 0, and only Trackers' state falls to the hidden second line.
    const top = vi.spyOn(HTMLElement.prototype, 'offsetTop', 'get').mockImplementation(function (this: HTMLElement) {
      return this.classList.contains('aj-lateral__estado') && this.dataset.stateOf === 'trackers' ? 17 : 0
    })
    const height = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get')
      .mockImplementation(function (this: HTMLElement) { return this.classList.contains('aj-lateral__linea') ? 17 : 0 })
    try {
      await montar(false, '/settings/tmdb')
      const link = (id: string) => document.querySelector<HTMLAnchorElement>(`nav a[href="/settings/${id}"]`)!
      expect(link('qbittorrent').getAttribute('aria-describedby')).toBe('aj-lateral-qbittorrent-estado')
      expect(link('trackers').querySelector('.aj-lateral__estado')?.textContent).toBe('2 de 3 con clave')
      expect(link('trackers').hasAttribute('aria-describedby')).toBe(false)
      // A pill (what is missing) always shows and is always described.
      expect(document.getElementById(link('proveedores-imagenes').getAttribute('aria-describedby')!)?.textContent).toBe('Falta una clave')
    } finally {
      top.mockRestore()
      height.mockRestore()
    }
  })

  it('the phone\'s area picker opens the chosen area and «Vista general» goes back', async () => {
    await montar(false, '/settings/trackers')
    const selector = document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!
    await escribir(selector, 'backup')
    expect(openAreas()).toEqual(['backup'])
    expect(window.location.pathname).toBe('/settings/backup')
    await escribir(selector, '')
    expect(openAreas()).toEqual([])
    expect(window.location.pathname).toBe('/settings')
  })

  it('an area with changes says so on the overview and in the side list', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    expect(document.getElementById('aj-fila-qbittorrent-cambios')?.textContent).toBe('Sin guardar')
    expect(fila('qbittorrent').getAttribute('aria-describedby')).toContain('aj-fila-qbittorrent-cambios')
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/qbittorrent"] .aj-lateral__cambio')).not.toBeNull()
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/tmdb"] .aj-lateral__cambio')).toBeNull()
  })

  it('marks Subida as unsaved when only the personal signature toggle changes', async () => {
    await montar()
    await pulsar(campo('Incluye mi firma personal', 'subida'))
    expect(document.getElementById('aj-fila-subida-cambios')?.textContent).toBe('Sin guardar')
    expect(document.querySelector('a.aj-lateral__enlace[href="/settings/subida"] .aj-lateral__cambio')).not.toBeNull()
  })

  it('the address opens its area, and Back or «Vista general» return to the overview', async () => {
    await montar(false, '/settings/qbittorrent')
    expect(openAreas()).toEqual(['qbittorrent'])
    await pulsar(document.querySelector('nav[aria-label="Estás en"] a')!)
    expect(openAreas()).toEqual([])
    expect(window.location.pathname).toBe('/settings')
    await openArea('widget')
    expect(window.location.pathname).toBe('/settings/widget')
    // The browser's Back: each area opened is its own history entry, so it returns to the overview, then the area before.
    const back = () => act(async () => {
      const arrived = new Promise(r => window.addEventListener('popstate', r, { once: true }))
      window.history.back()
      await arrived
    })
    await back()
    expect(window.location.pathname).toBe('/settings')
    expect(openAreas()).toEqual([])
    await back()
    expect(window.location.pathname).toBe('/settings/qbittorrent')
    expect(openAreas()).toEqual(['qbittorrent'])
  })

  it('an unknown area in the address opens the overview', async () => {
    await montar(false, '/settings/no-existe')
    expect(openAreas()).toEqual([])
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

  it.each([['otros', 'subida'], ['avanzado', 'biblioteca'], ['sesiones', 'cuenta'], ['proveedores-imagenes', 'proveedores-imagenes'],
    ['emuwarez', 'trackers'], ['otros-trackers', 'trackers']])(
    'the old section «%s» opens the area «%s»', async (requested, area) => {
      sessionStorage.setItem('emuwarez_ajustes_seccion', requested)
      await montar()
      expect(openAreas()).toEqual([area])
      expect(window.location.pathname).toBe(`/settings/${area}`)
    })

  it.each(['emuwarez', 'otros-trackers'])('the old address «/settings/%s» opens Trackers', async old => {
    await montar(false, `/settings/${old}`)
    expect(openAreas()).toEqual(['trackers'])
  })

  it('a tracker\'s own address, as a link opened in another tab, unfolds its row', async () => {
    await montar(false, '/settings/tracker-nobs')
    await esperar()
    expect(openAreas()).toEqual(['trackers'])
    expect(document.querySelector('[aria-controls="aj-tracker-nobs"]')!.getAttribute('aria-expanded')).toBe('true')
    expect(document.querySelector('[aria-controls="aj-tracker-emu"]')!.getAttribute('aria-expanded')).toBe('false')
  })

  it('a key of a tracker that can\'t be uploaded to yet is not «Sin clave» in the header', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null,
      other_trackers: AJUSTES.other_trackers.map(o => ({ ...o, ids_checked: false })),
    }))
    await montar()
    expect(within('trackers').querySelector('.aj-cab .aj-estado')).toBeNull()
  })

  it.each([['emuwarez', ['emu']], ['tracker-nobs', ['nobs']], ['otros-trackers', []], ['tracker-gone', []]])(
    'asked for «%s», Trackers opens with that tracker\'s row unfolded', async (requested, rows) => {
      Element.prototype.scrollIntoView = vi.fn()
      sessionStorage.setItem('emuwarez_ajustes_seccion', requested as string)
      await montar()
      await act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
      expect(openAreas()).toEqual(['trackers'])
      const unfolded = [...document.querySelectorAll<HTMLElement>('.aj-tracker')].filter(li => !li.querySelector<HTMLElement>('.aj-tracker__cuerpo')!.hidden)
      expect(unfolded.map(li => li.dataset.tracker)).toEqual(rows)
    })
})

describe('Configuración: search and save bar', () => {
  // The search box on screen: the overview's, or the side list's inside an area.
  const buscar = (q: string) => escribir(searchBox(), q)
  const hits = () => document.querySelector<HTMLElement>('.aj-resultados')
  const areasFound = () => [...(hits()?.querySelectorAll(':scope > ul > li > a.aj-fila-area .aj-fila-area__nombre') ?? [])].map(n => n.textContent)
  const fieldsFound = (area: string) => [...(hits()?.querySelectorAll(`ul[aria-label="En ${area}"] .aj-resultado__texto`) ?? [])].map(n => n.textContent)
  const enter = () => act(async () => {
    searchBox().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  })
  const frames = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
  const cambios = () => document.querySelector('[role="status"].aj-guardado__cuenta')?.textContent

  it('the search finds areas by their name and fields by their label, under their area, and says so when nothing matches', async () => {
    await montar()
    await buscar('qbit')
    expect(areasFound()).toContain('qBittorrent')
    // a field label, without accents or capitals
    await buscar('REGION')
    expect(areasFound()).toEqual(['TMDb'])
    expect(fieldsFound('TMDb')).toEqual(['Región'])
    // a tracker by its name alone, not glued to its state
    await buscar('milnueve')
    expect(fieldsFound('Trackers')).toContain('Milnueve')
    await buscar('zzz')
    expect(texto()).toContain('Ningún ajuste coincide con «zzz».')
    await buscar('')
    expect(hits()).toBeNull()
    expect(document.querySelector('.aj-resumen__grupos')).not.toBeNull()
  })

  it('the search also reads help texts, buttons and synonyms: «clave», «token» and «imgbox» find their areas', async () => {
    await montar()
    await buscar('clave')
    expect(areasFound()).toEqual(expect.arrayContaining(['Trackers', 'TMDb', 'Proveedores de imágenes', 'Widget para Homepage']))
    await buscar('token')
    expect(areasFound()).toEqual(expect.arrayContaining(['Trackers', 'TMDb', 'Widget para Homepage']))
    await buscar('imgbox')
    expect(areasFound()).toEqual(['Proveedores de imágenes'])
    await buscar('codex')
    expect(areasFound()).toContain('Integración MCP')
    // the area's description: «…se leen su catálogo y sus peticiones»
    await buscar('catalogo')
    expect(areasFound()).toContain('Trackers')
  })

  it('Diagnóstico and Backup are found by their parts even when not mounted', async () => {
    await montar()
    await buscar('vacuum')
    expect(areasFound()).toEqual(['Diagnóstico'])
    expect(fieldsFound('Diagnóstico')).toEqual(['Base de datos'])
    await buscar('restaurar')
    expect(fieldsFound('Backup')).toContain('Restaurar backup')
    await enter()
    expect(openAreas()).toEqual(['backup'])
  })

  it('Enter opens the most specific hit: the field, with the focus on its control and highlighted', async () => {
    await montar()
    await buscar('region')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['tmdb'])
    // Región is a select: the focus lands on it, not on the area's first field
    const region = [...document.querySelectorAll('[data-area="tmdb"] label')].find(l => l.textContent?.trim().startsWith('Región'))!
      .closest('.form-group')!.querySelector('select')
    expect(region).not.toBeNull()
    expect(document.activeElement).toBe(region)
  })

  it('Enter on a field focuses and highlights it', async () => {
    await montar()
    await buscar('Tag')
    expect(hits()?.querySelector('.aj-resultado--principal')?.textContent).toContain('Tag')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['qbittorrent'])
    expect(document.activeElement).toBe(campo('Tag'))
    expect(campo('Tag').closest('.form-group')!.classList.contains('aj-coincide')).toBe(true)
    // the search is cleared once it has taken you there
    expect(hits()).toBeNull()
  })

  it('a search for a field inside a collapsed tracker row opens that row and focuses its key', async () => {
    await montar()
    const cabecera = () => document.querySelector<HTMLButtonElement>('[aria-controls="aj-tracker-mnv"]')!
    const cuerpo = () => cabecera().closest('.aj-tracker')!.querySelector('.aj-tracker__cuerpo')!
    expect(cuerpo().hasAttribute('hidden')).toBe(true)
    await buscar('API key de Milnueve')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['trackers'])
    expect(cuerpo().hasAttribute('hidden')).toBe(false)
    expect(cabecera().getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).toBe(porPlaceholder('API key de Milnueve'))
  })

  it('a search for the group marks opens a tracker that can change them, not eMuwarez', async () => {
    await montar()
    await buscar('marcas de los grupos')
    expect(fieldsFound('Trackers')).toContain('Marcas de los grupos en Milnueve')
    expect(fieldsFound('Trackers').some(f => f?.includes('eMuwarez'))).toBe(false)
    await enter()
    await frames()
    const row = document.activeElement!.closest<HTMLElement>('.aj-tracker')!
    expect(row.dataset.tracker).not.toBe('emu')
    expect(row.querySelector('.aj-tracker__cuerpo')!.hasAttribute('hidden')).toBe(false)
  })

  it('searching does not unmount the areas: what was typed in a hidden one stays', async () => {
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

  it('a template the server trims on save leaves no change pending: the form takes the saved value', async () => {
    // The backend strips text settings, so «Firma\n» comes back as «Firma».
    const guardar = vi.mocked(updateSettings).getMockImplementation()!
    vi.mocked(updateSettings).mockImplementation(async p => ({
      ...(await guardar(p)), descripcion_plantilla: typeof p.descripcion_plantilla === 'string' ? p.descripcion_plantilla.trim() : null,
    }))
    await montar()
    const plantilla = document.querySelector<HTMLTextAreaElement>('textarea.asist-descripcion')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(plantilla, 'Firma\n')
      plantilla.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(cambios()).toBe('1 campo ha cambiado')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].descripcion_plantilla).toBe('Firma\n')
    expect(cambios()).toBeUndefined()
    expect(hasUnsavedChanges()).toBe(false)
    expect(plantilla.value).toBe('Firma')
  })

  it('a toggle changed while the save is on its way keeps the new value and stays a pending change', async () => {
    // The page locks its areas while saving; the form itself must still not drop a later edit for the saved value.
    await montar()
    await openArea('subida')
    const logo = campo('Subir el logo del contenido', 'subida')
    expect(logo.checked).toBe(true)
    await pulsar(logo)
    expect(cambios()).toBe('1 campo ha cambiado')
    let answer: () => void = () => {}
    const real = vi.mocked(updateSettings).getMockImplementation()!
    vi.mocked(updateSettings).mockImplementationOnce(p => new Promise(resolve => { answer = () => resolve(real(p)) }))
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].emu_add_logo).toBe(false)
    await pulsar(logo)
    expect(logo.checked).toBe(true)
    await act(async () => { answer() })
    await esperar()
    expect(logo.checked).toBe(true)
    expect(cambios()).toBe('1 campo ha cambiado')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[1][0].emu_add_logo).toBe(true)
    expect(cambios()).toBeUndefined()
  })

  it('one bar saves both the form changes and the notification changes', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(document.querySelector('input[aria-label="Subida terminada en Discord"]')!)
    expect(document.querySelectorAll('.aj-guardado')).toHaveLength(1)
    expect(cambios()).toBe('1 campo y las notificaciones han cambiado')
    expect(document.getElementById('aj-fila-notificaciones-cambios')).not.toBeNull()
    await pulsar(boton('Guardar'))
    const sent = vi.mocked(updateSettings).mock.calls.map(c => c[0])
    expect(sent).toHaveLength(2)
    expect(sent.find(p => 'notify_discord_events' in p)?.notify_discord_events).toEqual(['upload_done'])
    expect(sent.find(p => 'qbit_tag' in p)?.qbit_tag).toBe('Nuevo')
    expect(cambios()).toBeUndefined()
  })

  it('does not send stale folder choices with an unrelated save', async () => {
    vi.mocked(fetchSettings).mockResolvedValueOnce({ ...structuredClone(AJUSTES), library_additional_roots: ['/old'] })
    await montar()
    const field = document.querySelector<HTMLTextAreaElement>('textarea[placeholder="/archivo"]')!
    expect(field.value).toBe('/old')
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload).not.toHaveProperty('library_additional_roots')
    expect(payload).not.toHaveProperty('uploadrr_allowed_roots')
    expect(field.value).toBe('')
  })

  it('keeps edits to library folders made while saving', async () => {
    await montar()
    const field = document.querySelector<HTMLTextAreaElement>('textarea[placeholder="/archivo"]')!
    let finish!: (s: SettingsData) => void
    vi.mocked(updateSettings).mockReturnValueOnce(new Promise<SettingsData>(resolve => { finish = resolve }))
    await escribir(field, '/series')
    await pulsar(boton('Guardar'))
    await escribir(field, '/archivo')
    await act(async () => { finish({ ...structuredClone(AJUSTES), library_additional_roots: ['/series'] }) })
    await esperar()
    expect(field.value).toBe('/archivo')
    expect(cambios()).toBe('1 campo ha cambiado')
  })

  it('saves and clears extra library folders independently of uploads', async () => {
    await montar()
    const extra = () => document.querySelector<HTMLTextAreaElement>('textarea[placeholder="/archivo"]')!
    await escribir(extra(), '/archivo, familiar\n/series')
    expect(cambios()).toBe('1 campo ha cambiado')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toMatchObject({
      library_additional_roots: ['/archivo, familiar', '/series'],
    })
    expect(extra().value).toBe('/archivo, familiar\n/series')
    await escribir(extra(), '')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[1][0].library_additional_roots).toEqual([])
  })

  it('Rutas permitidas (formerly Avanzado) lives in Biblioteca and is saved with the rest', async () => {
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

  it('«Descartar» also undoes the notifications\' changes, alone or with the rest', async () => {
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

  it('field labels are tied to their control, and the «?» sticks to the last word', async () => {
    await montar()
    for (const texto of ['URL del WebUI', 'URL pública del WebUI', 'Tag', 'Rutas permitidas']) {
      const etiqueta = [...document.querySelectorAll('label')].find(l => l.textContent?.trim().startsWith(texto))!
      expect(document.getElementById(etiqueta.htmlFor)).toBe(campo(texto))
    }
    const user = [...document.querySelectorAll('label')].find(l => l.textContent?.startsWith('Mi usuario de eMuwarez'))!
    expect(user.querySelector('.aj-pegado')?.textContent).toBe('eMuwarez?')
  })

  it('every row of a config area has its one-line description', async () => {
    await montar()
    const withoutDescription = [...document.querySelectorAll<HTMLElement>('[data-area] .aj-campo--fila')]
      .filter(f => !f.querySelector('.aj-campo__texto .form-hint'))
      .map(f => `${f.closest('[data-area]')?.getAttribute('data-area')}: ${f.querySelector('.aj-campo__etiqueta')?.textContent}`)
    expect(withoutDescription).toEqual([])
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

  it('sin clave guardada, el campo no lleva la nota de mantener la actual', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), emu_api_key_configured: false, emu_api_key_masked: null }))
    await montar()
    const emu = porPlaceholder('API key de eMuwarez')
    expect(emu.labels?.[0]?.textContent).toBe('API key de eMuwarez')
    expect(emu.getAttribute('aria-describedby') ?? '').not.toContain('-nota')
    const tmdb = porPlaceholder('API key de TMDb')
    expect(tmdb.labels?.[0]?.textContent).toContain('Nueva API key')
    const note = document.getElementById(tmdb.getAttribute('aria-describedby')!.split(' ').find(id => id.endsWith('-nota'))!)
    expect(note?.textContent).toBe('dejar vacío para mantener la actual')
  })
})


describe('Configuración: widget para Homepage', () => {
  // Optional (no upload needs it): neutral, never red.
  const flag = () => document.querySelector('[data-seccion="widget"] .aj-cab .aj-estado--neutro')?.textContent

  it('genera la clave, la enseña entera y no la vuelve a mostrar al recargar', async () => {
    vi.mocked(generateWidgetKey).mockResolvedValue({ clave: 'emuw_clave-de-prueba' })
    await montar()
    expect(flag()).toBe('Sin clave')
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
    await openArea('widget')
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
    expect(flag()).toBe('Sin clave')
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

describe('Configuración: notifications', () => {
  const cambios = () => document.querySelector('[role="status"].aj-guardado__cuenta')?.textContent
  async function notifications(estricto = false) {
    await montar(estricto)
    await openArea('notificaciones')
    expect(openAreas()).toEqual(['notificaciones'])
  }

  it('enseña el webhook enmascarado y guardar no lo envía si no se toca', async () => {
    await notifications()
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

  it('what is typed while the save is on its way stays, and stays a pending change', async () => {
    await notifications()
    const chatId = campo('Chat ID', 'notificaciones')
    await escribir(chatId, '-1002')
    let answer: (s: SettingsData) => void = () => {}
    vi.mocked(updateSettings).mockImplementationOnce(p => new Promise(r => { answer = () => r({ ...structuredClone(AJUSTES), ...p } as unknown as SettingsData) }))
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toHaveProperty('notify_telegram_chat_id', '-1002')
    await escribir(chatId, '-1003')
    await act(async () => { answer(AJUSTES) })
    await esperar()
    expect(chatId.value).toBe('-1003')
    expect(cambios()).toBe('Las notificaciones han cambiado')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[1][0]).toHaveProperty('notify_telegram_chat_id', '-1003')
    expect(cambios()).toBeUndefined()
  })

  it('reads the settings the page already loaded instead of asking for them again', async () => {
    await notifications()
    expect(fetchSettings).toHaveBeenCalledTimes(1)
  })

  it('un webhook nuevo viaja recortado y la prueba usa lo escrito', async () => {
    vi.mocked(testDiscordNotification).mockResolvedValue({ ok: true, service: 'discord', status: 'ok', message: 'ok' })
    await notifications()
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
    await notifications()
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
    await notifications()
    const selector = document.getElementById('aviso-lote') as HTMLSelectElement
    expect(selector.value).toBe('por_lote')
    await escribir(selector, 'por_subida')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.notify_lote_modo).toBe('por_subida')
    expect(payload.notify_ui_events).toEqual(['upload_done'])
    expect(payload.notify_discord_events).toEqual([])
  })

  it('los avisos de peticiones: el resumen diario y la dirección de la app se guardan', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => structuredClone(AJUSTES))
    await notifications()
    const modo = document.getElementById('aviso-peticiones') as HTMLSelectElement
    expect(modo.value).toBe('al_momento')
    expect([...modo.options].map(o => o.textContent)).toEqual(['Una por petición, al momento', 'Un resumen al día'])
    const direccion = document.getElementById('aviso-direccion-app') as HTMLInputElement
    expect(direccion.value).toBe('')
    expect(direccion.placeholder).toBe(window.location.origin)

    await escribir(modo, 'resumen')
    expect(texto()).toContain('El resumen sale por los canales que tengan marcado')
    // «Usar la de esta pestaña» fills it with the address the app is open at, and then hides.
    await pulsar(boton('Usar la de esta pestaña'))
    expect(direccion.value).toBe(window.location.origin)
    expect(document.body.textContent).not.toContain('Usar la de esta pestaña')
    expect(cambios()).toBe('Las notificaciones han cambiado')
    await pulsar(boton('Guardar'))
    const payload = vi.mocked(updateSettings).mock.calls[0][0]
    expect(payload.notify_peticiones_modo).toBe('resumen')
    expect(payload.notify_app_url).toBe(window.location.origin)
  })

  it('marcar un evento cambia lo que se envía', async () => {
    await notifications()
    await pulsar(document.querySelector('input[aria-label="Subida terminada en Discord"]')!)
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.calls[0][0].notify_discord_events).toEqual(['upload_done'])
  })

  it('the matrix: each checkbox fills a labelled cell, channel logos are hidden from screen readers', async () => {
    await notifications()
    const matrix = document.querySelector<HTMLElement>('[data-area="notificaciones"] table')!
    expect(matrix).not.toBeNull()
    const casillas = [...matrix.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')]
    expect(casillas.map(c => c.getAttribute('aria-label'))).toEqual([
      'Subida terminada en Campana', 'Subida terminada en Discord', 'Subida terminada en Telegram',
    ])
    for (const c of casillas) expect(c.closest('label.aj-matriz__celda')).not.toBeNull()
    const headers = [...matrix.querySelectorAll('thead th .aj-matriz__canal')]
    expect(headers.length).toBe(3)
    for (const th of headers) {
      const icon = th.querySelector('svg, img')
      expect(icon?.closest('[aria-hidden]') ?? (icon?.getAttribute('aria-hidden') ? icon : null)).not.toBeNull()
    }
  })

  it('one line over the matrix names the channels that are off (the narrowest phones show it instead of each column\'s note)', async () => {
    await notifications()
    const area = within('notificaciones')
    const line = () => area.querySelector('.aj-matriz__apagados')?.textContent
    // Telegram is off in the fixture.
    expect(line()).toBe('Telegram: desactivado')
    expect([...area.querySelectorAll('.aj-matriz__nota')].length).toBe(1)
    await pulsar(area.querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    expect(line()).toBe('Discord y Telegram: desactivados')
    await pulsar(area.querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    await pulsar(area.querySelector('#aj-notif-telegram')!.closest('.aj-grupo')!.querySelector<HTMLInputElement>('input[role="switch"]')!)
    // Every channel on: no line.
    expect(area.querySelector('.aj-matriz__apagados')).toBeNull()
  })

  it('«Qué avisa cada canal» comes before the Discord and Telegram set-up', async () => {
    await notifications()
    const titles = [...document.querySelectorAll('[data-area="notificaciones"] .aj-grupo__titulo, [data-area="notificaciones"] h3, [data-area="notificaciones"] h4')]
      .map(h => h.textContent?.trim() ?? '')
    const matrix = titles.findIndex(x => x.startsWith('Qué avisa cada canal'))
    const discord = titles.findIndex(x => x.startsWith('Discord'))
    const telegram = titles.findIndex(x => x.startsWith('Telegram'))
    expect(matrix).toBeGreaterThanOrEqual(0)
    expect(discord).toBeGreaterThan(matrix)
    expect(telegram).toBeGreaterThan(matrix)
  })
})

describe('Configuración: diagnostics', () => {
  async function diagnostico() {
    await montar()
    await openArea('diagnostico')
    expect(openAreas()).toEqual(['diagnostico'])
  }

  it('shows its title, its description, the version and the database facts', async () => {
    await diagnostico()
    const area = within('diagnostico') as HTMLElement
    expect(area.querySelector('h2')?.textContent).toBe('Diagnóstico')
    expect(texto()).toContain('0.14.0')
    expect(texto()).toContain('/config/app.db')
    expect(texto()).toContain('Estás en la última versión publicada')
  })

  it('a version answer that arrives after leaving Diagnóstico shows nothing on the area open now', async () => {
    let answer: (v: Awaited<ReturnType<typeof getVersionInfo>>) => void = () => {}
    vi.mocked(getVersionInfo).mockImplementation(() => new Promise(resolve => { answer = resolve }))
    await diagnostico()
    await openArea('tmdb')
    await act(async () => { answer({ version: '0.14.0', estado: 'al_dia', ultima: {} } as Awaited<ReturnType<typeof getVersionInfo>>) })
    await esperar()
    expect(texto()).not.toContain('Estás en la última versión publicada')
  })

  it('an «up to date» answer that arrives after leaving Diagnóstico still drops the older «new version» notice', async () => {
    const novedad = { version: '0.14.0', estado: 'hay_novedad', ultima: { version: '0.15.0' } } as Awaited<ReturnType<typeof getVersionInfo>>
    vi.mocked(getVersionInfo).mockResolvedValue(novedad)
    await diagnostico()
    const aviso = () => document.querySelector('.aj-mensaje')?.textContent ?? ''
    expect(aviso()).toContain('Hay una versión más nueva')
    let answer: (v: Awaited<ReturnType<typeof getVersionInfo>>) => void = () => {}
    vi.mocked(getVersionInfo).mockImplementation(() => new Promise(resolve => { answer = resolve }))
    await pulsar(boton('Comprobar ahora', 'diagnostico'))
    await openArea('tmdb')
    await act(async () => { answer({ version: '0.14.0', estado: 'al_dia', ultima: {} } as Awaited<ReturnType<typeof getVersionInfo>>) })
    await esperar()
    expect(texto()).not.toContain('Estás en la última versión publicada')
    await openArea('diagnostico')
    expect(aviso()).not.toContain('Hay una versión más nueva')
  })

  it('when the maintenance status cannot be read, its parts say so instead of loading for ever, and retry', async () => {
    vi.mocked(getMaintenanceStatus).mockRejectedValueOnce(new Error('sin red'))
    await diagnostico()
    const area = within('diagnostico') as HTMLElement
    expect(area.textContent).not.toContain('Cargando…')
    expect(area.querySelectorAll('.aj-err-13')).toHaveLength(2)
    expect(area.textContent).toContain('No se pudo leer el estado.')
    await pulsar(boton('Reintentar', 'diagnostico'))
    expect(area.textContent).toContain('/config/app.db')
    expect(area.textContent).not.toContain('No se pudo leer el estado.')
  })

  it('el aviso permanente de versión se queda en Diagnóstico: no sigue en Backup y vuelve al regresar', async () => {
    vi.mocked(getVersionInfo).mockResolvedValue({ version: '0.14.0', estado: 'hay_novedad', ultima: { version: '0.15.0' } } as Awaited<ReturnType<typeof getVersionInfo>>)
    await diagnostico()
    const aviso = () => document.querySelector('.aj-mensaje')?.textContent ?? ''
    expect(aviso()).toContain('Hay una versión más nueva: v0.15.0')
    await openArea('backup')
    expect(aviso()).not.toContain('Hay una versión más nueva')
    await openArea('diagnostico')
    expect(aviso()).toContain('Hay una versión más nueva')
    // Nor on the overview, however it is reached: the main menu's «Configuración», or Back.
    await act(async () => { returnToSectionStart('settings') })
    expect(aviso()).not.toContain('Hay una versión más nueva')
    await act(async () => {
      const arrived = new Promise(r => window.addEventListener('popstate', r, { once: true }))
      window.history.back()
      await arrived
    })
    expect(openAreas()).toEqual(['diagnostico'])
    expect(aviso()).toContain('Hay una versión más nueva')
    await act(async () => {
      const arrived = new Promise(r => window.addEventListener('popstate', r, { once: true }))
      window.history.forward()
      await arrived
    })
    expect(openAreas()).toEqual([])
    expect(aviso()).not.toContain('Hay una versión más nueva')
  })

  it('VACUUM real exige escribir MANTENIMIENTO_DB; la previsualización no', async () => {
    vi.mocked(previewVacuum).mockResolvedValue({ ok: true, message: 'Se liberarían 2 MB' })
    const going = { id: 'v', running: true, result: null, error: null, finished_at: null }
    vi.mocked(runVacuum).mockImplementation(async () => {
      vi.mocked(getMaintenanceRuns).mockResolvedValue({
        backup: null, integrity_check: null, vacuum: { ...going, running: false, result: { ok: true, message: 'Hecho' } },
      })
      return { status: 'started', run: going }
    })
    await diagnostico()
    const before = vi.mocked(getMaintenanceStatus).mock.calls.length
    await pulsar(boton('Ejecutar VACUUM'))
    expect(runVacuum).not.toHaveBeenCalled()
    expect(texto()).toContain('Escribe MANTENIMIENTO_DB para confirmar')

    await pulsar(boton('Previsualizar VACUUM'))
    expect(texto()).toContain('✓ Se liberarían 2 MB')
    expect(runVacuum).not.toHaveBeenCalled()

    const confirmacion = document.body.querySelector<HTMLInputElement>('input[aria-label="Confirmación de VACUUM"]')!
    await escribir(confirmacion, 'MANTENIMIENTO_DB')
    await pulsar(boton('Ejecutar VACUUM'))
    expect(runVacuum).toHaveBeenCalledExactlyOnceWith('MANTENIMIENTO_DB')
    expect(texto()).toContain('✓ Hecho')
    // al terminar recarga el estado de mantenimiento
    expect(vi.mocked(getMaintenanceStatus).mock.calls.length).toBeGreaterThan(before)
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
    await openArea('backup')
    expect(openAreas()).toEqual(['backup'])
  }

  it('lista los backups existentes', async () => {
    await backup()
    expect((within('backup') as HTMLElement).querySelector('h2')?.textContent).toBe('Backup')
    expect(texto()).toContain('Backups existentes (1)')
    expect(texto()).toContain('copia-1.tar.gz')
    // Tamaño y fecha con los formatos de toda la app; la tabla va en una caja que se desplaza en el móvil.
    expect(texto()).toContain('2,0 KB')
    expect(texto()).toContain(formatDate(COPIA.created_at))
    expect(document.querySelector('.aj-desborde-x > table')).not.toBeNull()
  })

  const going = { id: 'b', running: true, result: null, error: null, finished_at: null }
  const backupLine = () => boton('Crear backup ahora').parentElement!.querySelector('[role="status"]')!.textContent

  it('a new backup shows its result under the button and joins the list', async () => {
    vi.mocked(createBackup).mockImplementation(async () => {
      const result = { ok: true, archive_name: 'copia-2.tar.gz', size_bytes: 2048 }
      vi.mocked(getMaintenanceRuns).mockResolvedValue({
        backup: { ...going, running: false, result }, integrity_check: null, vacuum: null,
      })
      vi.mocked(listBackups).mockResolvedValue({ ok: true, backups: [COPIA, { ...COPIA, name: 'copia-2.tar.gz', path: '/b/copia-2.tar.gz' }], count: 2, backup_dir: '/b' })
      return { status: 'started', run: going }
    })
    await backup()
    await pulsar(boton('Crear backup ahora'))
    expect(backupLine()).toBe(`✓ Backup creado: copia-2.tar.gz (${formatBytes(2048)})`)
    expect(within('backup').querySelector('table')!.textContent).toContain('copia-2.tar.gz')
  })

  it('a backup already running when the page opens keeps its button busy, without a second one', async () => {
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ backup: going, integrity_check: null, vacuum: null })
    await backup()
    const button = boton('Creando…')
    expect(button.getAttribute('aria-disabled')).toBe('true')
    await pulsar(button)
    expect(createBackup).not.toHaveBeenCalled()
  })

  it('a backup that failed says why', async () => {
    vi.mocked(getMaintenanceRuns).mockResolvedValue({
      backup: { ...going, running: false, error: 'Disco lleno' }, integrity_check: null, vacuum: null,
    })
    await backup()
    expect(backupLine()).toBe('✗ Disco lleno')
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

  async function restore() {
    await escribir(document.body.querySelector<HTMLSelectElement>('[data-area="backup"] select')!, 'copia-1.tar.gz')
    await escribir(porPlaceholder('Confirmación: RESTAURAR_CONFIG'), 'RESTAURAR_CONFIG')
    await pulsar(boton('Restaurar', 'backup'))
  }
  const discordToggle = () => within('notificaciones').querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector('input')!

  it('a real restore reads the settings again, so a later save never writes the older copy back over it', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, message: 'Restaurado' })
    await backup()
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_tag: 'Restaurada', notify_discord_enabled: false }))
    await pulsar(boton('Previsualizar', 'backup'))
    await escribir(document.body.querySelector<HTMLSelectElement>('[data-area="backup"] select')!, 'copia-1.tar.gz')
    await pulsar(boton('Previsualizar', 'backup'))
    // A preview changes nothing: nothing is read again.
    expect(fetchSettings).toHaveBeenCalledTimes(1)
    await restore()
    await esperar()
    expect(campo('Tag', 'qbittorrent').value).toBe('Restaurada')
    expect(discordToggle().checked).toBe(false)
    expect(hasUnsavedChanges()).toBe(false)

    await escribir(campo('Mi usuario de eMuwarez', 'trackers'), 'otro')
    await pulsar(boton('Guardar'))
    expect(vi.mocked(updateSettings).mock.lastCall![0]).toMatchObject({ qbit_tag: 'Restaurada', emu_username: 'otro' })
    expect(vi.mocked(updateSettings).mock.lastCall![0]).not.toHaveProperty('notify_discord_enabled')
  })

  it('a restore that closed every session keeps its answer in view and offers the login, without reading anything again', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({
      ok: true, sesiones_cerradas: true,
      message: 'Restauración completada. Lo que había antes está en antes-1.tar.gz: restáurala para deshacerlo',
    })
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    setToken('viejo')
    await backup()
    const lecturas = [vi.mocked(fetchSettings).mock.calls.length, vi.mocked(listBackups).mock.calls.length,
      vi.mocked(getMaintenanceStatus).mock.calls.length]
    await restore()
    await esperar()
    // Every request would now get a 401 and leave for the login page at once, taking the undo copy's name with it.
    expect([vi.mocked(fetchSettings).mock.calls.length, vi.mocked(listBackups).mock.calls.length,
      vi.mocked(getMaintenanceStatus).mock.calls.length]).toEqual(lecturas)
    const aviso = [...within('backup').querySelectorAll('[role="status"]')].pop()!
    expect(aviso.textContent).toContain('antes-1.tar.gz')
    expect(aviso.textContent).toContain('Esta sesión se ha cerrado con la restauración.')
    expect(boton('Restaurar', 'backup').disabled).toBe(true)
    expect(salir).not.toHaveBeenCalled()

    await pulsar(boton('Iniciar sesión', 'backup'))
    expect(salir).toHaveBeenCalledTimes(1)
    expect(getToken()).toBeNull()
    setUnauthorizedHandler(null)
  })

  it('a restore that failed once the copy was in place also keeps the undo copy in view', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({
      ok: false, sesiones_cerradas: true,
      error: 'La restauración no se completó (disco lleno). Lo que había antes está en antes-2.tar.gz: restáurala para deshacerlo',
    })
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    setToken('viejo')
    await backup()
    await restore()
    await esperar()
    const aviso = [...within('backup').querySelectorAll('[role="status"]')].pop()!
    expect(aviso.textContent).toContain('antes-2.tar.gz')
    expect(salir).not.toHaveBeenCalled()
    await pulsar(boton('Iniciar sesión', 'backup'))
    expect(salir).toHaveBeenCalledTimes(1)
    setUnauthorizedHandler(null)
  })

  it('leaving the page with a closed session on screen goes to the login instead of staying stuck', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, sesiones_cerradas: true, message: 'Restauración completada' })
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    setToken('viejo')
    await backup()
    await restore()
    await esperar()
    expect(salir).not.toHaveBeenCalled()
    await act(async () => { raiz.unmount() })
    expect(salir).toHaveBeenCalledTimes(1)
    expect(getToken()).toBeNull()
    setUnauthorizedHandler(null)
    raiz = createRoot(contenedor)  // afterEach unmounts it again
  })

  it('a restore that closed nothing lets a 401 held meanwhile leave', async () => {
    let responder: (r: { ok: boolean; error: string }) => void = () => {}
    vi.mocked(restoreBackup).mockImplementation(() => new Promise(r => { responder = r }))
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    setToken('viejo')
    await backup()
    await restore()
    const fetchReal = globalThis.fetch
    globalThis.fetch = async () => new Response('{}', { status: 401 })
    try {
      await expect(api.get('/system/stats')).rejects.toThrow()
    } finally {
      globalThis.fetch = fetchReal
    }
    expect(salir).not.toHaveBeenCalled()  // held while the restore is in flight
    await act(async () => { responder({ ok: false, error: 'No se ha restaurado nada' }) })
    await esperar()
    expect(salir).toHaveBeenCalledTimes(1)
    setUnauthorizedHandler(null)
  })

  it('after a restore nothing saves until the restored settings have been read', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, message: 'Restaurado' })
    await backup()
    let answer: (s: typeof AJUSTES) => void = () => {}
    vi.mocked(fetchSettings).mockImplementation(() => new Promise(resolve => { answer = resolve }))
    await restore()
    await esperar()
    // The read is still pending: the form's areas are out of reach, since its answer replaces every field.
    const trackersArea = document.querySelector('[data-area="trackers"]')!
    expect(trackersArea.hasAttribute('inert')).toBe(true)
    expect(trackersArea.getAttribute('aria-busy')).toBe('true')
    expect(document.querySelector('[data-area="backup"]')!.hasAttribute('inert')).toBe(false)
    // jsdom doesn't enforce inert: an edit that still got in would be saved over the older copy, so «Guardar» refuses.
    await escribir(campo('Mi usuario de eMuwarez', 'trackers'), 'otro')
    const saveButton = boton('Guardar')
    expect(saveButton.disabled).toBe(true)
    await pulsar(saveButton)
    expect(updateSettings).not.toHaveBeenCalled()

    await act(async () => { answer({ ...structuredClone(AJUSTES), qbit_tag: 'Restaurada' }) })
    await esperar()
    expect(campo('Tag', 'qbittorrent').value).toBe('Restaurada')
    expect(trackersArea.hasAttribute('inert')).toBe(false)
    expect(trackersArea.hasAttribute('aria-busy')).toBe(false)
  })

  it('the form is out of reach while a real restore is sent, and is read again even when the restore fails', async () => {
    let fail: (e: Error) => void = () => {}
    vi.mocked(restoreBackup).mockImplementation(() => new Promise((_, reject) => { fail = reject }))
    await montar()
    await openArea('diagnostico')
    await esperar()
    await openArea('backup')
    const reads = vi.mocked(fetchSettings).mock.calls.length
    await restore()
    const qbitArea = document.querySelector('[data-area="qbittorrent"]')!
    expect(qbitArea.hasAttribute('inert')).toBe(true)
    // Notifications and path mappings are remounted after it: they can't take a draft that would be dropped.
    const others = ['notificaciones', 'diagnostico'].map(id => document.querySelector(`[data-area="${id}"]`)).filter(el => el !== null)
    expect(others.length).toBe(2)
    for (const el of others) expect(el.hasAttribute('inert')).toBe(true)
    // The server may have written part of the copy before failing: the forms read the settings again anyway.
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), qbit_tag: 'Restaurada' }))
    await act(async () => { fail(new Error('extracción fallida')) })
    await esperar()
    expect(texto()).toContain('extracción fallida')
    expect(vi.mocked(fetchSettings).mock.calls.length).toBeGreaterThan(reads)
    expect(campo('Tag', 'qbittorrent').value).toBe('Restaurada')
    expect(qbitArea.hasAttribute('inert')).toBe(false)
    for (const el of others) expect(el.hasAttribute('inert')).toBe(false)
  })

  it('a path mappings draft in Diagnóstico also stops a real restore, and after one the editor reads the restored rules', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, message: 'Restaurado' })
    await montar()
    await openArea('diagnostico')
    await pulsar(boton('+ Añadir regla'))
    await openArea('backup')
    await restore()
    expect(restoreBackup).not.toHaveBeenCalled()
    expect(texto()).toContain('Guarda o descarta los cambios sin guardar antes de restaurar')

    await openArea('diagnostico')
    await pulsar(within('diagnostico').querySelector('button[aria-label="Quitar regla"]')!)
    const restored = { from: '/data/restaurada', to: '/mnt/restaurada' }
    vi.mocked(fetchSettings).mockImplementation(async () => ({ ...structuredClone(AJUSTES), path_mappings: [restored] }))
    await openArea('backup')
    await restore()
    expect(restoreBackup).toHaveBeenCalledTimes(1)
    await esperar()
    await openArea('diagnostico')
    await esperar()
    expect(porPlaceholder('Ruta de Radarr/Sonarr').value).toBe('/data/restaurada')
  })

  it('while the notifications save, the form is out of reach, and what it then saves is what was there at the click', async () => {
    await montar()
    await openArea('qbittorrent')
    await escribir(campo('Tag', 'qbittorrent'), 'Nuevo')
    await openArea('notificaciones')
    await pulsar(discordToggle())
    let answer: () => void = () => {}
    const real = vi.mocked(updateSettings).getMockImplementation()!
    vi.mocked(updateSettings).mockImplementationOnce(p => new Promise(resolve => { answer = () => resolve(real(p)) }))
    await pulsar(boton('Guardar'))
    const qbitArea = document.querySelector('[data-area="qbittorrent"]')!
    expect(qbitArea.hasAttribute('inert')).toBe(true)
    expect(qbitArea.getAttribute('aria-busy')).toBe('true')
    await act(async () => { answer() })
    await esperar()
    expect(vi.mocked(updateSettings).mock.calls).toHaveLength(2)
    expect(vi.mocked(updateSettings).mock.calls[1][0]).toMatchObject({ qbit_tag: 'Nuevo' })
    expect(qbitArea.hasAttribute('inert')).toBe(false)
  })

  it('a real restore waits until the unsaved changes are saved or discarded; a preview does not', async () => {
    vi.mocked(restoreBackup).mockResolvedValue({ ok: true, message: 'Restaurado' })
    await backup()
    await escribir(campo('Tag', 'qbittorrent'), 'Nuevo')
    await restore()
    expect(restoreBackup).not.toHaveBeenCalled()
    expect(texto()).toContain('Guarda o descarta los cambios sin guardar antes de restaurar')
    await pulsar(boton('Previsualizar', 'backup'))
    expect(restoreBackup).toHaveBeenLastCalledWith('copia-1.tar.gz', { dry_run: true, apply: false, confirmation: undefined })
    expect(campo('Tag', 'qbittorrent').value).toBe('Nuevo')
  })
})

describe('Configuración: no guardar sin haber cargado ni pisar lo editado durante el guardado', () => {
  it('si falla la carga no se puede guardar los valores por defecto encima de los ajustes reales', async () => {
    vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
    await montar()
    expect(texto()).toContain('sin conexión')
    expect(() => boton('Guardar')).toThrow()
    expect(updateSettings).not.toHaveBeenCalled()

    // «Reintentar» reads them again and, with the real settings, saving works. Notifications read their own
    // settings when the page has none, so that is one read more.
    await pulsar(boton('Reintentar'))
    expect(fetchSettings).toHaveBeenCalledTimes(3)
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
      // The settings load; the path mappings card's own read, the second one, fails.
      vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
      vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
      await montar()
      await openArea('diagnostico')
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
      await openArea('diagnostico')
      expect(texto()).toContain('No se pudieron cargar las reglas')
      expect(() => boton('+ Añadir regla')).toThrow()
    })

    it('mientras se guarda no se puede editar, así la respuesta no borra lo escrito entretanto', async () => {
      vi.mocked(fetchSettings).mockResolvedValueOnce(structuredClone(AJUSTES))
      vi.mocked(fetchSettings).mockResolvedValueOnce({ ...structuredClone(AJUSTES), path_mappings: [REGLA] })
      let terminar!: (s: SettingsData) => void
      vi.mocked(updateSettings).mockReturnValueOnce(new Promise<SettingsData>(r => { terminar = r }))
      await montar()
      await openArea('diagnostico')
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

describe('Configuración: focus, optional states and what an upload needs', () => {
  const frames = () => act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
  // The search box on screen: the overview's, or the side list's inside an area.
  const buscar = (q: string) => escribir(searchBox(), q)
  const enter = () => act(async () => {
    searchBox().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  })

  it('Discord and Telegram without their secret are optional: a neutral pill, never the red of what blocks an upload', async () => {
    vi.mocked(fetchSettings).mockImplementation(async () => ({
      ...structuredClone(AJUSTES), notify_discord_webhook_configured: false, notify_discord_webhook_masked: null,
    }))
    await montar(false, '/settings/notificaciones')
    const area = within('notificaciones')
    const pill = (id: string) => area.querySelector(`#${id} .aj-estado`)!
    for (const id of ['aj-notif-discord', 'aj-notif-telegram']) {
      expect(pill(id).textContent).toBe('Sin configurar')
      expect(pill(id).className).toContain('aj-estado--neutro')
    }
    expect(area.querySelector('.aj-estado--falta')).toBeNull()
  })

  it('on the narrow-screen picker the focus stays on it after a change, so the arrows reach every area', async () => {
    await montar(false, '/settings/trackers')
    await frames()  // the area opened by its address takes the focus first
    const selector = document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!
    selector.focus()
    for (const id of ['subida', 'tmdb', 'diagnostico', 'backup']) {
      await escribir(selector, id)
      await frames()
      expect(openAreas()).toEqual([id])
      expect(document.activeElement).toBe(selector)
    }
    // A row or a link still moves the focus to the area it opens.
    await openArea('tmdb')
    await frames()
    expect(document.activeElement).toBe(within('tmdb'))
  })

  it('areas changed in the picker faster than the screen paints keep the focus on it too', async () => {
    await montar(false, '/settings/trackers')
    await frames()
    const selector = document.querySelector<HTMLSelectElement>('.aj-lateral__selector select')!
    selector.focus()
    const queued = new Map<number, FrameRequestCallback>()
    let last = 0
    const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation(cb => { queued.set(++last, cb); return last })
    const cancel = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(id => { queued.delete(id) })
    try {
      await escribir(selector, 'subida')
      await escribir(selector, 'tmdb')
      await act(async () => { for (const cb of [...queued.values()]) cb(0) })
    } finally {
      raf.mockRestore()
      cancel.mockRestore()
    }
    expect(openAreas()).toEqual(['tmdb'])
    expect(document.activeElement).toBe(selector)
  })

  it('a side-list name cut by its ellipsis shows the whole name on hover; one that fits gets no tooltip', async () => {
    await montar(false, '/settings/tmdb')
    const enlace = document.querySelector<HTMLAnchorElement>('a.aj-lateral__enlace[href="/settings/proveedores-imagenes"]')!
    const name = enlace.querySelector<HTMLElement>('.aj-lateral__nombre')!
    const measure = (scroll: number, client: number) => {
      Object.defineProperty(name, 'scrollWidth', { configurable: true, value: scroll })
      Object.defineProperty(name, 'clientWidth', { configurable: true, value: client })
    }
    const hover = () => act(async () => {
      enlace.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: enlace }))
      enlace.dispatchEvent(new MouseEvent('mouseover', { bubbles: true, relatedTarget: document.body }))
    })
    measure(180, 120)
    await hover()
    expect(enlace.title).toBe('Proveedores de imágenes')
    measure(120, 120)
    await hover()
    expect(enlace.hasAttribute('title')).toBe(false)
  })

  it('an open area is a region named by its title', async () => {
    await montar(false, '/settings/tmdb')
    const region = within('tmdb') as HTMLElement
    expect(region.getAttribute('role')).toBe('region')
    expect(region.getAttribute('aria-label')).toBe('TMDb')
  })

  it('back on the overview, the row of the area you were in takes the focus; not when the focus went elsewhere', async () => {
    await montar(false, '/settings/qbittorrent')
    await pulsar(document.querySelector('nav[aria-label="Estás en"] a')!)
    await frames()
    expect(document.activeElement).toBe(document.querySelector('.aj-resumen__grupos a[href="/settings/qbittorrent"]'))

    await openArea('widget')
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
    expect(openAreas()).toEqual([])
    expect(document.activeElement).toBe(menu)
    menu.remove()
  })

  it('Enter on a group heading focuses the first control under it, and the hit is named without its state', async () => {
    await montar()
    await buscar('discord')
    const main = document.querySelector('.aj-resultado--principal .aj-resultado__texto')
    expect(main?.textContent).toBe('Discord')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['notificaciones'])
    const toggle = within('notificaciones').querySelector('#aj-notif-discord')!.closest('.aj-grupo')!.querySelector('input')
    expect(document.activeElement).toBe(toggle)
  })

  it('Enter on an area\'s own name opens it with the focus on its first control, never a destructive confirmation', async () => {
    await montar()
    // A field found by its help text («…en TMDb») does not win over the area named by the search.
    await buscar('tmdb')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['tmdb'])
    expect(document.activeElement).toBe(within('tmdb').querySelector('input[placeholder="API key de TMDb"]'))

    // Cuenta: its current user is read-only (disabled), so the first field to fill in takes it.
    await act(async () => { window.history.pushState({}, '', '/settings'); window.dispatchEvent(new PopStateEvent('popstate')) })
    await buscar('cuenta')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['cuenta'])
    const active = document.activeElement as HTMLInputElement
    expect(active.tagName).toBe('INPUT')
    expect(active.disabled).toBe(false)
    expect(within('cuenta').contains(active)).toBe(true)

    // Backup: the list to restore from, not the box that confirms the restore.
    await act(async () => { window.history.pushState({}, '', '/settings'); window.dispatchEvent(new PopStateEvent('popstate')) })
    await buscar('backup')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['backup'])
    expect(document.activeElement).toBe(document.querySelector('select[aria-label="Backup que restaurar"]'))
  })

  it('Enter on a part whose first box confirms something destructive focuses its heading, never that box', async () => {
    await montar()
    await buscar('fragmentacion')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['diagnostico'])
    const active = document.activeElement as HTMLElement
    expect(active.matches('.aj-cab__titulo')).toBe(true)
    expect(active.textContent).toContain('Base de datos')
    expect(document.querySelector('input[aria-label="Confirmación de VACUUM"]')).not.toBe(active)

    // Restoring a backup, searched from the side list's box (the overview's is hidden in an area): its first control is
    // the backup list, not the confirmation.
    expect(searchBox().closest('.aj-buscador--lateral')).not.toBeNull()
    await buscar('restaurar backup')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['backup'])
    expect(document.activeElement).toBe(document.querySelector('select[aria-label="Backup que restaurar"]'))
  })

  it('«Sesiones abiertas» is found under Cuenta, and Enter focuses its heading, not the button that closes the others', async () => {
    await montar()
    await buscar('sesiones abiertas')
    expect([...document.querySelectorAll('ul[aria-label="En Cuenta"]:not([hidden] *) .aj-resultado__texto')].map(n => n.textContent)).toEqual(['Sesiones abiertas'])
    await enter()
    await frames()
    expect(openAreas()).toEqual(['cuenta'])
    const active = document.activeElement as HTMLElement
    expect(active.matches('.aj-cab__titulo')).toBe(true)
    expect(active.textContent).toContain('Sesiones abiertas')
  })

  it('a safe button named by the search takes the focus itself; its field\'s label still leads to the field', async () => {
    await montar()
    await buscar('ver maximo')
    await enter()
    await frames()
    expect(openAreas()).toEqual(['subida'])
    expect(document.activeElement).toBe(boton('Ver máximo', 'subida'))

    await buscar('maximo de subidas')
    await enter()
    await frames()
    expect(document.activeElement?.tagName).toBe('SELECT')
    expect(within('subida').contains(document.activeElement)).toBe(true)
  })

  it('«Ver máximo» answered after leaving Subida opens no dialog in the hidden area, nor when coming back', async () => {
    let answer: (e: UploadConcurrencyEstimate) => void = () => {}
    vi.mocked(getUploadConcurrencyEstimate).mockImplementationOnce(() => new Promise(r => { answer = r }))
    await montar(false, '/settings/subida')
    await pulsar(boton('Ver máximo', 'subida'))
    await openArea('tmdb')
    await act(async () => {
      answer({ recommended: 3, ram_limited_to: 3, cpu_limited_to: 4, available_ram_gb: 8, cpu_cores: 4, assumed_ram_gb_per_slot: 2, assumed_cpu_cores_per_slot: 1 })
    })
    await esperar()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    await openArea('subida')
    expect(document.querySelector('[role="dialog"]')).toBeNull()

    // Open, then left by Back: the dialog goes with the area and does not come back with it.
    vi.mocked(getUploadConcurrencyEstimate).mockResolvedValueOnce({ recommended: 2, ram_limited_to: 2, cpu_limited_to: 4, available_ram_gb: 4, cpu_cores: 4, assumed_ram_gb_per_slot: 2, assumed_cpu_cores_per_slot: 1 })
    await pulsar(boton('Ver máximo', 'subida'))
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    await act(async () => { window.history.pushState({}, '', '/settings'); window.dispatchEvent(new PopStateEvent('popstate')) })
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    await openArea('subida')
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })
})

describe('Configuración: nothing unsaved is lost, and the recovery tools stay reachable', () => {
  const counter = () => document.querySelector('[role="status"].aj-guardado__cuenta')?.textContent
  const discordBox = () => document.querySelector<HTMLInputElement>('input[aria-label="Subida terminada en Discord"]')!
  const rowFacts = (id: string) => document.getElementById(`aj-fila-${id}-datos`)?.textContent ?? ''
  const rowState = (id: string) => document.getElementById(`aj-fila-${id}-estado`)?.textContent ?? ''

  it('Diagnóstico stays mounted once opened: unsaved path mappings survive other areas and the overview', async () => {
    await montar()
    await openArea('diagnostico')
    await pulsar(boton('+ Añadir regla'))
    await escribir(porPlaceholder('Ruta de Radarr/Sonarr'), '/data/media')
    await openArea('trackers')
    expect(openAreas()).toEqual(['trackers'])
    expect(hasUnsavedChanges()).toBe(true)
    // The main menu's «Configuración» takes you to the overview, like the breadcrumb.
    await act(async () => { returnToSectionStart('settings') })
    expect(openAreas()).toEqual([])
    await openArea('diagnostico')
    expect(porPlaceholder('Ruta de Radarr/Sonarr').value).toBe('/data/media')
    // Not mounted again: its checks were not asked for twice.
    expect(getDiagnosticoRuntime).toHaveBeenCalledTimes(1)
  })

  it('when the settings cannot be read, Diagnóstico, Backup and Cuenta still open; the form areas say why and retry', async () => {
    vi.mocked(fetchSettings).mockRejectedValue(new Error('sin conexión'))
    await montar()
    // The overview says it once, with «Reintentar», and every row is still a link to its area.
    expect(document.querySelector('.aj-resumen__error')?.textContent).toContain('sin conexión')
    expect(rowFacts('tmdb')).toContain('No se pudo leer el estado.')
    expect(rowState('tmdb')).toBe('')
    expect(document.querySelectorAll('a.aj-fila-area')).toHaveLength(15)

    await openArea('diagnostico')
    expect(openAreas()).toEqual(['diagnostico'])
    expect(texto()).toContain('/config/app.db')
    await openArea('backup')
    expect(within('backup').querySelector('select')).not.toBeNull()
    await openArea('cuenta')
    expect(campo('Usuario actual', 'cuenta')).toBeDefined()

    await openArea('tmdb')
    expect(within('tmdb').textContent).toContain('No se pudo cargar la configuración: sin conexión')
    expect(() => porPlaceholder('API key de TMDb')).toThrow()
    expect(() => boton('Guardar')).toThrow()

    // «Reintentar» brings the form back without leaving the area, and Diagnóstico stays as it was.
    vi.mocked(fetchSettings).mockImplementation(async () => structuredClone(AJUSTES))
    await pulsar(boton('Reintentar', 'tmdb'))
    expect(openAreas()).toEqual(['tmdb'])
    expect(porPlaceholder('API key de TMDb').value).toBe('')
    expect(within('diagnostico')).not.toBeNull()
    expect(getDiagnosticoRuntime).toHaveBeenCalledTimes(1)
  })

  it('a tracker asked for while the settings could not be read opens its row after «Reintentar»', async () => {
    vi.mocked(fetchSettings).mockRejectedValue(new Error('sin conexión'))
    await montar(false, '/settings/tracker-nobs')
    expect(within('trackers').textContent).toContain('sin conexión')
    vi.mocked(fetchSettings).mockImplementation(async () => structuredClone(AJUSTES))
    await pulsar(boton('Reintentar', 'trackers'))
    await act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(document.querySelector('[aria-controls="aj-tracker-nobs"]')!.getAttribute('aria-expanded')).toBe('true')
    expect(document.querySelector('[aria-controls="aj-tracker-mnv"]')!.getAttribute('aria-expanded')).toBe('false')
  })

  it('that row does not open over a search typed while the settings arrive: the focus stays in the search', async () => {
    vi.mocked(fetchSettings).mockRejectedValue(new Error('sin conexión'))
    await montar(false, '/settings/tracker-nobs')
    let arrive: (s: SettingsData) => void = () => {}
    vi.mocked(fetchSettings).mockImplementation(() => new Promise(r => { arrive = r }))
    await pulsar(boton('Reintentar', 'trackers'))
    await escribir(searchBox(), 'qbit')
    searchBox().focus()
    await act(async () => { arrive(structuredClone(AJUSTES)) })
    await act(async () => { for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(searchBox().value).toBe('qbit')
    expect(document.activeElement).toBe(searchBox())
  })

  it('«Guardar» saves the notifications first and the form only once they answered, so its answer is the one kept', async () => {
    await montar()
    await escribir(campo('Tag'), 'Nuevo')
    await pulsar(discordBox())
    let answerNotifications: (s: SettingsData) => void = () => {}
    vi.mocked(updateSettings).mockImplementationOnce(() => new Promise(r => { answerNotifications = r }))
    await pulsar(boton('Guardar'))
    // Only the notifications are on their way: the form waits for them.
    expect(updateSettings).toHaveBeenCalledTimes(1)
    expect(vi.mocked(updateSettings).mock.calls[0][0]).toHaveProperty('notify_discord_events', ['upload_done'])
    expect(vi.mocked(updateSettings).mock.calls[0][0]).not.toHaveProperty('qbit_tag')
    // Their answer is a whole snapshot taken before the form's save (here, with the old tag and no eMuwarez key).
    await act(async () => { answerNotifications({ ...structuredClone(AJUSTES), emu_api_key_configured: false, notify_discord_events: ['upload_done'] }) })
    await esperar()
    expect(updateSettings).toHaveBeenCalledTimes(2)
    expect(vi.mocked(updateSettings).mock.calls[1][0]).toHaveProperty('qbit_tag', 'Nuevo')
    expect(counter()).toBeUndefined()
    await act(async () => { returnToSectionStart('settings') })
    expect(rowState('trackers')).toBe('2 de 3 con clave')
  })

  it('a notifications-only save takes only their own fields from the answer', async () => {
    await montar()
    await pulsar(discordBox())
    vi.mocked(updateSettings).mockImplementationOnce(async p => ({ ...structuredClone(AJUSTES), ...p, emu_api_key_configured: false } as unknown as SettingsData))
    await pulsar(boton('Guardar'))
    expect(updateSettings).toHaveBeenCalledTimes(1)
    expect(rowState('trackers')).toBe('2 de 3 con clave')
    expect(rowFacts('notificaciones')).toContain('Discord')
  })

  it('a wrong field saves nothing, not even the notifications; a failed notifications save stops the form\'s', async () => {
    await montar()
    await escribir(campo('URL del WebUI'), 'esto no es una url')
    await pulsar(discordBox())
    await pulsar(boton('Guardar'))
    expect(updateSettings).not.toHaveBeenCalled()
    expect(counter()).toBe('1 campo y las notificaciones han cambiado')

    await escribir(campo('URL del WebUI'), 'http://qbit:9090')
    vi.mocked(updateSettings).mockRejectedValueOnce(new Error('caído'))
    await pulsar(boton('Guardar'))
    expect(updateSettings).toHaveBeenCalledTimes(1)
    expect(vi.mocked(updateSettings).mock.calls[0][0]).not.toHaveProperty('qbit_url')
    expect(counter()).toBe('1 campo y las notificaciones han cambiado')
  })

  it('when the notifications save and the settings then fail, the message says both', async () => {
    await montar()
    await escribir(campo('URL del WebUI'), 'http://qbit:9090')
    await pulsar(discordBox())
    vi.mocked(updateSettings)
      .mockImplementationOnce(async () => structuredClone(AJUSTES))
      .mockRejectedValueOnce(new Error('caído'))
    await pulsar(boton('Guardar'))
    expect(updateSettings).toHaveBeenCalledTimes(2)
    expect(texto()).toContain('✗ Las notificaciones se han guardado, la configuración no: caído')
    expect(counter()).toBe('1 campo ha cambiado')
  })

  it('a save of both settings and notifications says so when it works', async () => {
    await montar()
    await escribir(campo('URL del WebUI'), 'http://qbit:9090')
    await pulsar(discordBox())
    await pulsar(boton('Guardar'))
    expect(texto()).toContain('✓ Configuración y notificaciones guardadas')
  })

  it('Back out of an area with unsaved changes puts back its full address while it asks, so the area stays open', async () => {
    await montar(false, '/settings/tmdb')
    await escribir(campo('Tag'), 'Nuevo')
    expect(sectionPath('settings')).toBe('/settings/tmdb')
    // What the shell does on a Back that leaves the section with unsaved changes: the address has already moved, and
    // it puts the section's own back before asking.
    await act(async () => {
      window.history.pushState({}, '', '/library')
      restoreSectionPath('settings')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(window.location.pathname).toBe('/settings/tmdb')
    expect(openAreas()).toEqual(['tmdb'])
    await openArea('qbittorrent')
    expect(sectionPath('settings')).toBe('/settings/qbittorrent')
  })
})

describe('Configuración: search, dialogs and the address as you leave an area', () => {
  const buscar = (q: string) => escribir(searchBox(), q)

  it('a search typed in an area does not follow you to the overview', async () => {
    await montar()
    await openArea('tmdb')
    await buscar('zzz')
    expect(texto()).toContain('Ningún ajuste coincide con «zzz».')
    await act(async () => { returnToSectionStart('settings') })
    await esperar()
    expect(texto()).not.toContain('Ningún ajuste coincide')
    expect(document.querySelector('.aj-resumen__grupos')).not.toBeNull()
  })

  it('a search started while a retried read is pending finds the fields once they arrive', async () => {
    vi.mocked(fetchSettings).mockRejectedValueOnce(new Error('sin conexión'))
    await montar()
    let answer: (s: typeof AJUSTES) => void = () => {}
    vi.mocked(fetchSettings).mockImplementation(() => new Promise(resolve => { answer = resolve }))
    await pulsar(boton('Reintentar'))
    await buscar('región')
    await act(async () => { answer(structuredClone(AJUSTES)) })
    await esperar()
    const found = [...document.querySelectorAll('.aj-resultados .aj-resultado__texto')].map(n => n.textContent)
    expect(found).toContain('Región')
  })

  it('a dialog left open in an area that is hidden now does not take Tab or Escape', async () => {
    vi.mocked(getWidgetKeyStatus).mockResolvedValue({ configurada: true })
    await montar()
    await openArea('widget')
    await esperar()
    await pulsar(boton('Quitar clave'))
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    await act(async () => { returnToSectionStart('settings') })
    await esperar()
    for (const key of ['Tab', 'Escape']) {
      const e = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
      document.dispatchEvent(e)
      expect(e.defaultPrevented).toBe(false)
    }
  })

  it('back in an area, its dialog takes Tab and Escape even when a later one waits in another hidden area', async () => {
    vi.mocked(getWidgetKeyStatus).mockResolvedValue({ configurada: true })
    await montar()
    await openArea('widget')
    await esperar()
    await pulsar(boton('Quitar clave'))
    await act(async () => { returnToSectionStart('settings') })
    await esperar()
    await openArea('proveedores-imagenes')
    await pulsar(document.querySelector<HTMLButtonElement>('.aj-badge-key')!)
    expect(document.querySelectorAll('[role="dialog"]').length).toBe(2)
    await act(async () => { returnToSectionStart('settings') })
    await esperar()
    await openArea('widget')
    await esperar()
    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
    await act(async () => { document.dispatchEvent(tab) })
    expect(tab.defaultPrevented).toBe(true)
    const e = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
    await act(async () => { document.dispatchEvent(e) })
    expect(e.defaultPrevented).toBe(true)
    expect(document.querySelectorAll('[role="dialog"]').length).toBe(1)
  })

  it('the address put back when leaving is cancelled is the one you were at, alias and query included', async () => {
    await montar(false, '/settings/otros?desde=aviso')
    expect(openAreas()).toEqual(['subida'])
    expect(sectionPath('settings')).toBe('/settings/otros?desde=aviso')
    await openArea('tmdb')
    expect(sectionPath('settings')).toBe('/settings/tmdb')
  })
})
