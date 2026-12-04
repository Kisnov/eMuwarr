// Domain types and constants for the UI
import { t } from '../i18n'

// Sidebar navigation items
export interface NavItem {
  id: string
  label: string
  icon: string
}

export const NAV_ITEMS: NavItem[] = [
  { id: 'dashboard', label: t('Panel'), icon: 'grid' },
  { id: 'library', label: t('Biblioteca'), icon: 'library' },
  { id: 'requests', label: t('Peticiones'), icon: 'requests' },
  { id: 'uploads', label: t('Subidas'), icon: 'uploads' },
  { id: 'stats', label: t('Estadísticas'), icon: 'stats' },
  { id: 'guide', label: t('Guía'), icon: 'guide' },
  { id: 'tasks', label: t('Tareas'), icon: 'tasks' },
  { id: 'instances', label: t('Instancias'), icon: 'instances' },
  { id: 'logs', label: 'Logs', icon: 'logs' },
  { id: 'settings', label: t('Configuración'), icon: 'settings' },
]

// Setup wizard step IDs (order: welcome -> admin -> emu ->
// instances -> tmdb -> nomenclature -> complete). No dedicated Uploadrr
// step — the service already ships with sensible runtime defaults;
// configurable later from Settings if needed.
export const SETUP_STEPS = [
  'welcome', 'admin', 'emu', 'instances', 'tmdb', 'qbit', 'providers', 'imagehosts', 'complete',
] as const
export type SetupStep = (typeof SETUP_STEPS)[number]

export const SETUP_STEP_LABELS: Record<SetupStep, string> = {
  welcome: t('Bienvenida'),
  admin: t('Crear admin'),
  emu: 'eMuwarez',
  instances: t('Instancias'),
  tmdb: 'TMDb',
  qbit: 'qBittorrent',
  providers: t('Proveedores de vídeo'),
  imagehosts: t('Imágenes'),
  complete: t('Completar'),
}
