import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import type { MaintenanceStatus } from '../../api/maintenance'
import type { SettingsData } from '../../api/settings'
import { ErrorDeCarga } from './ErrorDeCarga'
import { DisposicionCampoContext, Pastilla, type TonoEstado } from './Campo'
import { useConfigForm, type ConfigForm } from './config/useConfigForm'
import { BarraGuardado } from './config/BarraGuardado'
import { AccountCard } from './config/AccountCard'
import { SessionsCard } from './config/SessionsCard'
import { WidgetCard } from './config/WidgetCard'
import { EmuwarezCard } from './config/EmuwarezCard'
import { OtrosTrackersCard } from './config/OtrosTrackersCard'
import { TmdbCard } from './config/TmdbCard'
import { QbitCard, estadoQbit, qbitConfigurado } from './config/QbitCard'
import { ProveedoresVideoCard } from './config/ProveedoresVideoCard'
import { ProveedoresImagenesCard } from './config/ProveedoresImagenesCard'
import { BibliotecaCard } from './config/BibliotecaCard'
import { SubidaCard, BibliotecaUsoCard, InterfazCard, THEME_LABELS } from './config/OtrosCard'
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
import { tamanoUi } from '../../utils/uiScale'
import { formatBytes, formatDate, formatPorcentaje } from '../../utils/format'
import { desplazarAlContenedor } from '../../utils/desplazar'
import { LANGUAGES, t } from '../../i18n'

// ---------- The areas ----------
// Configuración is an overview of every area with its live state, and one focused page per area. The four old tabs
// (Configuración, Notificaciones, Diagnóstico, Backup) and the catch-all «Otros» card became areas of the same list.
// `palabras` are terms the search also accepts though they are not written on the page.

type GrupoId = 'conexiones' | 'subida' | 'instalacion' | 'mantenimiento'

interface AreaDef { id: string; titulo: string; grupo: GrupoId; palabras?: string; icono: (size: number) => ReactNode }

const IconoPantalla = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4" />
  </svg>
)
const IconoVideo = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden>
    <rect x="2.5" y="5" width="19" height="14" rx="2.5" stroke="currentColor" strokeWidth="1.6" />
    <path d="M10 9.2v5.6l4.5-2.8z" fill="currentColor" />
  </svg>
)
const IconoWidget = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" />
    <rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" />
  </svg>
)

const GRUPOS: { id: GrupoId; titulo: string }[] = [
  { id: 'conexiones', titulo: t('Conexiones') },
  { id: 'subida', titulo: t('Subida y biblioteca') },
  { id: 'instalacion', titulo: t('Esta instalación') },
  { id: 'mantenimiento', titulo: t('Mantenimiento') },
]

// The overview in two columns, each a fixed pair of groups so neither column jumps when one grows.
const COLUMNAS: GrupoId[][] = [['conexiones', 'subida'], ['instalacion', 'mantenimiento']]

const AREAS: AreaDef[] = [
  { id: 'emuwarez', titulo: 'eMuwarez', grupo: 'conexiones', palabras: t('clave api key token tracker usuario'), icono: s => <ServiceIcon type="emu" size={s} /> },
  { id: 'otros-trackers', titulo: t('Otros trackers'), grupo: 'conexiones', palabras: t('clave api key tracker'), icono: s => <IconoEnchufe size={s} /> },
  { id: 'tmdb', titulo: 'TMDb', grupo: 'conexiones', palabras: t('clave api key token pais'), icono: s => <ServiceIcon type="tmdb" size={s} /> },
  { id: 'qbittorrent', titulo: 'qBittorrent', grupo: 'conexiones', palabras: t('cliente torrent seeding qui'), icono: s => <ServiceIcon type="qbittorrent" size={s} /> },
  { id: 'subida', titulo: t('Subida'), grupo: 'subida', palabras: t('pistas remux reflink capturas paralelo plantilla logo'), icono: s => <IconoSubida size={s} /> },
  { id: 'proveedores-video', titulo: t('Proveedores de vídeo'), grupo: 'subida', palabras: t('plataformas streaming source'), icono: s => <IconoVideo size={s} /> },
  { id: 'proveedores-imagenes', titulo: t('Proveedores de imágenes'), grupo: 'subida', palabras: t('capturas screenshots clave api key imgbox imgbb ptpimg pixhost'), icono: s => <ServiceIcon type="imghost" size={s} /> },
  { id: 'biblioteca', titulo: t('Biblioteca'), grupo: 'subida', palabras: t('rutas permitidas carpeta grupos excluidos especiales'), icono: s => <IconoLibros size={s} /> },
  { id: 'notificaciones', titulo: t('Notificaciones'), grupo: 'instalacion', palabras: t('discord telegram campana avisos webhook'), icono: s => <IconoCampana size={s} /> },
  { id: 'interfaz', titulo: t('Interfaz'), grupo: 'instalacion', palabras: t('tema idioma tamaño colores'), icono: s => <IconoPantalla size={s} /> },
  { id: 'cuenta', titulo: t('Cuenta'), grupo: 'instalacion', palabras: t('usuario contrasena password sesiones'), icono: s => <IconoUsuario size={s} /> },
  { id: 'widget', titulo: t('Widget para Homepage'), grupo: 'instalacion', palabras: t('clave token'), icono: s => <IconoWidget size={s} /> },
  { id: 'diagnostico', titulo: t('Diagnóstico'), grupo: 'mantenimiento', palabras: t('version comprobaciones base de datos informe de fallo rutas'), icono: s => <IconoComprobar size={s} /> },
  { id: 'backup', titulo: 'Backup', grupo: 'mantenimiento', palabras: t('copia de seguridad restaurar'), icono: s => <IconoGuardar size={s} /> },
]
const POR_ID = new Map(AREAS.map(a => [a.id, a]))

// Diagnóstico and Backup are mounted only while open (see SOLO_ABIERTAS), so the search can't read them: these are
// their parts, by the title of the card that holds each one, with the words that find it.
const APARTADOS: { area: string; titulo: string; palabras: string }[] = [
  { area: 'diagnostico', titulo: t('Versión'), palabras: t('version actualizacion novedades') },
  { area: 'diagnostico', titulo: t('Comprobaciones'), palabras: t('entorno uploadrr mediainfo carpeta de subidas') },
  { area: 'diagnostico', titulo: t('Informe de fallo'), palabras: t('issue error github copiar') },
  { area: 'diagnostico', titulo: t('Base de datos'), palabras: t('vacuum integridad fragmentacion sqlite') },
  { area: 'diagnostico', titulo: t('Mapeo de rutas (biblioteca remota)'), palabras: t('radarr sonarr ruta local remota') },
  { area: 'diagnostico', titulo: t('Inventario de configuración'), palabras: t('archivos directorio config') },
  { area: 'backup', titulo: t('Crear backup'), palabras: t('copia de seguridad descargar') },
  { area: 'backup', titulo: t('Restaurar backup'), palabras: t('copia de seguridad recuperar subir') },
]

// Old section ids (the jump from the upload wizard, links, the former tabs) that now live in another area.
const ALIAS: Record<string, string> = {
  otros: 'subida', avanzado: 'biblioteca', sesiones: 'cuenta', notifications: 'notificaciones', diagnostics: 'diagnostico',
}

/** The area an id (or an old section id) opens, or null if there is none. */
export function areaValida(id: string | null | undefined): string | null {
  if (!id) return null
  const real = ALIAS[id] ?? id
  return POR_ID.has(real) ? real : null
}

// The form's fields (its signature keys) by the area that shows them: an area with one of them changed says so.
const CAMPOS_AREA: Record<string, string> = {
  tags: 'emuwarez', gruposPR: 'emuwarez', gruposAnon: 'emuwarez', emuUsername: 'emuwarez', sinGrupo: 'emuwarez', newEmuKey: 'emuwarez',
  marcasTrackers: 'otros-trackers',
  newKey: 'tmdb', region: 'tmdb',
  qbitUrl: 'qbittorrent', qbitPublicUrl: 'qbittorrent', qbitTag: 'qbittorrent', qbitUser: 'qbittorrent', qbitPass: 'qbittorrent',
  qbitQui: 'qbittorrent', quitarQui: 'qbittorrent', quitarQbitPass: 'qbittorrent',
  imgEnabled: 'proveedores-imagenes', providerOrder: 'proveedores-video',
  modoDePistas: 'subida', addLogo: 'subida', plantillaDescripcion: 'subida', sinCopiasReflink: 'subida',
  capturasPorCapitulo: 'subida', uploadMaxConcurrent: 'subida',
  ignoreSpecials: 'biblioteca', sourceEngine: 'biblioteca', excludeGroups: 'biblioteca', excludedGroups: 'biblioteca',
  sincronizarAlVolver: 'biblioteca', recentLimit: 'biblioteca', allowedRoots: 'biblioteca',
  uiLanguage: 'interfaz',
}
const areaDeCampo = (k: string) => (k.startsWith('trackerKey:') || k.startsWith('clearTrackerKey:') ? 'otros-trackers' : CAMPOS_AREA[k])

// Areas mounted only while open: they ask the server for things (checks, the backup list) that nobody needs
// before looking. The rest stay mounted, hidden, so their unsaved edits survive hopping between areas and the
// search can read them.
const SOLO_ABIERTAS = new Set(['diagnostico', 'backup'])

// Without accents and dots: «nobs» finds N.O.B.S.
const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').replace(/\./g, '').toLowerCase().trim()
const limpio = (texto: string | null | undefined) => (texto ?? '').replace(/\s+/g, ' ').trim()

// A node's own words, without the «?» of its help button, a state pill («Configurado») or anything else that is a
// button or hidden.
function textoPropio(n: Element): string {
  const copia = n.cloneNode(true) as Element
  copia.querySelectorAll('button, [aria-hidden="true"], .aj-estado, .aj-estado-secreto').forEach(b => b.remove())
  return limpio(copia.textContent)
}

// What the search reads from a mounted area: labels, group titles, tracker rows, event rows, descriptions and buttons.
const BUSCABLE = 'label, .form-label, .aj-grupo__titulo, .aj-tracker__cabecera, tbody th, .form-hint, .aj-cab__desc, button'

// One search hit: an area (no `ancla` nor `apartado`), a field of a mounted area (`ancla`), or a card of an area that
// is not mounted (`apartado`, the card's title).
export interface Resultado { area: string; texto: string; ancla: HTMLElement | null; apartado?: string }

// The field a matching node belongs to: its form row (by its label), tracker row (by the tracker's name alone, not
// its state) or event row.
function campoDe(n: HTMLElement): { texto: string; ancla: HTMLElement } {
  const fila = n.closest<HTMLElement>('.form-group, .aj-tracker, tr')
  if (fila?.matches('.aj-tracker')) return { texto: fila.dataset.nombre ?? textoPropio(fila), ancla: fila }
  const etiqueta = fila?.matches('tr') ? fila.querySelector('th') : fila?.querySelector('.form-label')
  if (fila && etiqueta) return { texto: textoPropio(etiqueta), ancla: fila }
  return { texto: limpio(n.getAttribute('aria-label')) || textoPropio(n), ancla: n }
}

/** Searches Configuración: every area whose name or words match, and under it the fields of the areas mounted in
 *  `raiz` and the parts of those that are not. In the areas' order. */
export function buscarAjustes(consulta: string, raiz: ParentNode | null): Resultado[] {
  const q = normalizar(consulta)
  if (!q) return []
  const lista: Resultado[] = []
  const vistos = new Set<string>()
  const poner = (r: Resultado) => {
    const clave = `${r.area}|${normalizar(r.texto)}`
    if (!r.texto || vistos.has(clave)) return false
    vistos.add(clave)
    lista.push(r)
    return true
  }
  for (const a of AREAS) {
    if (normalizar(`${a.titulo} ${a.palabras ?? ''}`).includes(q)) poner({ area: a.id, texto: a.titulo, ancla: null })
    for (const p of APARTADOS) {
      if (p.area === a.id && normalizar(`${p.titulo} ${p.palabras}`).includes(q)) poner({ area: a.id, texto: p.titulo, ancla: null, apartado: p.titulo })
    }
    const nodo = raiz?.querySelector<HTMLElement>(`[data-area="${a.id}"]`)
    if (!nodo) continue
    let cuenta = 0
    for (const n of nodo.querySelectorAll<HTMLElement>(BUSCABLE)) {
      if (cuenta >= 6) break
      if (!normalizar(`${n.textContent ?? ''} ${n.getAttribute('aria-label') ?? ''}`).includes(q)) continue
      // A match in the area's header (its title or what it is for) is the area itself.
      const campo = n.closest('.aj-cab') ? { texto: a.titulo, ancla: null } : campoDe(n)
      if (poner({ area: a.id, ...campo })) cuenta++
    }
  }
  return lista.slice(0, 40)
}

/** What Enter opens: the most specific hit. A field or part named by the search wins over one found by its help text,
 *  and an area named by it too: first a field or part with that very name, then an area with it, then a field or part
 *  whose name starts with it, then such an area; otherwise the first field or part, or the first area. */
export function resultadoPrincipal(resultados: Resultado[], consulta = ''): Resultado | undefined {
  const q = normalizar(consulta)
  const concretos = resultados.filter(r => r.ancla || r.apartado)
  if (q) {
    const nombre = (r: Resultado) => normalizar(r.texto)
    const areas = resultados.filter(r => !r.ancla && !r.apartado)
    const elegido = concretos.find(r => nombre(r) === q)
      ?? areas.find(r => nombre(r) === q)
      ?? concretos.find(r => nombre(r).startsWith(q))
      ?? areas.find(r => nombre(r).startsWith(q))
    if (elegido) return elegido
  }
  return concretos[0] ?? resultados[0]
}

interface Estado { tono: TonoEstado; texto: string }
interface Resumen { estado?: Estado; datos?: ReactNode }

function Dato({ k, children }: { k: string; children: ReactNode }) {
  return <span className="aj-dato"><span className="aj-dato__k">{k}</span> <span className="aj-dato__v">{children}</span></span>
}

/** What stops every upload today, by the saved settings and the checks the backend runs before one
 *  (`upload_checks.py`, `upload_preflight.errores_de_claves`): a tracker key, the TMDb key, at least one image host and
 *  the allowed roots. The eMuwarez key is only on it while no tracker has a key: the backend asks each upload for its
 *  own tracker's key, so with N.O.B.S's an upload there goes ahead without eMuwarez's (its own pill still says so).
 *  qBittorrent is not on it: without it the backend skips that check and the upload goes ahead, only without seeding. */
export function faltanParaSubir(s: SettingsData | null): string[] {
  if (!s) return []
  const algunTracker = !!s.emu_api_key_configured || (s.other_trackers ?? []).some(o => o.configured)
  return [
    !algunTracker && 'emuwarez',
    !s.tmdb_api_key_configured && 'tmdb',
    !(s.image_hosts_enabled ?? []).length && 'proveedores-imagenes',
    !(s.uploadrr_allowed_roots ?? []).length && 'biblioteca',
  ].filter(Boolean) as string[]
}

// The button of each missing piece in the strip: what to set, not only where.
const QUE_FALTA: Record<string, () => string> = {
  // Any tracker's key clears it (see faltanParaSubir); eMuwarez's area is where the main one goes.
  emuwarez: () => t('API key de un tracker'),
  tmdb: () => t('API key de TMDb'),
  'proveedores-imagenes': () => t('Un proveedor de imágenes'),
  biblioteca: () => t('Rutas permitidas'),
}

// The facts of a row that are still on their way: a bar the size of a line of them, and the word for a screen reader.
function Esqueleto() {
  return <span className="aj-esqueleto"><span className="solo-lector">{t('Cargando…')}</span></span>
}

// The live state of each area, from what the page already loaded (the settings, the form as typed, the maintenance
// status). An area with no state of its own says what it holds instead.
function resumenDe(id: string, form: ConfigForm, status: MaintenanceStatus | null, errorEstado: string | null): Resumen {
  const s = form.settings
  switch (id) {
    case 'emuwarez': {
      const usuario = form.emuUsername.trim()
      return {
        estado: s?.emu_api_key_configured ? { tono: 'ok', texto: t('Configurada') } : { tono: 'falta', texto: t('Sin clave') },
        datos: <>
          {usuario ? <Dato k={t('Usuario')}>{usuario}</Dato> : <span>{t('Sin tu usuario de eMuwarez')}</span>}
          <Dato k={t('Grupos')}>{form.tags.join(', ')}</Dato>
        </>,
      }
    }
    case 'otros-trackers': {
      const otros = s?.other_trackers ?? []
      const con = otros.filter(o => o.configured)
      return {
        estado: { tono: 'neutro', texto: t('{n} de {total} con clave', { n: con.length, total: otros.length }) },
        datos: con.length
          ? <span className="aj-logos">{con.map(o => <LogoTracker key={o.id} tracker={o.id} nombre={o.nombre} size={14} conNombre />)}</span>
          : t('Opcionales: sin clave no se sube a ese tracker.'),
      }
    }
    case 'tmdb': {
      const region = REGION_OPTIONS.find(o => o.value === form.region)
      return {
        estado: s?.tmdb_api_key_configured ? { tono: 'ok', texto: t('Configurada') } : { tono: 'falta', texto: t('Sin clave') },
        datos: <Dato k={t('Región')}>{region ? `${region.label} (${region.value})` : form.region || '—'}</Dato>,
      }
    }
    case 'qbittorrent': {
      // A warning, not a block: without it the backend skips its check (in yellow) and the upload goes ahead, but
      // nothing seeds. Its area header says the same (`estadoQbit`).
      if (!qbitConfigurado(form)) return { estado: estadoQbit(false), datos: t('Sin él, nada de lo que subes se siembra.') }
      const url = form.qbitUrl.trim()
      const qui = !!form.qbitQui.trim() || (!!s?.qbit_qui_configured && !form.quitarQui)
      return {
        estado: estadoQbit(true),
        datos: <>
          {url && <Dato k="URL"><code>{url}</code></Dato>}
          {form.qbitTag.trim() && <Dato k={t('Tag')}>{form.qbitTag.trim()}</Dato>}
          {qui && <Dato k={t('Proxy')}>qui</Dato>}
        </>,
      }
    }
    case 'proveedores-imagenes': {
      const disponibles = s?.image_hosts_available ?? []
      const activos = form.imgEnabled.map(h => disponibles.find(d => d.id === h)).filter(Boolean) as typeof disponibles
      const sinClave = activos.filter(h => h.needs_key && !s?.image_host_keys_configured?.includes(h.id))
      return {
        estado: !activos.length ? { tono: 'falta', texto: t('Ninguno') }
          : sinClave.length ? { tono: 'aviso', texto: t('Falta una clave') }
          : { tono: 'ok', texto: t('{n} en uso', { n: activos.length }) },
        datos: activos.length
          ? <Dato k={t('Por orden')}>{activos.map(h => h.label).join(', ')}</Dato>
          : t('Sin ninguno, la subida no arranca.'),
      }
    }
    case 'subida': {
      const modo = MODOS_PISTAS.find(m => m.value === form.modoDePistas)?.label
      return {
        datos: <>
          <Dato k={t('Pistas')}>{modo}</Dato>
          <Dato k={t('Subidas a la vez')}>{form.uploadMaxConcurrent || t('Sin límite')}</Dato>
          <Dato k={t('Capturas de packs')}>{form.capturasPorCapitulo ? t('De todos los capítulos') : t('Solo del primer capítulo')}</Dato>
        </>,
      }
    }
    case 'proveedores-video':
      return {
        datos: form.providerOrder.length
          ? <Dato k={t('Por orden')}>{form.providerOrder.slice(0, 4).join(', ')}{form.providerOrder.length > 4 ? t(' y {n} más', { n: form.providerOrder.length - 4 }) : ''}</Dato>
          : t('Ninguno en la lista.'),
      }
    case 'biblioteca': {
      const rutas = form.allowedRoots.trim()
      return {
        estado: rutas ? undefined : { tono: 'falta', texto: t('Sin rutas') },
        datos: <>
          {rutas ? <Dato k={t('Rutas')}><code>{rutas}</code></Dato> : <span>{t('Sin rutas permitidas no se sube nada.')}</span>}
          <span>{form.excludeGroups ? t('Deja fuera los grupos de otros trackers') : t('No deja fuera ningún grupo')}</span>
        </>,
      }
    }
    case 'notificaciones': {
      const canal = (nombre: string, activo: boolean | undefined) => (
        <span className={`aj-canal${activo ? ' aj-canal--on' : ''}`}>
          <span className="aj-canal__punto" aria-hidden />{nombre}
          <span className="solo-lector">{activo ? t('activado') : t('desactivado')}</span>
        </span>
      )
      return {
        datos: s ? <>
          {canal(t('Campana'), s.notify_ui_enabled)}
          {canal('Discord', s.notify_discord_enabled)}
          {canal('Telegram', s.notify_telegram_enabled)}
        </> : undefined,
      }
    }
    case 'interfaz': {
      const idioma = LANGUAGES.find(l => l.value === form.uiLanguage)?.label
      return {
        datos: <>
          <Dato k={t('Tema')}>{THEME_LABELS[currentTheme()]()}</Dato>
          <Dato k={t('Tamaño')}>{formatPorcentaje(tamanoUi())}</Dato>
          <Dato k={t('Idioma')}>{idioma}</Dato>
        </>,
      }
    }
    case 'cuenta': return { datos: t('Usuario, contraseña y sesiones abiertas.') }
    case 'widget': return { datos: t('Una clave de solo lectura para Homepage.') }
    case 'diagnostico': {
      if (errorEstado) return { datos: <span className="aj-dato--error">{t('No se pudo leer el estado.')}</span> }
      if (!status) return { datos: <Esqueleto /> }
      const db = status.database
      if (!db?.ok) return { estado: { tono: 'falta', texto: t('Error en la base') }, datos: t('Versión, comprobaciones, base de datos e informe de fallo.') }
      return {
        datos: <>
          <Dato k={t('Base de datos')}>{formatBytes(db.size_bytes)}</Dato>
          <Dato k={t('Fragmentación')}>{formatPorcentaje(db.fragmentation_pct ?? 0)}</Dato>
        </>,
      }
    }
    case 'backup': {
      if (errorEstado) return { datos: <span className="aj-dato--error">{t('No se pudo leer el estado.')}</span> }
      if (!status) return { datos: <Esqueleto /> }
      const ultima = status.latest_backup
      return {
        datos: <>
          <Dato k={t('Copias')}>{status.backups_count}</Dato>
          <Dato k={t('Última')}>{ultima ? formatDate(ultima.created_at) : t('ninguna')}</Dato>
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

const BOTON_SEGURO = 'button:not(:disabled):not(.btn-danger):not(.menores-info):not([data-sin-autofoco])'

/** An area opened by the search for its own name: its first field on screen, never a box that confirms something
 *  destructive; with no field (a list of tracker rows, the widget's key), its first button that is not destructive.
 *  Null when it has neither (the area itself takes the focus then). */
export function primerControl(area: HTMLElement | null | undefined): HTMLElement | null {
  const visible = (c: HTMLElement) => !c.closest('[hidden]') && c.closest('[data-area]') === area
  const todos = (sel: string) => [...(area?.querySelectorAll<HTMLElement>(sel) ?? [])].filter(visible)
  return todos(CONTROL).find(c => !c.matches('[data-sin-autofoco]')) ?? todos(BOTON_SEGURO)[0] ?? null
}
function destinoDelFoco(ancla: HTMLElement, esApartado: boolean): HTMLElement | null {
  const titulo = ancla.matches('.aj-grupo__titulo') ? ancla : null
  const zona = titulo ? (titulo.closest<HTMLElement>('.aj-grupo') ?? titulo) : ancla
  const seccion = esApartado || !!titulo
  const campo = zona.querySelector<HTMLElement>(CONTROL)
  let destino: HTMLElement | null = campo && !campo.matches('[data-sin-autofoco]') ? campo : null
  if (!destino && seccion && !campo) {
    destino = zona.querySelector<HTMLElement>(BOTON_SEGURO)
  }
  if (destino) return destino
  // The heading of what was found: the group's, or the card's.
  const cabecera = titulo
    ?? zona.closest('.aj-grupo')?.querySelector<HTMLElement>(':scope > .aj-grupo__titulo')
    ?? zona.closest('.placeholder-card')?.querySelector<HTMLElement>('.aj-cab__titulo')
    ?? null
  if (cabecera && !cabecera.hasAttribute('tabindex')) cabecera.tabIndex = -1
  return cabecera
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
function clicPropio(e: MouseEvent, hacer: () => void) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
  e.preventDefault()
  hacer()
}

const rutaDe = (id: string | null) => (id ? `/settings/${id}` : '/settings')

/** A side-list name cut short by its ellipsis shows the whole name on hover; one that fits gets no tooltip. Measured on
 *  hover, since the column's width changes with the window. */
export function nombreEntero(enlace: HTMLElement, titulo: string) {
  const nombre = enlace.querySelector<HTMLElement>('.aj-lateral__nombre')
  if (nombre && nombre.scrollWidth > nombre.clientWidth) enlace.title = titulo
  else enlace.removeAttribute('title')
}

// The title and purpose of an area made of several cards (Diagnóstico, Backup), above them.
function CabeceraArea({ titulo, icono, descripcion }: { titulo: string; icono: ReactNode; descripcion: string }) {
  return (
    <header className="aj-area-cab">
      <h2 className="aj-area-cab__titulo"><span className="aj-area-cab__icono" aria-hidden>{icono}</span>{titulo}</h2>
      <p className="aj-area-cab__desc">{descripcion}</p>
    </header>
  )
}

// ---------- The page ----------

export function ConfigTab({ area, onArea, status, errorEstado = null, onRefreshStatus, seccionPedida = null, onSeccionAtendida }: {
  area: string | null
  onArea: (id: string | null) => void
  status: MaintenanceStatus | null
  // Why the maintenance status could not be read, if it couldn't: the rows that show it say so.
  errorEstado?: string | null
  onRefreshStatus: () => void
  // La sección a la que saltar en cuanto se pinte el formulario (se pidió desde otra pantalla).
  seccionPedida?: string | null
  onSeccionAtendida?: () => void
}) {
  const form = useConfigForm()

  if (form.loading) return <p className="aj-cargando">{t('Cargando…')}</p>
  if (form.errorCarga) {
    return (
      <div className="aj-cargando">
        <ErrorDeCarga mensaje={t('No se pudo cargar la configuración: {error}', { error: form.errorCarga })} onReintentar={form.reintentar} />
      </div>
    )
  }
  return (
    <Ajustes form={form} area={area} onArea={onArea} status={status} errorEstado={errorEstado} onRefreshStatus={onRefreshStatus}
      seccionPedida={seccionPedida} onSeccionAtendida={onSeccionAtendida} />
  )
}

function Ajustes({ form, area, onArea, status, errorEstado, onRefreshStatus, seccionPedida, onSeccionAtendida }: {
  form: ConfigForm
  area: string | null
  onArea: (id: string | null) => void
  status: MaintenanceStatus | null
  errorEstado: string | null
  onRefreshStatus: () => void
  seccionPedida: string | null | undefined
  onSeccionAtendida?: () => void
}) {
  const raiz = useRef<HTMLDivElement>(null)
  const [consulta, setConsulta] = useState('')
  const [resultados, setResultados] = useState<Resultado[]>([])
  const [notif, setNotif] = useState<SaveExpose | null>(null)
  // The overview names the theme in use, which the picker (or another tab) changes without a save.
  const [, setTema] = useState(currentTheme)
  useEffect(() => onThemeChange(setTema), [])
  // The field (or card title) a search result or a failed save points at, focused once its area is on screen.
  const pendiente = useRef<HTMLElement | string | null>(null)
  // An area chosen in the narrow-screen picker keeps the focus on the picker: with the keyboard, each arrow press
  // changes it, and moving the focus away would leave the next areas out of reach.
  const conservarFoco = useRef(false)
  // An area opened from the search by its own name: its first control takes the focus, not the area.
  const alPrimerControl = useRef(false)
  // The area open before the current one: back on the overview, its row takes the focus again.
  const anterior = useRef<string | null>(area)

  // ----- search: reads the mounted areas, so it finds a field whatever area is open -----
  useEffect(() => { setResultados(buscarAjustes(consulta, raiz.current)) }, [consulta])

  // ----- opening an area, and the field a result points at -----
  function enfocarPendiente(id: string) {
    requestAnimationFrame(() => {
      const contenedor = raiz.current?.querySelector<HTMLElement>(`[data-area="${id}"]`)
      const objetivo = pendiente.current
      pendiente.current = null
      const conservar = conservarFoco.current
      conservarFoco.current = false
      const alPrimero = alPrimerControl.current
      alPrimerControl.current = false
      // A part of an area mounted just now: its card, found by its title.
      const ancla = typeof objetivo === 'string'
        ? [...(contenedor?.querySelectorAll<HTMLElement>('.aj-cab__titulo') ?? [])]
          .find(h => normalizar(h.textContent ?? '').startsWith(normalizar(objetivo)))?.closest<HTMLElement>('.placeholder-card') ?? null
        : objetivo
      if (!ancla) {
        if (conservar) return
        const primero = alPrimero ? primerControl(contenedor) : null
        if (primero) {
          primero.focus({ preventScroll: true })
          desplazarAlContenedor(primero, { block: 'nearest', behavior: 'auto' })
        } else contenedor?.focus({ preventScroll: true })
        return
      }
      // A match inside a collapsed tracker row opens that row first.
      const cuerpo = ancla.closest<HTMLElement>('.aj-tracker__cuerpo[hidden]')
      if (cuerpo) raiz.current?.querySelector<HTMLButtonElement>(`[aria-controls="${cuerpo.id}"]`)?.click()
      // A tracker's own row opens too: what you look for there is its key.
      if (ancla.matches('.aj-tracker:not(.aj-tracker--open)')) ancla.querySelector<HTMLButtonElement>('.aj-tracker__cabecera')?.click()
      requestAnimationFrame(() => {
        ancla.classList.add('aj-coincide')
        const reducido = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
        desplazarAlContenedor(ancla, { block: 'center', behavior: reducido ? 'auto' : 'smooth' })
        const destino = destinoDelFoco(ancla, typeof objetivo === 'string')
        if (destino) destino.focus({ preventScroll: true })
        else contenedor?.focus({ preventScroll: true })
        window.setTimeout(() => ancla.classList.remove('aj-coincide'), 2400)
      })
    })
  }

  function abrir(id: string, ancla: HTMLElement | string | null = null) {
    pendiente.current = ancla
    setConsulta('')
    if (id !== area) onArea(id)
    else enfocarPendiente(id)
  }
  const abrirResultado = (r: Resultado) => {
    if (!r.ancla && !r.apartado) alPrimerControl.current = true
    abrir(r.area, r.ancla ?? r.apartado ?? null)
  }

  // After the area changes: back to the top of the page, then the field a search result asked for. Back on the
  // overview, the row of the area you were in takes the focus, unless the focus is somewhere else on purpose (the
  // main menu's «Configuración»).
  useEffect(() => {
    document.querySelector('.aj-cuerpo')?.scrollTo?.({ top: 0 })
    const venia = anterior.current
    anterior.current = area
    if (area) { enfocarPendiente(area); return }
    if (!venia) return
    requestAnimationFrame(() => {
      const activo = document.activeElement
      if (activo && activo !== document.body && !raiz.current?.contains(activo)) return
      raiz.current?.querySelector<HTMLElement>(`.aj-resumen__grupos a[href="${rutaDe(venia)}"]`)?.focus()
    })
  }, [area])

  // A jump asked from another screen (the upload wizard's «Arreglar»): straight to its area.
  useEffect(() => {
    if (!seccionPedida) return
    const id = areaValida(seccionPedida)
    if (id) abrir(id)
    onSeccionAtendida?.()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al llegar una petición
  }, [seccionPedida])

  // ----- the one save bar for every area -----
  const configSucio = form.cambios > 0
  const notifSucio = !!notif?.dirty
  async function guardar() {
    if (notifSucio) notif?.onSave()
    if (!configSucio) return
    await form.handleSave()
    // A field that failed validation in an area that is not open: open it, so the focus lands on it.
    requestAnimationFrame(() => {
      const campo = raiz.current?.querySelector<HTMLElement>('[data-area] [aria-invalid="true"]')
      const suya = campo?.closest<HTMLElement>('[data-area]')
      if (campo && suya?.hidden && suya.dataset.area) {
        pendiente.current = campo.closest<HTMLElement>('.form-group')
        onArea(suya.dataset.area)
      }
    })
  }
  // «Descartar» drops every unsaved change the bar counts: the shared form's and the notifications'.
  function descartar() {
    if (configSucio) form.descartar()
    if (notifSucio) notif?.onDiscard?.()
  }
  const n = form.cambios
  const resumenBarra = configSucio && notifSucio
    ? (n === 1 ? t('1 campo y las notificaciones han cambiado') : t('{n} campos y las notificaciones han cambiado', { n }))
    : configSucio ? (n === 1 ? t('1 campo ha cambiado') : t('{n} campos han cambiado', { n }))
    : t('Las notificaciones han cambiado')

  const sinGuardar = useMemo(() => {
    const ids = new Set(form.cambiados.map(areaDeCampo).filter(Boolean))
    if (notifSucio) ids.add('notificaciones')
    return ids
  }, [form.cambiados, notifSucio])

  const resumenes = new Map(AREAS.map(a => [a.id, resumenDe(a.id, form, status, errorEstado)]))
  // The side list and the area picker flag only what needs doing: something missing or a warning.
  const marcaDe = (id: string) => {
    const e = resumenes.get(id)?.estado
    return e && (e.tono === 'falta' || e.tono === 'aviso') ? e : null
  }

  const actual = area ? POR_ID.get(area) : undefined
  const buscando = consulta.trim() !== ''
  const principal = resultadoPrincipal(resultados, consulta)

  const buscador = (clase: string) => (
    <div className={`aj-buscador ${clase}`}>
      <span className="aj-buscador__icono" aria-hidden><IconoBuscar size={15} /></span>
      <input
        type="search"
        className="form-input"
        value={consulta}
        onChange={e => setConsulta(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && principal) { e.preventDefault(); abrirResultado(principal) }
          if (e.key === 'Escape' && consulta) { e.preventDefault(); setConsulta('') }
        }}
        placeholder={t('Buscar ajuste')}
        aria-label={t('Buscar en Configuración')}
        autoComplete="off"
      />
    </div>
  )

  // The results, grouped by area: the area's row, and under it the fields or parts of it that matched.
  const porArea = AREAS.map(a => ({ a, hits: resultados.filter(r => r.area === a.id) })).filter(g => g.hits.length)
  const listaResultados = (
    <div className="aj-resultados" role="region" aria-label={t('Resultados de la búsqueda')}>
      {resultados.length === 0 ? (
        <p role="status" className="aj-resultados__vacio">{t('Ningún ajuste coincide con «{query}».', { query: consulta.trim() })}</p>
      ) : (
        <>
          <p role="status" className="solo-lector">
            {resultados.length === 1 ? t('1 resultado') : t('{n} resultados', { n: resultados.length })}
          </p>
          <ul className="aj-lista placeholder-card">
            {porArea.map(({ a, hits }) => {
              const propia = hits.find(r => !r.ancla && !r.apartado)
              const campos = hits.filter(r => r !== propia)
              return (
                <li key={a.id}>
                  <a href={rutaDe(a.id)} className={`aj-fila-area${propia && propia === principal ? ' aj-fila-area--principal' : ''}`}
                    onClick={e => clicPropio(e, () => abrirResultado(propia ?? { area: a.id, texto: a.titulo, ancla: null }))}>
                    <span className="aj-fila-area__icono" aria-hidden>{a.icono(18)}</span>
                    <span className="aj-fila-area__texto">
                      <span className="aj-fila-area__nombre">{a.titulo}</span>
                      <span className="aj-fila-area__datos">{GRUPOS.find(g => g.id === a.grupo)?.titulo}</span>
                    </span>
                    <Chevron />
                  </a>
                  {campos.length > 0 && (
                    <ul className="aj-resultados__campos" aria-label={t('En {area}', { area: a.titulo })}>
                      {campos.map((r, i) => (
                        <li key={i}>
                          <a href={rutaDe(a.id)} className={`aj-resultado${r === principal ? ' aj-resultado--principal' : ''}`}
                            onClick={e => clicPropio(e, () => abrirResultado(r))}>
                            <span className="aj-resultado__texto">{r.texto}</span>
                            {r === principal && <kbd className="aj-resultado__tecla" aria-hidden>{t('Intro')}</kbd>}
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
  const faltan = faltanParaSubir(form.settings)

  const pintarArea = (id: string, contenido: ReactNode) => {
    const abierta = area === id
    if (SOLO_ABIERTAS.has(id) && !abierta) return null
    return (
      <div key={id} data-area={id} data-seccion={id} id={`aj-area-${id}`} className="aj-area" role="region"
        hidden={!abierta || buscando} tabIndex={-1} aria-label={POR_ID.get(id)?.titulo}>
        {contenido}
      </div>
    )
  }

  // An overview row: a link named by its area alone; its state, unsaved mark and facts describe it.
  const filaArea = (a: AreaDef) => {
    const r = resumenes.get(a.id)!
    const base = `aj-fila-${a.id}`
    const describe = [r.estado && `${base}-estado`, sinGuardar.has(a.id) && `${base}-cambios`, r.datos && `${base}-datos`].filter(Boolean).join(' ')
    return (
      <li key={a.id}>
        <a href={rutaDe(a.id)} className="aj-fila-area" onClick={e => clicPropio(e, () => abrir(a.id))}
          aria-labelledby={`${base}-nombre`} aria-describedby={describe || undefined}>
          <span className="aj-fila-area__icono" aria-hidden>{a.icono(18)}</span>
          <span className="aj-fila-area__texto">
            <span className="aj-fila-area__cabeza">
              <span className="aj-fila-area__nombre" id={`${base}-nombre`}>{a.titulo}</span>
              {sinGuardar.has(a.id) && <span className="aj-sin-guardar" id={`${base}-cambios`}>{t('Sin guardar')}</span>}
              {r.estado && <Pastilla {...r.estado} id={`${base}-estado`} />}
            </span>
            {r.datos && <span className="aj-fila-area__datos" id={`${base}-datos`}>{r.datos}</span>}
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
        {buscador('aj-buscador--resumen')}
        {buscando ? listaResultados : (
          <>
            {faltan.length > 0 && (
              <div className="aj-pendiente">
                <p className="aj-pendiente__texto" role="status">
                  {faltan.length === 1 ? t('Falta un ajuste para poder subir.') : t('Faltan {n} ajustes para poder subir.', { n: faltan.length })}
                </p>
                <span className="aj-pendiente__acciones">
                  {faltan.map(id => (
                    <a key={id} href={rutaDe(id)} className="btn btn-secondary btn-sm" onClick={e => clicPropio(e, () => abrir(id))}>{QUE_FALTA[id]()}</a>
                  ))}
                </span>
              </div>
            )}
            <div className="aj-resumen__grupos">
              {COLUMNAS.map((col, i) => <div key={i} className="aj-resumen__columna">{GRUPOS.filter(g => col.includes(g.id)).map(g => (
                <section key={g.id} className="aj-resumen__grupo" aria-labelledby={`aj-grupo-${g.id}`}>
                  <h2 className="aj-resumen__titulo" id={`aj-grupo-${g.id}`}>{g.titulo}</h2>
                  <ul className="aj-lista placeholder-card">
                    {AREAS.filter(a => a.grupo === g.id).map(filaArea)}
                  </ul>
                </section>
              ))}</div>)}
            </div>
          </>
        )}
      </div>

      {/* ----- one area ----- */}
      <div className="aj-detalle" hidden={!area}>
        <aside className="aj-lateral">
          {buscador('aj-buscador--lateral')}
          {/* On a narrow screen the list is this native picker instead, with the same groups and what each lacks. */}
          <label className="aj-lateral__selector">
            <span className="solo-lector">{t('Áreas de Configuración')}</span>
            <select className="form-input form-select" value={area ?? ''}
              onChange={e => { if (e.target.value) { conservarFoco.current = true; abrir(e.target.value) } else onArea(null) }}>
              <option value="">{t('Vista general')}</option>
              {GRUPOS.map(g => (
                <optgroup key={g.id} label={g.titulo}>
                  {AREAS.filter(a => a.grupo === g.id).map(a => {
                    const estado = [marcaDe(a.id)?.texto, sinGuardar.has(a.id) ? t('sin guardar') : null].filter(Boolean).join(', ')
                    return <option key={a.id} value={a.id}>{estado ? t('{nombre} ({estado})', { nombre: a.titulo, estado }) : a.titulo}</option>
                  })}
                </optgroup>
              ))}
            </select>
          </label>
          <nav className="aj-lateral__nav" aria-label={t('Áreas de Configuración')}>
            {GRUPOS.map(g => (
              <div key={g.id} className="aj-lateral__grupo" role="group" aria-labelledby={`aj-lateral-${g.id}`}>
                <p className="aj-lateral__titulo" id={`aj-lateral-${g.id}`}>{g.titulo}</p>
                <ul>
                  {AREAS.filter(a => a.grupo === g.id).map(a => {
                    const marca = marcaDe(a.id)
                    return (
                      <li key={a.id}>
                        <a href={rutaDe(a.id)} className={`aj-lateral__enlace${a.id === area ? ' activa' : ''}`}
                          aria-current={a.id === area ? 'page' : undefined} onClick={e => clicPropio(e, () => abrir(a.id))}
                          onMouseEnter={e => nombreEntero(e.currentTarget, a.titulo)}>
                          <span className="aj-lateral__icono" aria-hidden>{a.icono(16)}</span>
                          {/* The name never breaks: what follows it (the unsaved ring, the pill) drops under it instead. */}
                          <span className="aj-lateral__texto">
                            <span className="aj-lateral__nombre">{a.titulo}</span>
                            {sinGuardar.has(a.id) && <span className="aj-lateral__cambio" role="img" aria-label={t('Sin guardar')} title={t('Sin guardar')} />}
                            {marca && <span className={`aj-lateral__marca aj-estado aj-estado--${marca.tono}`}>{marca.texto}</span>}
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
            <a href={rutaDe(null)} className="aj-migas__inicio" onClick={e => clicPropio(e, () => onArea(null))}>{t('Vista general')}</a>
            <Chevron />
            <span aria-current="page">{actual?.titulo}</span>
          </nav>
          {buscando && listaResultados}
          <DisposicionCampoContext.Provider value="fila">
            {pintarArea('emuwarez', <EmuwarezCard form={form} />)}
            {pintarArea('otros-trackers', <OtrosTrackersCard form={form} />)}
            {pintarArea('tmdb', <TmdbCard form={form} />)}
            {pintarArea('qbittorrent', <QbitCard form={form} />)}
            {pintarArea('subida', <SubidaCard form={form} />)}
            {pintarArea('proveedores-video', <ProveedoresVideoCard form={form} />)}
            {pintarArea('proveedores-imagenes', <ProveedoresImagenesCard form={form} />)}
            {pintarArea('biblioteca', <><BibliotecaUsoCard form={form} /><BibliotecaCard form={form} /></>)}
            {pintarArea('notificaciones', <NotificationsTab ajustes={form.settings} onExposeSave={setNotif} onGuardado={(nuevo: SettingsData) => form.setSettings(nuevo)} />)}
            {pintarArea('interfaz', <InterfazCard form={form} />)}
            {pintarArea('cuenta', <><AccountCard /><SessionsCard /></>)}
            {pintarArea('widget', <WidgetCard />)}
            {pintarArea('diagnostico', <>
              <CabeceraArea titulo={t('Diagnóstico')} icono={<IconoComprobar size={18} />}
                descripcion={t('La versión, las comprobaciones del entorno, la base de datos y el informe para abrir un issue.')} />
              <DiagnosticsTab status={status} onRefresh={onRefreshStatus} />
            </>)}
            {pintarArea('backup', <>
              <CabeceraArea titulo="Backup" icono={<IconoGuardar size={18} />}
                descripcion={t('Copias de la configuración: crearlas, descargarlas y restaurarlas.')} />
              <BackupTab status={status} onRefresh={onRefreshStatus} />
            </>)}
          </DisposicionCampoContext.Provider>
        </div>
      </div>

      {(configSucio || notifSucio || form.saving || notif?.saving) && (
        <BarraGuardado
          resumen={resumenBarra}
          guardando={form.saving || !!notif?.saving}
          onGuardar={() => { void guardar() }}
          onDescartar={configSucio || notifSucio ? descartar : undefined}
        />
      )}
    </div>
  )
}
