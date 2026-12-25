import { useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode, type RefObject } from 'react'
import type { MaintenanceStatus } from '../../api/maintenance'
import type { SettingsData } from '../../api/settings'
import { ErrorDeCarga } from './ErrorDeCarga'
import { FieldLayoutContext, Pill, type StatusTone } from './Campo'
import { automaticPrincipal, isClosed, isPaused, otherTrackerHasKey, principalOnHold, principalOptions, useConfigForm, type ConfigForm } from './config/useConfigForm'
import { BarraGuardado } from './config/BarraGuardado'
import { AccountCard } from './config/AccountCard'
import { SessionsCard } from './config/SessionsCard'
import { WidgetCard } from './config/WidgetCard'
import { McpCard, McpIcon } from './config/McpCard'
import { AiCard, AiIcon } from './config/AiCard'
import { EmuwarezCard } from './config/EmuwarezCard'
import { OtrosTrackersCard } from './config/OtrosTrackersCard'
import { TmdbCard } from './config/TmdbCard'
import { QbitCard, qbitStatus, isQbitConfigured } from './config/QbitCard'
import { ProveedoresVideoCard } from './config/ProveedoresVideoCard'
import { ProveedoresImagenesCard } from './config/ProveedoresImagenesCard'
import { BibliotecaCard } from './config/BibliotecaCard'
import { UploadCard, LibraryUseCard, InterfaceCard, THEME_LABELS } from './config/OtrosCard'
import { NotificationsTab } from './NotificationsTab'
import { DiagnosticsTab } from './DiagnosticsTab'
import { BackupTab } from './BackupTab'
import type { SaveExpose } from './tipos'
import { ServiceIcon } from '../../components/ServiceIcon'
import { LogoTracker } from '../../components/LogoTracker'
import {
  IconoBuscar, IconoCampana, IconoComprobar, IconoEnchufe, IconoGuardar, IconoLibros, IconoSubida, IconoUsuario,
} from '../../components/Iconos'
import { REGION_OPTIONS } from '../../constants/regionLanguage'
import { MODOS_PISTAS } from '../../utils/modoPistas'
import { currentTheme, onThemeChange } from '../../utils/theme'
import { medir, tamanoUi } from '../../utils/uiScale'
import { formatBytes, formatDate, formatPercent } from '../../utils/format'
import { desplazarAlContenedor } from '../../utils/desplazar'
import { urlOrigin } from '../../utils/validation'
import { LANGUAGES, t } from '../../i18n'

// ---------- The areas ----------
// Configuración is an overview of every area with its live state, and one focused page per area. The four old tabs
// (Configuración, Notificaciones, Diagnóstico, Backup) and the catch-all «Otros» card became areas of the same list.
// `palabras` are terms the search also accepts though they are not written on the page.

type GroupId = 'conexiones' | 'subida' | 'instalacion' | 'mantenimiento'

interface AreaDef { id: string; title: string; group: GroupId; words?: string; icon: (size: number) => ReactNode }

const ScreenIcon = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4" />
  </svg>
)
const VideoIcon = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
    <rect x="2.5" y="5" width="19" height="14" rx="2.5" stroke="currentColor" strokeWidth="1.6" />
    <path d="M10 9.2v5.6l4.5-2.8z" fill="currentColor" />
  </svg>
)
const WidgetIcon = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" />
  </svg>
)

const GROUPS: { id: GroupId; title: string }[] = [
  { id: 'conexiones', title: t('Conexiones') },
  { id: 'subida', title: t('Subida y biblioteca') },
  { id: 'instalacion', title: t('Esta instalación') },
  { id: 'mantenimiento', title: t('Mantenimiento') },
]

// The overview in two columns, each a fixed pair of groups so neither column jumps when one grows.
const COLUMNS: GroupId[][] = [['conexiones', 'subida'], ['instalacion', 'mantenimiento']]

const AREAS: AreaDef[] = [
  { id: 'emuwarez', title: 'eMuwarez', group: 'conexiones', words: t('clave api key token tracker usuario'), icon: s => <ServiceIcon type="emu" size={s} /> },
  { id: 'otros-trackers', title: t('Otros trackers'), group: 'conexiones', words: t('clave api key tracker'), icon: s => <IconoEnchufe size={s} /> },
  { id: 'tmdb', title: 'TMDb', group: 'conexiones', words: t('clave api key token pais'), icon: s => <ServiceIcon type="tmdb" size={s} /> },
  { id: 'qbittorrent', title: 'qBittorrent', group: 'conexiones', words: t('cliente torrent seeding qui'), icon: s => <ServiceIcon type="qbittorrent" size={s} /> },
  { id: 'asistente-ia', title: t('Asistente de IA'), group: 'conexiones', words: t('ia llm modelo ollama lm studio claude openai openrouter gemini carpeta manual nombres'), icon: s => <AiIcon size={s} /> },
  { id: 'subida', title: t('Subida'), group: 'subida', words: t('tracker principal pistas remux reflink capturas paralelo plantilla logo'), icon: s => <IconoSubida size={s} /> },
  { id: 'proveedores-video', title: t('Proveedores de vídeo'), group: 'subida', words: t('plataformas streaming source'), icon: s => <VideoIcon size={s} /> },
  { id: 'proveedores-imagenes', title: t('Proveedores de imágenes'), group: 'subida', words: t('capturas screenshots clave api key imgbox imgbb ptpimg pixhost'), icon: s => <ServiceIcon type="imghost" size={s} /> },
  { id: 'biblioteca', title: t('Biblioteca'), group: 'subida', words: t('rutas permitidas carpeta grupos excluidos especiales'), icon: s => <IconoLibros size={s} /> },
  { id: 'notificaciones', title: t('Notificaciones'), group: 'instalacion', words: t('discord telegram campana avisos webhook'), icon: s => <IconoCampana size={s} /> },
  { id: 'interfaz', title: t('Interfaz'), group: 'instalacion', words: t('tema idioma tamaño colores'), icon: s => <ScreenIcon size={s} /> },
  { id: 'cuenta', title: t('Cuenta'), group: 'instalacion', words: t('usuario contrasena password sesiones'), icon: s => <IconoUsuario size={s} /> },
  { id: 'widget', title: t('Widget para Homepage'), group: 'instalacion', words: t('clave token'), icon: s => <WidgetIcon size={s} /> },
  { id: 'mcp', title: t('Integración MCP'), group: 'instalacion', words: t('ia codex claude ollama lm studio open webui asistente token'), icon: s => <McpIcon size={s} /> },
  { id: 'diagnostico', title: t('Diagnóstico'), group: 'mantenimiento', words: t('version comprobaciones base de datos informe de fallo rutas'), icon: s => <IconoComprobar size={s} /> },
  { id: 'backup', title: 'Backup', group: 'mantenimiento', words: t('copia de seguridad restaurar'), icon: s => <IconoGuardar size={s} /> },
]
const BY_ID = new Map(AREAS.map(a => [a.id, a]))

// Diagnóstico and Backup are not mounted until they open (see MOUNTED_ON_OPEN), so the search can't read them: these are
// their parts, by the title of the card that holds each one, with the words that find it. Also the second card of an
// area (Cuenta's sessions): the search reads a card's title as the area itself.
const PARTS: { area: string; title: string; words: string }[] = [
  { area: 'cuenta', title: t('Sesiones abiertas'), words: t('sesion navegadores dispositivos cerrar las demas') },
  { area: 'diagnostico', title: t('Versión'), words: t('version actualizacion novedades') },
  { area: 'diagnostico', title: t('Comprobaciones'), words: t('entorno uploadrr mediainfo carpeta de subidas') },
  { area: 'diagnostico', title: t('Informe de fallo'), words: t('issue error github copiar') },
  { area: 'diagnostico', title: t('Base de datos'), words: t('vacuum integridad fragmentacion sqlite') },
  { area: 'diagnostico', title: t('Mapeo de rutas (biblioteca remota)'), words: t('radarr sonarr ruta local remota') },
  { area: 'diagnostico', title: t('Inventario de configuración'), words: t('archivos directorio config') },
  { area: 'backup', title: t('Crear backup'), words: t('copia de seguridad descargar') },
  { area: 'backup', title: t('Restaurar backup'), words: t('copia de seguridad recuperar subir') },
]

// Old section ids (the jump from the upload wizard, links, the former tabs) that now live in another area.
const ALIASES: Record<string, string> = {
  otros: 'subida', avanzado: 'biblioteca', sesiones: 'cuenta', notifications: 'notificaciones', diagnostics: 'diagnostico',
}

/** The area an id (or an old section id) opens, or null if there is none. */
export function validArea(id: string | null | undefined): string | null {
  if (!id) return null
  const real = ALIASES[id] ?? id
  return BY_ID.has(real) ? real : null
}

// The form's fields (its signature keys) by the area that shows them: an area with one of them changed says so.
const FIELD_AREAS: Record<string, string> = {
  tags: 'emuwarez', gruposPR: 'emuwarez', gruposAnon: 'emuwarez', emuUsername: 'emuwarez', sinGrupo: 'emuwarez', newEmuKey: 'emuwarez',
  'clearTrackerKey:emu': 'emuwarez', 'pausedTracker:emu': 'emuwarez',
  marcasTrackers: 'otros-trackers',
  newKey: 'tmdb', region: 'tmdb',
  qbitUrl: 'qbittorrent', qbitPublicUrl: 'qbittorrent', qbitTag: 'qbittorrent', qbitUser: 'qbittorrent', qbitPass: 'qbittorrent',
  qbitQui: 'qbittorrent', quitarQui: 'qbittorrent', quitarQbitPass: 'qbittorrent',
  imgEnabled: 'proveedores-imagenes', providerOrder: 'proveedores-video',
  modoDePistas: 'subida', addLogo: 'subida', plantillaDescripcion: 'subida', templateSignature: 'subida', sinCopiasReflink: 'subida',
  capturasPorCapitulo: 'subida', uploadMaxConcurrent: 'subida', principalTracker: 'subida',
  ignoreSpecials: 'biblioteca', excludeGroups: 'biblioteca', excludedGroups: 'biblioteca',
  sincronizarAlVolver: 'biblioteca', recentLimit: 'biblioteca', allowedRoots: 'biblioteca',
  uiLanguage: 'interfaz',
}
const areaOfField = (k: string) => FIELD_AREAS[k]
  ?? (/^(trackerKey|clearTrackerKey|pausedTracker):/.test(k) ? 'otros-trackers' : undefined)

// Areas mounted the first time they open: they ask the server for things (checks, the backup list) that nobody needs
// before looking. Once open they stay mounted, hidden, like every other area, so their unsaved edits (Diagnóstico's
// path mappings) survive hopping between areas and the search can read them.
const MOUNTED_ON_OPEN = new Set(['diagnostico', 'backup'])

// Areas that don't show the shared form: they load and save on their own, so they work even when the settings could
// not be read. Every other area shows the load error (and «Reintentar») instead of a form full of defaults.
const WITHOUT_FORM = new Set(['notificaciones', 'cuenta', 'widget', 'mcp', 'asistente-ia', 'diagnostico', 'backup'])
// Areas outside the shared form whose editors hold settings a backup also carries: out of reach while a restore is
// sent or read back, so a draft made meanwhile isn't dropped by their remount, nor an older copy saved over it.
const LOCKED_BY_RESTORE = new Set(['notificaciones', 'diagnostico'])

// Without accents and dots: «nobs» finds N.O.B.S.
const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').replace(/\./g, '').toLowerCase().trim()
const clean = (texto: string | null | undefined) => (texto ?? '').replace(/\s+/g, ' ').trim()

// A node's own words, without the «?» of its help button, a state pill («Configurado») or anything else that is a
// button or hidden.
function ownText(n: Element): string {
  const copy = n.cloneNode(true) as Element
  copy.querySelectorAll('button, [aria-hidden="true"], .aj-estado, .aj-estado-secreto').forEach(b => b.remove())
  return clean(copy.textContent)
}

// What the search reads from a mounted area: labels, group titles, tracker rows, event rows, descriptions and buttons.
const BUSCABLE = 'label, .form-label, .aj-grupo__titulo, .aj-tracker__cabecera, tbody th, .form-hint, .aj-cab__desc, button'

// One search hit: an area (no `ancla` nor `apartado`), a field of a mounted area (`ancla`), or a card of an area that
// is not mounted (`apartado`, the card's title).
export interface SearchHit { area: string; text: string; anchor: HTMLElement | null; part?: string }

// The field a matching node belongs to: its form row (by its label), tracker row (by the tracker's name alone, not
// its state) or event row.
function fieldOf(n: HTMLElement): { text: string; anchor: HTMLElement } {
  const row = n.closest<HTMLElement>('.form-group, .aj-tracker, tr')
  if (row?.matches('.aj-tracker')) return { text: row.dataset.name ?? ownText(row), anchor: row }
  const label = row?.matches('tr') ? row.querySelector('th') : row?.querySelector('.form-label')
  if (row && label) return { text: ownText(label), anchor: row }
  return { text: clean(n.getAttribute('aria-label')) || ownText(n), anchor: n }
}

/** Searches Configuración: every area whose name or words match, and under it the fields of the areas mounted in
 *  `raiz` and the parts of those that are not. In the areas' order. */
export function searchSettings(consulta: string, raiz: ParentNode | null): SearchHit[] {
  const q = normalizar(consulta)
  if (!q) return []
  const list: SearchHit[] = []
  const seen = new Set<string>()
  const add = (r: SearchHit) => {
    const key = `${r.area}|${normalizar(r.text)}`
    if (!r.text || seen.has(key)) return false
    seen.add(key)
    list.push(r)
    return true
  }
  for (const a of AREAS) {
    if (normalizar(`${a.title} ${a.words ?? ''}`).includes(q)) add({ area: a.id, text: a.title, anchor: null })
    for (const p of PARTS) {
      if (p.area === a.id && normalizar(`${p.title} ${p.words}`).includes(q)) add({ area: a.id, text: p.title, anchor: null, part: p.title })
    }
    const nodo = raiz?.querySelector<HTMLElement>(`[data-area="${a.id}"]`)
    if (!nodo) continue
    let count = 0
    for (const n of nodo.querySelectorAll<HTMLElement>(BUSCABLE)) {
      if (count >= 6) break
      if (!normalizar(`${n.textContent ?? ''} ${n.getAttribute('aria-label') ?? ''}`).includes(q)) continue
      // A match in the area's header (its title or what it is for) is the area itself. A safe button named by the
      // search («Ver máximo») is its own hit, so Enter focuses it rather than the field beside it.
      const field = n.closest('.aj-cab') ? { text: a.title, anchor: null }
        : n.matches(SAFE_BUTTON) && !n.matches('.aj-tracker__cabecera') && normalizar(ownText(n)).includes(q) ? { text: ownText(n), anchor: n }
        : fieldOf(n)
      if (add({ area: a.id, ...field })) count++
    }
  }
  return list.slice(0, 40)
}

/** What Enter opens: the most specific hit. A field or part named by the search wins over one found by its help text,
 *  and an area named by it too: first a field or part with that very name, then an area with it, then a field or part
 *  whose name starts with it, then such an area; otherwise the first field or part, or the first area. */
export function mainHit(hits: SearchHit[], consulta = ''): SearchHit | undefined {
  const q = normalizar(consulta)
  const specific = hits.filter(r => r.anchor || r.part)
  if (q) {
    const nameOf = (r: SearchHit) => normalizar(r.text)
    const areaHits = hits.filter(r => !r.anchor && !r.part)
    const chosen = specific.find(r => nameOf(r) === q)
      ?? areaHits.find(r => nameOf(r) === q)
      ?? specific.find(r => nameOf(r).startsWith(q))
      ?? areaHits.find(r => nameOf(r).startsWith(q))
    if (chosen) return chosen
  }
  return specific[0] ?? hits[0]
}

interface AreaStatus { tone: StatusTone; text: string }
interface Summary { status?: AreaStatus; facts?: ReactNode }

function Fact({ k, children }: { k: string; children: ReactNode }) {
  return <span className="aj-dato"><span className="aj-dato__k">{k}</span> <span className="aj-dato__v">{children}</span></span>
}

/** What stops every upload today, by the saved settings and the checks the backend runs before one
 *  (`upload_checks.py`, `upload_preflight.errores_de_claves`): a tracker key (a paused tracker's counts: pausing it was
 *  the user's choice), the TMDb key, at least one image host it can use (one that needs an API key counts only with its key: `test_image_host` fails it without one) and the allowed
 *  roots. The eMuwarez key is only on it while no tracker has a key: the backend asks each upload for its
 *  own tracker's key, so with N.O.B.S's an upload there goes ahead without eMuwarez's (its own pill still says so).
 *  qBittorrent is not on it: without it the backend skips that check and the upload goes ahead, only without seeding. */
export function missingForUpload(s: SettingsData | null): string[] {
  if (!s) return []
  const anyTracker = (!!s.emu_api_key_configured && !isClosed(s, 'emu')) || otherTrackerHasKey(s)
  return [
    // A closed eMuwarez takes no key: it goes in one of the others.
    !anyTracker && (isClosed(s, 'emu') ? 'otros-trackers' : 'emuwarez'),
    !s.tmdb_api_key_configured && 'tmdb',
    !usableImageHosts(s).length && 'proveedores-imagenes',
    !(s.uploadrr_allowed_roots ?? []).length && 'biblioteca',
  ].filter(Boolean) as string[]
}

/** The enabled image hosts an upload can use: known ones, and with their API key when they need one. */
export function usableImageHosts(s: SettingsData): string[] {
  const keys = s.image_host_keys_configured ?? []
  return (s.image_hosts_enabled ?? []).filter(id => {
    const host = (s.image_hosts_available ?? []).find(h => h.id === id)
    return !!host && (!host.needs_key || keys.includes(id))
  })
}

// The button of each missing piece in the strip: what to set, not only where.
const WHAT_IS_MISSING: Record<string, () => string> = {
  // Any tracker's key clears it (see missingForUpload); eMuwarez's area is where the main one goes.
  emuwarez: () => t('API key de un tracker'),
  'otros-trackers': () => t('API key de un tracker'),
  tmdb: () => t('API key de TMDb'),
  'proveedores-imagenes': () => t('Un proveedor de imágenes'),
  biblioteca: () => t('Rutas permitidas'),
}

// The facts of a row that are still on their way: a bar the size of a line of them, and the word for a screen reader.
function Skeleton() {
  return <span className="aj-esqueleto"><span className="solo-lector">{t('Cargando…')}</span></span>
}

// The live state of each area, from what the page already loaded (the settings, the form as typed, the maintenance
// status). An area with no state of its own says what it holds instead.
function summaryOf(id: string, form: ConfigForm, status: MaintenanceStatus | null, errorEstado: string | null): Summary {
  const s = form.settings
  switch (id) {
    case 'emuwarez': {
      const user = form.emuUsername.trim()
      return {
        status: isClosed(s, 'emu') ? { tone: 'neutro', text: t('Cerrado') } : s?.emu_api_key_configured
          ? isPaused(s, 'emu') ? { tone: 'neutro', text: t('En pausa') } : { tone: 'ok', text: t('Configurada') }
          : { tone: otherTrackerHasKey(s) ? 'neutro' : 'falta', text: t('Sin clave') },
        facts: <>
          {user ? <Fact k={t('Usuario')}>{user}</Fact> : <span>{t('Sin tu usuario de eMuwarez')}</span>}
          <Fact k={t('Grupos')}>{form.tags.join(', ')}</Fact>
        </>,
      }
    }
    case 'otros-trackers': {
      const others = (s?.other_trackers ?? []).filter(o => !isClosed(s, o.id))
      const withKey = others.filter(o => o.configured)
      const needed = missingForUpload(s).includes('otros-trackers')
      return {
        status: { tone: needed ? 'falta' : 'neutro', text: t('{n} de {total} con clave', { n: withKey.length, total: others.length }) },
        facts: withKey.length
          ? <span className="aj-logos">{withKey.map(o => <LogoTracker key={o.id} tracker={o.id} nombre={o.nombre} size={14} conNombre />)}</span>
          : needed ? undefined : t('Opcionales: sin clave no se sube a ese tracker.'),
      }
    }
    case 'tmdb': {
      const region = REGION_OPTIONS.find(o => o.value === form.region)
      return {
        status: s?.tmdb_api_key_configured ? { tone: 'ok', text: t('Configurada') } : { tone: 'falta', text: t('Sin clave') },
        facts: <Fact k={t('Región')}>{region ? `${region.label} (${region.value})` : form.region || '—'}</Fact>,
      }
    }
    case 'qbittorrent': {
      // A warning, not a block: without it the backend skips its check (in yellow) and the upload goes ahead, but
      // nothing seeds. Its area header says the same (`estadoQbit`).
      if (!isQbitConfigured(form)) return { status: qbitStatus(false), facts: t('Sin él, nada de lo que subes se siembra.') }
      const url = form.qbitUrl.trim()
      const qui = !!form.qbitQui.trim() || (!!s?.qbit_qui_configured && !form.quitarQui)
      return {
        status: qbitStatus(true),
        facts: <>
          {/* Never the user and password a URL may carry, saved or still a draft. */}
          {url && <Fact k="URL">{urlOrigin(url) === null ? <span className="aj-muted">{t('Dirección no válida')}</span> : <code>{urlOrigin(url)}</code>}</Fact>}
          {form.qbitTag.trim() && <Fact k={t('Tag')}>{form.qbitTag.trim()}</Fact>}
          {qui && <Fact k={t('Proxy')}>qui</Fact>}
        </>,
      }
    }
    case 'proveedores-imagenes': {
      const available = s?.image_hosts_available ?? []
      const enabled = form.imgEnabled.map(h => available.find(d => d.id === h)).filter(Boolean) as typeof available
      const keyless = enabled.filter(h => h.needs_key && !s?.image_host_keys_configured?.includes(h.id))
      return {
        status: !enabled.length ? { tone: 'falta', text: t('Ninguno') }
          : keyless.length ? { tone: 'aviso', text: t('Falta una clave') }
          : { tone: 'ok', text: t('{n} en uso', { n: enabled.length }) },
        facts: enabled.length
          ? <Fact k={t('Por orden')}>{enabled.map(h => h.label).join(', ')}</Fact>
          : t('Sin ninguno, la subida no arranca.'),
      }
    }
    case 'subida': {
      const mode = MODOS_PISTAS.find(m => m.value === form.modoDePistas)?.label
      const options = principalOptions(s)
      const onHold = principalOnHold(s)
      return {
        status: onHold ? { tone: 'aviso', text: t('Elige otro tracker principal') } : undefined,
        facts: <>
          {options.length > 1 && <Fact k={t('Tracker principal')}>{options.find(o => o.id === form.principalTracker)?.nombre ?? automaticPrincipal(s)}</Fact>}
          {onHold && <Fact k={t('Mientras tanto')}>{onHold.inUse ?? t('Ninguno')}</Fact>}
          <Fact k={t('Pistas')}>{mode}</Fact>
          <Fact k={t('Subidas a la vez')}>{form.uploadMaxConcurrent || t('Sin límite')}</Fact>
          <Fact k={t('Capturas de packs')}>{form.capturasPorCapitulo ? t('De todos los capítulos') : t('Solo del primer capítulo')}</Fact>
        </>,
      }
    }
    case 'proveedores-video':
      return {
        facts: form.providerOrder.length
          ? <Fact k={t('Por orden')}>{form.providerOrder.slice(0, 4).join(', ')}{form.providerOrder.length > 4 ? t(' y {n} más', { n: form.providerOrder.length - 4 }) : ''}</Fact>
          : t('Ninguno en la lista.'),
      }
    case 'biblioteca': {
      const roots = form.allowedRoots.trim()
      return {
        status: roots ? undefined : { tone: 'falta', text: t('Sin rutas') },
        facts: <>
          {roots ? <Fact k={t('Rutas')}><code>{roots}</code></Fact> : <span>{t('Sin rutas permitidas no se sube nada.')}</span>}
          <span>{form.excludeGroups ? t('Deja fuera los grupos de otros trackers') : t('No deja fuera ningún grupo')}</span>
        </>,
      }
    }
    case 'notificaciones': {
      const channel = (name: string, on: boolean | undefined) => (
        <span className={`aj-canal${on ? ' aj-canal--on' : ''}`}>
          <span className="aj-canal__punto" aria-hidden />{name}
          <span className="solo-lector">{on ? t('activado') : t('desactivado')}</span>
        </span>
      )
      return {
        facts: s ? <>
          {channel(t('Campana'), s.notify_ui_enabled)}
          {channel('Discord', s.notify_discord_enabled)}
          {channel('Telegram', s.notify_telegram_enabled)}
        </> : undefined,
      }
    }
    case 'interfaz': {
      const language = LANGUAGES.find(l => l.value === form.uiLanguage)?.label
      return {
        facts: <>
          <Fact k={t('Tema')}>{THEME_LABELS[currentTheme()]()}</Fact>
          <Fact k={t('Tamaño')}>{formatPercent(tamanoUi())}</Fact>
          <Fact k={t('Idioma')}>{language}</Fact>
        </>,
      }
    }
    case 'cuenta': return { facts: t('Usuario, contraseña y sesiones abiertas.') }
    case 'widget': return { facts: t('Una clave de solo lectura para Homepage.') }
    case 'mcp': return { facts: t('Un asistente de IA consulta eMuwarr y, si lo permites, lanza sincronizaciones.') }
    case 'asistente-ia': return { facts: t('Un modelo de lenguaje propone el título de los ficheros difíciles de las carpetas manuales.') }
    case 'diagnostico': {
      if (errorEstado) return { facts: <span className="aj-dato--error">{t('No se pudo leer el estado.')}</span> }
      if (!status) return { facts: <Skeleton /> }
      const db = status.database
      if (!db?.ok) return { status: { tone: 'falta', text: t('Error en la base') }, facts: t('Versión, comprobaciones, base de datos e informe de fallo.') }
      return {
        facts: <>
          <Fact k={t('Base de datos')}>{formatBytes(db.size_bytes)}</Fact>
          <Fact k={t('Fragmentación')}>{formatPercent(db.fragmentation_pct ?? 0)}</Fact>
        </>,
      }
    }
    case 'backup': {
      if (errorEstado) return { facts: <span className="aj-dato--error">{t('No se pudo leer el estado.')}</span> }
      if (!status) return { facts: <Skeleton /> }
      const latest = status.latest_backup
      return {
        facts: <>
          <Fact k={t('Copias')}>{status.backups_count}</Fact>
          <Fact k={t('Última')}>{latest ? formatDate(latest.created_at) : t('ninguna')}</Fact>
        </>,
      }
    }
    default: return {}
  }
}

// Where the focus goes once a search result is on screen. A field: its control. A section (a card found by its
// title, or a group heading): the first control under it; but never a box that confirms something destructive
// (VACUUM, restoring a backup) nor a destructive button: then, and when there is nothing to fill in, the section's
// own heading takes the focus.
const CONTROL = 'input:not([type=hidden]):not([disabled]), select:not([disabled]), textarea:not([disabled])'

const SAFE_BUTTON = 'button:not(:disabled):not(.btn-danger):not(.menores-info):not([data-no-autofocus])'

/** An area opened by the search for its own name: its first field on screen, never a box that confirms something
 *  destructive; with no field (a list of tracker rows, the widget's key), its first button that is not destructive.
 *  Null when it has neither (the area itself takes the focus then). */
export function firstControl(area: HTMLElement | null | undefined): HTMLElement | null {
  const isShown = (c: HTMLElement) => !c.closest('[hidden]') && c.closest('[data-area]') === area
  const all = (sel: string) => [...(area?.querySelectorAll<HTMLElement>(sel) ?? [])].filter(isShown)
  return all(CONTROL).find(c => !c.matches('[data-no-autofocus]')) ?? all(SAFE_BUTTON)[0] ?? null
}
function focusTarget(anchor: HTMLElement, isPart: boolean): HTMLElement | null {
  if (anchor.matches(SAFE_BUTTON)) return anchor
  const heading = anchor.matches('.aj-grupo__titulo') ? anchor : null
  const zone = heading ? (heading.closest<HTMLElement>('.aj-grupo') ?? heading) : anchor
  const isSection = isPart || !!heading
  const field = zone.querySelector<HTMLElement>(CONTROL)
  let target: HTMLElement | null = field && !field.matches('[data-no-autofocus]') ? field : null
  if (!target && isSection && !field) {
    target = zone.querySelector<HTMLElement>(SAFE_BUTTON)
  }
  if (target) return target
  // The heading of what was found: the group's, or the card's.
  const header = heading
    ?? zone.closest('.aj-grupo')?.querySelector<HTMLElement>(':scope > .aj-grupo__titulo')
    ?? zone.closest('.placeholder-card')?.querySelector<HTMLElement>('.aj-cab__titulo')
    ?? null
  if (header && !header.hasAttribute('tabindex')) header.tabIndex = -1
  return header
}

function Chevron() {
  return (
    <svg className="aj-chevron" width={14} height={14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="m9 6 6 6-6 6" />
    </svg>
  )
}

// A link to an area that the page opens itself: a plain click stays in the page, a middle or modified click opens
// the address in a new tab like any other link.
function ownClick(e: MouseEvent, action: () => void) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
  e.preventDefault()
  action()
}

const pathOf = (id: string | null) => (id ? `/settings/${id}` : '/settings')

/** A side-list name cut short by its ellipsis shows the whole name on hover; one that fits gets no tooltip. Measured on
 *  hover, since the column's width changes with the window. */
export function showFullName(link: HTMLElement, title: string) {
  const nameNode = link.querySelector<HTMLElement>('.aj-lateral__nombre')
  if (nameNode && nameNode.scrollWidth > nameNode.clientWidth) link.title = title
  else link.removeAttribute('title')
}

// Whether an element shows the keyboard's focus ring; where the selector is unknown (an older engine), assume so.
function focusVisible(el: Element) {
  try { return el.matches(':focus-visible') } catch { return true }
}

// The air kept between a focused row of the side list and the scroller's edge when the list moves to show it.
const FOCUS_MARGIN = 8

/** The side list sticks at the top while a long area scrolls. One taller than the room sticks that much higher (a
 *  negative `top`), so it scrolls with the area until its last row shows and then stays: every row is reachable, never
 *  inside a scroll box of its own. The save bar spans only the content column while an area is open (ajustes.css), so
 *  it never covers the list and the list keeps no room for it: nothing moves when it shows.
 *  A lifted list hides its first rows above the scroller's top. When one of them (or the search) takes the focus, the
 *  list comes down just enough to show it, and goes back up once the focus leaves the list: the keyboard never lands
 *  on a row nobody can see. Measured, since the window, the UI size and the language all change it; rects through
 *  `medir`, which undoes the UI size's zoom so they compare with `top`. */
function useStickySideList(list: RefObject<HTMLElement | null>, active: boolean) {
  useLayoutEffect(() => {
    const aside = list.current
    const scroller = aside?.closest<HTMLElement>('.aj-cuerpo')
    if (!active || !aside || !scroller) return
    let lift = 0
    let leaving: ReturnType<typeof setTimeout> | undefined
    const setTop = (top: number) => { aside.style.top = top ? `${top}px` : '' }
    // The `top` that shows this element of the list whole inside the scroller, moving the list as little as it can,
    // and never above its lift nor below the top.
    const showing = (el: Element) => {
      const view = medir(scroller)
      const box = medir(el)
      // Where the list really sits, not its `top`: the area's row of the grid can hold it lower than `top` asks (near the
      // area's start) or higher (near its end), and a move worked out from `top` would then fall short.
      const current = medir(aside).top - view.top
      let top = current
      if (box.top < view.top + FOCUS_MARGIN) top = current + view.top + FOCUS_MARGIN - box.top
      else if (box.bottom > view.bottom - FOCUS_MARGIN) top = current - (box.bottom - (view.bottom - FOCUS_MARGIN))
      return Math.round(Math.min(0, Math.max(lift, top)))
    }
    const place = () => {
      if (!aside.offsetHeight) return
      lift = Math.min(0, Math.round(scroller.clientHeight - aside.offsetHeight))
      const focused = document.activeElement
      setTop(focused && focused !== aside && aside.contains(focused) ? showing(focused) : lift)
    }
    // Where the area stood before the browser scrolled it for the focus. It does that before `focusin`, as if the
    // row moved with the area, which a stuck list doesn't: the area jumped and the row stayed hidden. Scroll events
    // come a frame later, so this still holds the place from before.
    let scrolledTo = scroller.scrollTop
    const onScroll = () => { scrolledTo = scroller.scrollTop }
    // Only the keyboard's focus: a row a pointer pressed is already where the pointer is, and moving it under the
    // pointer before the button comes up would lose the click.
    const onFocusIn = (e: FocusEvent) => {
      clearTimeout(leaving)
      const el = e.target
      if (!(el instanceof HTMLElement) || el === aside || !focusVisible(el)) return
      scroller.scrollTop = scrolledTo
      setTop(showing(el))
      // Near the end of the area the list's own box (the area's row of the grid) ends there too and holds it up: the
      // area scrolls by what is still hidden, and the list comes down with it. Near the start, the same for a row below.
      const view = medir(scroller)
      const box = medir(el)
      if (box.top < view.top) scroller.scrollTop -= Math.ceil(view.top + FOCUS_MARGIN - box.top)
      else if (box.bottom > view.bottom) scroller.scrollTop += Math.ceil(box.bottom - view.bottom + FOCUS_MARGIN)
      else return
      // That scroll moved the grid's row, and the list's room in it: place the list again from where things stand now.
      scrolledTo = scroller.scrollTop
      setTop(showing(el))
    }
    // Back to the lift once the focus has really left the list: not while the window itself lost it (another app or
    // tab), since it comes back to the same row.
    const onFocusOut = (e: FocusEvent) => {
      if (e.relatedTarget instanceof Node && aside.contains(e.relatedTarget)) return
      clearTimeout(leaving)
      leaving = setTimeout(() => {
        if (document.hasFocus() && !aside.contains(document.activeElement)) setTop(lift)
      })
    }
    place()
    scroller.addEventListener('scroll', onScroll, { passive: true })
    aside.addEventListener('focusin', onFocusIn)
    aside.addEventListener('focusout', onFocusOut)
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(place)
    for (const node of [aside, scroller]) observer?.observe(node)
    return () => {
      clearTimeout(leaving)
      observer?.disconnect()
      scroller.removeEventListener('scroll', onScroll)
      aside.removeEventListener('focusin', onFocusIn)
      aside.removeEventListener('focusout', onFocusOut)
    }
  }, [list, active])
}

/** The areas whose quiet state (`.aj-lateral__estado`) the side list doesn't show: one that doesn't fit beside its name
 *  falls to the second line of `.aj-lateral__linea`, which only shows its first. Measured, so that a screen reader
 *  hears only what is seen: a hidden state is left out of its link's description. Again whenever the lines can change
 *  (`lines`: the states, the unsaved rings, the open area, the language) and when the list's width does. Without a
 *  layout (a list not on screen, or jsdom) nothing counts as hidden. */
function useHiddenQuietStates(list: RefObject<HTMLElement | null>, lines: string): ReadonlySet<string> {
  const [hidden, setHidden] = useState<ReadonlySet<string>>(() => new Set())
  useLayoutEffect(() => {
    const aside = list.current
    if (!aside) return
    const measure = () => {
      const ids = new Set<string>()
      for (const state of aside.querySelectorAll<HTMLElement>('.aj-lateral__estado[data-state-of]')) {
        const line = state.parentElement
        if (line?.offsetHeight && state.offsetTop >= line.offsetTop + line.offsetHeight) ids.add(state.dataset.stateOf!)
      }
      setHidden(prev => prev.size === ids.size && [...ids].every(id => prev.has(id)) ? prev : ids)
    }
    measure()
    let gone = false
    void document.fonts?.ready.then(() => { if (!gone) measure() })
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    observer?.observe(aside)
    return () => { gone = true; observer?.disconnect() }
  }, [list, lines])
  return hidden
}

/** The save bar's real height on the page (`--aj-guardado-real`), for the room kept under an open area's content: the
 *  bar wraps to two lines when its summary is long, the window narrow or the UI size large, and its 54 px minimum
 *  (`--aj-guardado-alto`) would then leave the last controls under it. */
function useSaveBarRoom(root: RefObject<HTMLElement | null>, shown: boolean) {
  useLayoutEffect(() => {
    const page = root.current
    const bar = page?.querySelector<HTMLElement>(':scope > .aj-guardado')
    if (!page || !bar || !shown) return
    // On the scroller, so its own scroll padding (a focused field kept clear of the bar) reads it too.
    const holder = page.closest<HTMLElement>('.aj-cuerpo') ?? page
    const measure = () => { holder.style.setProperty('--aj-guardado-real', `${bar.offsetHeight}px`) }
    measure()
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure)
    observer?.observe(bar)
    return () => { observer?.disconnect(); holder.style.removeProperty('--aj-guardado-real') }
  }, [root, shown])
}

// The title and purpose of an area made of several cards (Diagnóstico, Backup), above them.
function AreaHeader({ title, icon, description }: { title: string; icon: ReactNode; description: string }) {
  return (
    <header className="aj-area-cab">
      <h2 className="aj-area-cab__titulo"><span className="aj-area-cab__icono" aria-hidden>{icon}</span>{title}</h2>
      <p className="aj-area-cab__desc">{description}</p>
    </header>
  )
}

/** The notifications' own fields of a settings snapshot: what their save may change in the page's copy, so it never
 *  puts back the form's fields as they were before the form's own save. */
export function notificationFields(s: SettingsData): Partial<SettingsData> {
  return Object.fromEntries(Object.entries(s).filter(([k]) => k.startsWith('notify_'))) as Partial<SettingsData>
}

// ---------- The page ----------

export function ConfigTab({ area, onArea, status, statusError = null, onRefreshStatus, seccionPedida = null, onSeccionAtendida }: {
  area: string | null
  onArea: (id: string | null) => void
  status: MaintenanceStatus | null
  // Why the maintenance status could not be read, if it couldn't: the rows that show it say so.
  statusError?: string | null
  onRefreshStatus: () => void
  // The section to jump to as soon as the form is on screen (asked for from another screen).
  seccionPedida?: string | null
  onSeccionAtendida?: () => void
}) {
  const form = useConfigForm()
  // Only the first read takes the whole page. Once it has failed, a retry keeps the page up: Diagnóstico and Backup,
  // the tools to recover from that failure, never depend on the form.
  const [failedOnce, setFailedOnce] = useState(false)
  if (form.errorCarga && !failedOnce) setFailedOnce(true)

  if (form.loading && !failedOnce) return <p className="aj-cargando">{t('Cargando…')}</p>
  return (
    <SettingsAreas form={form} area={area} onArea={onArea} status={status} statusError={statusError} onRefreshStatus={onRefreshStatus}
      seccionPedida={seccionPedida} onSeccionAtendida={onSeccionAtendida} />
  )
}

function SettingsAreas({ form, area, onArea, status, statusError, onRefreshStatus, seccionPedida, onSeccionAtendida }: {
  form: ConfigForm
  area: string | null
  onArea: (id: string | null) => void
  status: MaintenanceStatus | null
  statusError: string | null
  onRefreshStatus: () => void
  seccionPedida: string | null | undefined
  onSeccionAtendida?: () => void
}) {
  const raiz = useRef<HTMLDivElement>(null)
  const [consulta, setConsulta] = useState('')
  const [searchHits, setSearchHits] = useState<SearchHit[]>([])
  const [notif, setNotif] = useState<SaveExpose | null>(null)
  // Real restores so far: each one mounts the notifications again, reading the restored settings from the server.
  const [restores, setRestores] = useState(0)
  // A real restore waiting for its answer; and the one save bar's save, notifications and form together.
  const [restoring, setRestoring] = useState(false)
  const [savingAll, setSavingAll] = useState(false)
  // Counts real restores started: a save that began before one doesn't write the form after it.
  const restoreGeneration = useRef(0)
  // The shared form's areas can't be edited: a restore is being applied or read back, or a combined save is going.
  const locked = form.reloading || restoring || savingAll
  // The overview names the theme in use, which the picker (or another tab) changes without a save.
  const [, setTheme] = useState(currentTheme)
  useEffect(() => onThemeChange(setTheme), [])
  // The field (or card title) a search result or a failed save points at, focused once its area is on screen.
  const pending = useRef<HTMLElement | string | null>(null)
  // An area chosen in the narrow-screen picker keeps the focus on the picker: with the keyboard, each arrow press
  // changes it, and moving the focus away would leave the next areas out of reach.
  const keepFocus = useRef(false)
  // An area opened from the search by its own name: its first control takes the focus, not the area.
  const focusFirstControl = useRef(false)
  // The area open before the current one: back on the overview, its row takes the focus again.
  const previous = useRef<string | null>(area)
  // The areas of MOUNTED_ON_OPEN opened so far.
  const [opened, setOpened] = useState<ReadonlySet<string>>(() => new Set(area ? [area] : []))
  if (area && MOUNTED_ON_OPEN.has(area) && !opened.has(area)) setOpened(new Set(opened).add(area))
  // The shared form is on screen only once the settings were read; until then its areas say why not.
  const formReady = !!form.settings
  const formPending = form.loading
    ? <p className="aj-cargando">{t('Cargando…')}</p>
    : <ErrorDeCarga mensaje={t('No se pudo cargar la configuración: {error}', { error: form.errorCarga ?? '' })} onReintentar={form.reintentar} />

  // ----- search: reads the mounted areas, so it finds a field whatever area is open -----
  // Again once the shared form's fields mount (a retried read that arrives mid-search), not only when the text changes.
  useEffect(() => { setSearchHits(searchSettings(consulta, raiz.current)) }, [consulta, formReady])

  // ----- opening an area, and the field a result points at -----
  // What was asked for goes with its own frame, and only the last area opened moves the focus: areas changed faster than
  // the screen paints would otherwise take each other's request (the picker lost the focus it keeps).
  const focusFrame = useRef(0)
  function focusPending(id: string) {
    const requested = pending.current
    pending.current = null
    const keep = keepFocus.current
    keepFocus.current = false
    const toFirst = focusFirstControl.current
    focusFirstControl.current = false
    cancelAnimationFrame(focusFrame.current)
    focusFrame.current = requestAnimationFrame(() => {
      const container = raiz.current?.querySelector<HTMLElement>(`[data-area="${id}"]`)
      // A part of an area mounted just now: its card, found by its title.
      const anchor = typeof requested === 'string'
        ? [...(container?.querySelectorAll<HTMLElement>('.aj-cab__titulo') ?? [])]
          .find(h => normalizar(h.textContent ?? '').startsWith(normalizar(requested)))?.closest<HTMLElement>('.placeholder-card') ?? null
        : requested
      if (!anchor) {
        if (keep) return
        const first = toFirst ? firstControl(container) : null
        if (first) {
          first.focus({ preventScroll: true })
          desplazarAlContenedor(first, { block: 'nearest', behavior: 'auto' })
        } else container?.focus({ preventScroll: true })
        return
      }
      // A match inside a collapsed tracker row opens that row first.
      const cuerpo = anchor.closest<HTMLElement>('.aj-tracker__cuerpo[hidden]')
      if (cuerpo) raiz.current?.querySelector<HTMLButtonElement>(`[aria-controls="${cuerpo.id}"]`)?.click()
      // A tracker's own row opens too: what you look for there is its key.
      if (anchor.matches('.aj-tracker:not(.aj-tracker--open)')) anchor.querySelector<HTMLButtonElement>('.aj-tracker__cabecera')?.click()
      requestAnimationFrame(() => {
        anchor.classList.add('aj-coincide')
        const reducido = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
        desplazarAlContenedor(anchor, { block: 'center', behavior: reducido ? 'auto' : 'smooth' })
        const target = focusTarget(anchor, typeof requested === 'string')
        if (target) target.focus({ preventScroll: true })
        else container?.focus({ preventScroll: true })
        window.setTimeout(() => anchor.classList.remove('aj-coincide'), 2400)
      })
    })
  }

  function openArea(id: string, anchor: HTMLElement | string | null = null) {
    pending.current = anchor
    setConsulta('')
    if (id !== area) onArea(id)
    else focusPending(id)
  }
  const openHit = (r: SearchHit) => {
    if (!r.anchor && !r.part) focusFirstControl.current = true
    openArea(r.area, r.anchor ?? r.part ?? null)
  }

  // After the area changes: back to the top of the page, then the field a search result asked for. Back on the
  // overview, the row of the area you were in takes the focus, unless the focus is somewhere else on purpose (the
  // main menu's «Configuración»).
  useEffect(() => {
    document.querySelector('.aj-cuerpo')?.scrollTo?.({ top: 0 })
    const cameFrom = previous.current
    previous.current = area
    if (area) { focusPending(area); return }
    if (!cameFrom) return
    // A search typed in an area doesn't follow you to the overview (by its link, the main menu or Back): there it
    // would replace the groups with its results.
    setConsulta('')
    requestAnimationFrame(() => {
      const focused = document.activeElement
      if (focused && focused !== document.body && !raiz.current?.contains(focused)) return
      raiz.current?.querySelector<HTMLElement>(`.aj-resumen__grupos a[href="${pathOf(cameFrom)}"]`)?.focus()
    })
  }, [area])

  // A jump asked from another screen (the upload wizard's «Arreglar»): straight to its area.
  useEffect(() => {
    if (!seccionPedida) return
    const id = validArea(seccionPedida)
    if (id) openArea(id)
    onSeccionAtendida?.()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when a request arrives
  }, [seccionPedida])

  // ----- the one save bar for every area -----
  const configDirty = form.cambios > 0
  const notifDirty = !!notif?.dirty
  // One after the other, never at once: each answer is a whole snapshot of the settings, so two saves in flight could
  // leave the older one on screen. The form is checked first (a wrong field saves nothing), the notifications go
  // next (a failure there stops the rest) and the form last, so its answer, which already has the notifications,
  // is the one that stays (and a new language reloads the page only once both are saved).
  async function save() {
    if (locked) return
    const valid = !configDirty || form.validate()
    const notificationsSaved = valid && notifDirty && !!notif
    // While the notifications save, the form's areas are out of reach: what goes next is the form as it was at the
    // click, and an edit made meanwhile would be sent as the older value and then dropped. A restore that started
    // meanwhile (all drafts undone, so Backup allowed it) cancels the rest: the form holds the older copy.
    const generation = restoreGeneration.current
    setSavingAll(true)
    try {
      if (notificationsSaved && !(await notif.onSave())) return
      if (generation !== restoreGeneration.current) return
      if (valid && configDirty) await form.handleSave({ notificationsSaved })
    } finally {
      setSavingAll(false)
    }
    // A field that failed validation in an area that is not open: open it, so the focus lands on it.
    requestAnimationFrame(() => {
      const field = raiz.current?.querySelector<HTMLElement>('[data-area] [aria-invalid="true"]')
      const owner = field?.closest<HTMLElement>('[data-area]')
      if (field && owner?.hidden && owner.dataset.area) {
        pending.current = field.closest<HTMLElement>('.form-group')
        onArea(owner.dataset.area)
      }
    })
  }
  // After a real restore every form reads the settings again, so a later save can't write its older copy back. It
  // also runs after a real restore that failed: the server may have written part of the copy before failing.
  function afterRestore() {
    form.reloadAfterRestore()
    setRestores(n => n + 1)
  }
  // From the moment a real restore is sent until its answer: nothing in the form can change, and a save in progress
  // stops before writing the form.
  function onRestoring(busy: boolean) {
    if (busy) restoreGeneration.current++
    setRestoring(busy)
  }
  // «Descartar» drops every unsaved change the bar counts: the shared form's and the notifications'.
  function discard() {
    if (configDirty) form.descartar()
    if (notifDirty) notif?.onDiscard?.()
  }
  const showBar = configDirty || notifDirty || form.saving || !!notif?.saving

  // The side list stays in view while a long area scrolls (see useStickySideList).
  const lateral = useRef<HTMLElement>(null)
  useStickySideList(lateral, !!area)
  useSaveBarRoom(raiz, showBar)

  const n = form.cambios
  const barSummary = configDirty && notifDirty
    ? (n === 1 ? t('1 campo y las notificaciones han cambiado') : t('{n} campos y las notificaciones han cambiado', { n }))
    : configDirty ? (n === 1 ? t('1 campo ha cambiado') : t('{n} campos han cambiado', { n }))
    : t('Las notificaciones han cambiado')

  const unsaved = useMemo(() => {
    const ids = new Set(form.changedFields.map(areaOfField).filter(Boolean))
    if (notifDirty) ids.add('notificaciones')
    return ids
  }, [form.changedFields, notifDirty])

  const areaSummary = (id: string): Summary => {
    if (WITHOUT_FORM.has(id) || formReady) return summaryOf(id, form, status, statusError)
    return { facts: form.loading ? <Skeleton /> : <span className="aj-dato--error">{t('No se pudo leer el estado.')}</span> }
  }
  const summaries = new Map(AREAS.map(a => [a.id, areaSummary(a.id)]))
  // The side list and the area picker flag only what needs doing: something missing or a warning.
  const flagOf = (id: string) => {
    const e = summaries.get(id)?.status
    return e && (e.tone === 'falta' || e.tone === 'aviso') ? e : null
  }
  // The side list also repeats, quietly, the overview's own good state where it shows one: a key or a service that
  // works, a count. Never on the open area, whose header already says it.
  const quietStateOf = (id: string) => {
    const e = summaries.get(id)?.status
    return id !== area && e && (e.tone === 'ok' || e.tone === 'neutro') ? e : null
  }
  // What each row's line holds, so the quiet states are measured again when it changes; and those left out of sight.
  const sideLines = AREAS.map(a => `${a.title}|${quietStateOf(a.id)?.text ?? ''}|${unsaved.has(a.id) ? 1 : 0}`).join(';')
  const hiddenQuiet = useHiddenQuietStates(lateral, sideLines)

  const current = area ? BY_ID.get(area) : undefined
  const searching = consulta.trim() !== ''
  const main = mainHit(searchHits, consulta)

  const searchBox = (modifier: string) => (
    <div className={`aj-buscador ${modifier}`}>
      <span className="aj-buscador__icono" aria-hidden><IconoBuscar size={15} /></span>
      <input
        type="search"
        className="form-input"
        value={consulta}
        onChange={e => setConsulta(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && main) { e.preventDefault(); openHit(main) }
          if (e.key === 'Escape' && consulta) { e.preventDefault(); setConsulta('') }
        }}
        placeholder={t('Buscar ajuste')}
        aria-label={t('Buscar en Configuración')}
        autoComplete="off"
      />
    </div>
  )

  // The results, grouped by area: the area's row, and under it the fields or parts of it that matched.
  const byArea = AREAS.map(a => ({ a, hits: searchHits.filter(r => r.area === a.id) })).filter(g => g.hits.length)
  const hitList = (
    <div className="aj-resultados" role="region" aria-label={t('Resultados de la búsqueda')}>
      {searchHits.length === 0 ? (
        <p role="status" className="aj-resultados__vacio">{t('Ningún ajuste coincide con «{query}».', { query: consulta.trim() })}</p>
      ) : (
        <>
          <p role="status" className="solo-lector">
            {searchHits.length === 1 ? t('1 resultado') : t('{n} resultados', { n: searchHits.length })}
          </p>
          <ul className="aj-lista placeholder-card">
            {byArea.map(({ a, hits }) => {
              const own = hits.find(r => !r.anchor && !r.part)
              const fields = hits.filter(r => r !== own)
              return (
                <li key={a.id}>
                  <a href={pathOf(a.id)} className={`aj-fila-area${own && own === main ? ' aj-fila-area--principal' : ''}`}
                    onClick={e => ownClick(e, () => openHit(own ?? { area: a.id, text: a.title, anchor: null }))}>
                    <span className="aj-fila-area__icono" aria-hidden>{a.icon(18)}</span>
                    <span className="aj-fila-area__texto">
                      <span className="aj-fila-area__nombre">{a.title}</span>
                      <span className="aj-fila-area__datos">{GROUPS.find(g => g.id === a.group)?.title}</span>
                    </span>
                    <Chevron />
                  </a>
                  {fields.length > 0 && (
                    <ul className="aj-resultados__campos" aria-label={t('En {area}', { area: a.title })}>
                      {fields.map((r, i) => (
                        <li key={i}>
                          <a href={pathOf(a.id)} className={`aj-resultado${r === main ? ' aj-resultado--principal' : ''}`}
                            onClick={e => ownClick(e, () => openHit(r))}>
                            <span className="aj-resultado__texto">{r.text}</span>
                            {r === main && <kbd className="aj-resultado__tecla" aria-hidden>{t('Intro')}</kbd>}
                            <Chevron />
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </div>
  )

  // What uploads can't do without, by the saved settings: the first-run path.
  const missing = missingForUpload(form.settings)

  const renderArea = (id: string, contenido: ReactNode) => {
    const isOpen = area === id
    if (MOUNTED_ON_OPEN.has(id) && !isOpen && !opened.has(id)) return null
    // While a restore is applied or read back, or a combined save goes, the form's fields are out of reach.
    const areaLocked = locked && !WITHOUT_FORM.has(id) || (restoring || form.reloading) && LOCKED_BY_RESTORE.has(id)
    return (
      <div key={id} data-area={id} data-seccion={id} id={`aj-area-${id}`} className="aj-area" role="region"
        hidden={!isOpen || searching} tabIndex={-1} aria-label={BY_ID.get(id)?.title}
        inert={areaLocked} aria-busy={areaLocked || undefined}>
        {WITHOUT_FORM.has(id) || formReady ? contenido : formPending}
      </div>
    )
  }

  // An overview row: a link named by its area alone; its state, unsaved mark and facts describe it.
  const areaRow = (a: AreaDef) => {
    const r = summaries.get(a.id)!
    const base = `aj-fila-${a.id}`
    const describe = [r.status && `${base}-estado`, unsaved.has(a.id) && `${base}-cambios`, r.facts && `${base}-datos`].filter(Boolean).join(' ')
    return (
      <li key={a.id}>
        <a href={pathOf(a.id)} className="aj-fila-area" onClick={e => ownClick(e, () => openArea(a.id))}
          aria-labelledby={`${base}-nombre`} aria-describedby={describe || undefined}>
          <span className="aj-fila-area__icono" aria-hidden>{a.icon(18)}</span>
          <span className="aj-fila-area__texto">
            <span className="aj-fila-area__cabeza">
              <span className="aj-fila-area__nombre" id={`${base}-nombre`}>{a.title}</span>
              {unsaved.has(a.id) && <span className="aj-sin-guardar" id={`${base}-cambios`}>{t('Sin guardar')}</span>}
              {r.status && <Pill {...r.status} id={`${base}-estado`} />}
            </span>
            {r.facts && <span className="aj-fila-area__datos" id={`${base}-datos`}>{r.facts}</span>}
          </span>
          <Chevron />
        </a>
      </li>
    )
  }

  return (
    <div ref={raiz} className="aj-ajustes aj-config">
      {/* ----- overview ----- */}
      <div className="aj-resumen" hidden={!!area}>
        {searchBox('aj-buscador--resumen')}
        {searching ? hitList : (
          <>
            {/* The settings could not be read: said once here, and every area that doesn't need them still opens. */}
            {form.errorCarga && <div className="aj-pendiente aj-resumen__error">{formPending}</div>}
            {missing.length > 0 && (
              <div className="aj-pendiente">
                <p className="aj-pendiente__texto" role="status">
                  {missing.length === 1 ? t('Falta un ajuste para poder subir.') : t('Faltan {n} ajustes para poder subir.', { n: missing.length })}
                </p>
                <span className="aj-pendiente__acciones">
                  {missing.map(id => (
                    <a key={id} href={pathOf(id)} className="btn btn-secondary btn-sm" onClick={e => ownClick(e, () => openArea(id))}>{WHAT_IS_MISSING[id]()}</a>
                  ))}
                </span>
              </div>
            )}
            <div className="aj-resumen__grupos">
              {COLUMNS.map((col, i) => <div key={i} className="aj-resumen__columna">{GROUPS.filter(g => col.includes(g.id)).map(g => (
                <section key={g.id} className="aj-resumen__grupo" aria-labelledby={`aj-grupo-${g.id}`}>
                  <h2 className="aj-resumen__titulo" id={`aj-grupo-${g.id}`}>{g.title}</h2>
                  <ul className="aj-lista placeholder-card">
                    {AREAS.filter(a => a.group === g.id).map(areaRow)}
                  </ul>
                </section>
              ))}</div>)}
            </div>
          </>
        )}
      </div>

      {/* ----- one area ----- */}
      <div className="aj-detalle" hidden={!area}>
        <aside ref={lateral} className="aj-lateral">
          {searchBox('aj-buscador--lateral')}
          {/* On a narrow screen the list is this native picker instead, with the same groups and what each lacks. */}
          <label className="aj-lateral__selector">
            <span className="solo-lector">{t('Áreas de Configuración')}</span>
            <select className="form-input form-select" value={area ?? ''}
              onChange={e => { if (e.target.value) { keepFocus.current = true; openArea(e.target.value) } else onArea(null) }}>
              <option value="">{t('Vista general')}</option>
              {GROUPS.map(g => (
                <optgroup key={g.id} label={g.title}>
                  {AREAS.filter(a => a.group === g.id).map(a => {
                    const note = [flagOf(a.id)?.text, unsaved.has(a.id) ? t('sin guardar') : null].filter(Boolean).join(', ')
                    return <option key={a.id} value={a.id}>{note ? t('{nombre} ({estado})', { nombre: a.title, estado: note }) : a.title}</option>
                  })}
                </optgroup>
              ))}
            </select>
          </label>
          <nav className="aj-lateral__nav" aria-label={t('Áreas de Configuración')}>
            {GROUPS.map(g => (
              <div key={g.id} className="aj-lateral__grupo" role="group" aria-labelledby={`aj-lateral-${g.id}`}>
                <p className="aj-lateral__titulo" id={`aj-lateral-${g.id}`}>{g.title}</p>
                <ul className="aj-lista aj-lateral__lista placeholder-card">
                  {AREAS.filter(a => a.group === g.id).map(a => {
                    // The open area's state, good or missing, is in its own header: its row doesn't repeat it.
                    const flag = a.id === area ? null : flagOf(a.id)
                    const quiet = quietStateOf(a.id)
                    // Named by the area alone; its unsaved ring and its state (pill, or quiet line while it shows) describe it.
                    const base = `aj-lateral-${a.id}`
                    const describe = [unsaved.has(a.id) && `${base}-cambios`, (flag || quiet && !hiddenQuiet.has(a.id)) && `${base}-estado`].filter(Boolean).join(' ')
                    return (
                      <li key={a.id}>
                        <a href={pathOf(a.id)} className={`aj-lateral__enlace${a.id === area ? ' activa' : ''}`}
                          aria-current={a.id === area ? 'page' : undefined} onClick={e => ownClick(e, () => openArea(a.id))}
                          aria-labelledby={`${base}-nombre`} aria-describedby={describe || undefined}
                          onMouseEnter={e => showFullName(e.currentTarget, a.title)}>
                          <span className="aj-lateral__icono" aria-hidden>{a.icon(16)}</span>
                          {/* The name stays on one line with its unsaved ring; a pill (what is missing) drops under it when
                              the two don't fit, a quiet state is left out instead (ajustes.css, `aj-lateral__linea`). */}
                          <span className="aj-lateral__texto">
                            <span className="aj-lateral__linea">
                              <span className="aj-lateral__cabeza">
                                <span className="aj-lateral__nombre" id={`${base}-nombre`}>{a.title}</span>
                                {unsaved.has(a.id) && <span className="aj-lateral__cambio" id={`${base}-cambios`} role="img" aria-label={t('Sin guardar')} title={t('Sin guardar')} />}
                              </span>
                              {quiet && <span className={`aj-lateral__estado aj-lateral__estado--${quiet.tone}`} id={`${base}-estado`} data-state-of={a.id}>{quiet.text}</span>}
                            </span>
                            {flag && <span className={`aj-lateral__marca aj-estado aj-estado--${flag.tone}`} id={`${base}-estado`}>{flag.text}</span>}
                          </span>
                        </a>
                      </li>
                    )
                  })}
                </ul>
              </div>
            ))}
          </nav>
        </aside>

        <div className="aj-detalle__principal">
          <nav className="aj-migas" aria-label={t('Estás en')}>
            <a href={pathOf(null)} className="aj-migas__inicio" onClick={e => ownClick(e, () => onArea(null))}>{t('Vista general')}</a>
            <Chevron />
            <span aria-current="page">{current?.title}</span>
          </nav>
          {searching && hitList}
          <FieldLayoutContext.Provider value="row">
            {renderArea('emuwarez', <EmuwarezCard form={form} />)}
            {renderArea('otros-trackers', <OtrosTrackersCard form={form} />)}
            {renderArea('tmdb', <TmdbCard form={form} />)}
            {renderArea('qbittorrent', <QbitCard form={form} />)}
            {renderArea('asistente-ia', <AiCard open={area === 'asistente-ia'} />)}
            {renderArea('subida', <UploadCard form={form} active={area === 'subida' && !searching} />)}
            {renderArea('proveedores-video', <ProveedoresVideoCard form={form} />)}
            {renderArea('proveedores-imagenes', <ProveedoresImagenesCard form={form} />)}
            {renderArea('biblioteca', <><LibraryUseCard form={form} /><BibliotecaCard form={form} /></>)}
            {renderArea('notificaciones', <NotificationsTab key={restores} initialSettings={restores ? null : form.settings} onExposeSave={setNotif} onSaved={(saved: SettingsData) => form.setSettings(prev => prev && { ...prev, ...notificationFields(saved) })} />)}
            {renderArea('interfaz', <InterfaceCard form={form} />)}
            {renderArea('cuenta', <><AccountCard /><SessionsCard /></>)}
            {renderArea('widget', <WidgetCard />)}
            {renderArea('mcp', <McpCard open={area === 'mcp'} />)}
            {/* Remounted after a restore (key): its path mappings editor then reads the restored rules. */}
            {renderArea('diagnostico', <>
              <AreaHeader title={t('Diagnóstico')} icon={<IconoComprobar size={18} />}
                description={t('La versión, las comprobaciones del entorno, la base de datos y el informe para abrir un issue.')} />
              <DiagnosticsTab key={restores} status={status} statusError={statusError} onRefresh={onRefreshStatus} active={area === 'diagnostico'} />
            </>)}
            {renderArea('backup', <>
              <AreaHeader title="Backup" icon={<IconoGuardar size={18} />}
                description={t('Copias de la configuración: crearlas, descargarlas y restaurarlas.')} />
              <BackupTab status={status} onRefresh={onRefreshStatus} onRestoring={onRestoring} onRestored={afterRestore} unsavedChanges={configDirty || notifDirty} />
            </>)}
          </FieldLayoutContext.Provider>
        </div>
      </div>

      {showBar && (
        <BarraGuardado
          resumen={barSummary}
          guardando={form.saving || !!notif?.saving}
          deshabilitado={form.reloading || restoring}
          onGuardar={() => { void save() }}
          onDescartar={configDirty || notifDirty ? discard : undefined}
        />
      )}
    </div>
  )
}
