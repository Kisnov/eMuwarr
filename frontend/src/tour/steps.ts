import type { TourStep } from '../context/TourContext'
import { t } from '../i18n'

// The full guided tour, in order. `tab` navigates AppShell there before the
// step shows (matching VALID_PAGES ids); steps without one target something
// visible on any page (the sidebar's system-status gauges, the topbar).
export const TOUR_STEPS: TourStep[] = [
  {
    id: 'dashboard-sync-buttons',
    tab: 'dashboard',
    selector: '[data-tour="dashboard-sync-buttons"]',
    title: t('Sincronizar todo'),
    description: t('Trae los cambios de Radarr/Sonarr, lo nuevo del catálogo de tus trackers y las peticiones abiertas, una sincronización tras otra. La barra de arriba enseña cuál va.'),
  },
  {
    id: 'dashboard-ready',
    tab: 'dashboard',
    selector: '[data-tour="dashboard-ready"]',
    title: t('Listo para subir'),
    description: t('Las peticiones de eMuwarez que tu biblioteca ya cubre, la que más paga primero. «Subir» abre el asistente con la petición ya elegida; con «Seleccionar» marcas varias y las subes de una vez, cada una con su petición.'),
  },
  {
    id: 'dashboard-running',
    tab: 'dashboard',
    selector: '[data-tour="dashboard-running"]',
    title: t('En curso'),
    description: t('Tus subidas en marcha y en cola, con la fase en la que están y su progreso en vivo.'),
  },
  {
    id: 'dashboard-attention',
    tab: 'dashboard',
    selector: '[data-tour="dashboard-attention"]',
    title: t('Necesita atención'),
    description: t('Solo lo que va mal: eMuwarez o TMDb dando error (una clave caducada, por ejemplo), una instancia de Radarr/Sonarr que no responde, una subida que ha fallado o una versión nueva de la aplicación.'),
  },
  {
    id: 'dashboard-stats',
    tab: 'dashboard',
    selector: '[data-tour="dashboard-stats"]',
    title: t('Tus números de un vistazo'),
    description: t('Cuánto tienes en biblioteca y en disco, cuánto contenido único queda por subir, las peticiones abiertas y tus subidas; cada cifra lleva a su sección. El resto de cifras están en Estadísticas.'),
  },
  {
    id: 'library',
    tab: 'library',
    selector: '[data-tour="library-content"]',
    title: t('Biblioteca'),
    placement: 'top-center',
    description: t('Todo tu contenido de Radarr y Sonarr en tarjetas: películas, series, temporadas y episodios. Haz clic en una para ver su ficha completa.'),
  },
  {
    id: 'requests',
    tab: 'requests',
    selector: '[data-tour="requests-content"]',
    title: t('Peticiones'),
    placement: 'top-center',
    description: t('Consulta las peticiones de tus trackers y cuáles puedes cubrir con tu biblioteca. Con «Seleccionar» puedes subir varias de una vez. «Para pedir» prepara el formulario para el contenido que falta; lo envías en el tracker.'),
  },
  {
    id: 'uploads',
    tab: 'uploads',
    selector: '[data-tour="uploads-content"]',
    title: t('Subidas'),
    placement: 'top-center',
    description: t('Consulta el estado de tus subidas. Si tienes varios trackers configurados, «Subir también a otros trackers» reutiliza el archivo de una subida completada con eMuwarr. «Subidas hechas fuera» sirve para compartir en otros trackers lo que ya siembras en qBittorrent.'),
  },
  {
    id: 'stats',
    tab: 'stats',
    selector: '[data-tour="stats-content"]',
    title: t('Estadísticas'),
    placement: 'top-center',
    description: t('Cómo evoluciona tu cuenta en cada tracker (ritmo y gráficos de ratio, subido, bajado y bonus, con una instantánea al día; en eMuwarez, también tus objetivos) y, debajo, las cifras de tu biblioteca y tus peticiones.'),
  },
  {
    id: 'guide',
    tab: 'guide',
    selector: '[data-tour="guide-content"]',
    title: t('Guía'),
    placement: 'top-center',
    description: t('La referencia de nomenclatura oficial de eMuwarez: cómo se nombra un archivo correctamente, campo a campo.'),
  },
  {
    id: 'tasks',
    tab: 'tasks',
    selector: '[data-tour="tasks-content"]',
    title: t('Tareas'),
    description: t('Las tareas programadas (como la sincronización de Radarr/Sonarr): cuándo se ejecutan y con qué frecuencia.'),
  },
  {
    id: 'instances',
    tab: 'instances',
    selector: '[data-tour="instances-content"]',
    title: t('Instancias'),
    placement: 'top-center',
    description: t('Tus instancias de Radarr y Sonarr conectadas a la app.'),
  },
  {
    id: 'logs',
    tab: 'logs',
    selector: '[data-tour="logs-content"]',
    title: 'Logs',
    placement: 'top-center',
    description: t('El registro interno de la aplicación, útil para depurar si algo falla.'),
  },
  {
    id: 'settings',
    tab: 'settings',
    selector: '[data-tour="settings-content"]',
    title: t('Configuración'),
    placement: 'top-center',
    description: t('Todas tus claves de API, proveedores, rutas y demás ajustes en un solo sitio.'),
  },
  {
    id: 'sidebar-gauges',
    selector: '[data-tour="sidebar-gauges"]',
    soloEscritorio: true,
    title: t('CPU, RAM y disco'),
    description: t('El consumo de recursos del propio contenedor, siempre visible en la barra lateral.'),
  },
  {
    id: 'topbar-buttons',
    selector: '[data-tour="topbar-buttons"]',
    title: t('Búsqueda y notificaciones'),
    description: t('La búsqueda (también con Ctrl+K) lleva a cualquier sección o a un título de la Biblioteca; la campana avisa de lo que pasa con tus subidas y peticiones. Tu usuario y cerrar sesión están al lado (en el móvil, dentro del menú).'),
  },
  {
    id: 'end',
    tab: 'dashboard',
    selector: '[data-tour="topbar-buttons"]',
    title: t('Eso es todo'),
    description: t('Empieza con «Sincronizar todo» en el Panel y busca algo que puedas subir en Biblioteca o Peticiones. Para repetir el tour, pulsa el icono de ayuda; en el móvil, abre el menú y elige «Ver el tour guiado».'),
  },
]

/** Los pasos que valen para esta pantalla: en el móvil la barra lateral es un cajón cerrado y sus pasos no tienen nada que resaltar. */
export function pasosDelTour(movil: boolean): TourStep[] {
  return movil ? TOUR_STEPS.filter(s => !s.soloEscritorio) : TOUR_STEPS
}
