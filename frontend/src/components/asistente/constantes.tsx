import { t } from '../../i18n'
import { InfoIcon } from '../InfoIcon'

// Los sources que llevan proveedor (el campo Proveedor solo sale con ellos).
export const PROVIDER_SOURCES = new Set(['WEB-DL'])

// Solo para FitTextPair, que pide el estilo como objeto: igual que .asist-etiqueta (asistente.css).
export const labelStyle: React.CSSProperties = {
  fontSize: 12, color: 'var(--text-muted)', marginBottom: 4, display: 'block',
}

// The environment checks, in the order run_upload_checks() runs them after the content ones (services/upload_checks.py
// ENVIRONMENT_CHECK_IDS; test_copias_frontend.py keeps them equal). The content checks before them change with the
// file and the tracker, so while one of those runs the label only says it is the content.
export const ENVIRONMENT_CHECK_ORDER = ['output', 'qbittorrent', 'imghosts', 'emuwarez']
const CHECK_STEP_PENDING_LABEL: Record<string, string> = {
  output: t('Comprobando el directorio de salida…'),
  qbittorrent: t('Comprobando la conexión con qBittorrent…'),
  imghosts: t('Comprobando el repositorio de imágenes…'),
}

// What the check in flight is called: `hechas` (liveChecks) only holds the COMPLETED ones. After the image hosts come
// the destination trackers (`destinos`, in the order they are asked: eMuwarez first), one connection check each.
export function checkInProgressText(hechas: readonly { id: string }[], pack: boolean,
  destinos: readonly { id: string; nombre: string }[] = [{ id: 'emu', nombre: 'eMuwarez' }]): string {
  const entorno = hechas.filter(c => ENVIRONMENT_CHECK_ORDER.includes(c.id) || c.id.startsWith('tracker_')).length
  if (entorno === 0) return pack ? t('Comprobando el pack de temporada…') : t('Comprobando el contenido…')
  const siguiente = ENVIRONMENT_CHECK_ORDER[entorno]
  if (siguiente && siguiente !== 'emuwarez') return CHECK_STEP_PENDING_LABEL[siguiente]
  const ordenados = [...destinos].sort((a, b) => Number(a.id !== 'emu') - Number(b.id !== 'emu'))
  const tracker = ordenados[entorno - ENVIRONMENT_CHECK_ORDER.indexOf('emuwarez')]
  return tracker ? t('Comprobando la conexión con {tracker}…', { tracker: tracker.nombre }) : t('Finalizando comprobaciones…')
}

// Where each nomenclature field comes from (shown in the "?" tooltips).
// The backend labels the title options in Spanish; the interface names them by kind.
export const TITLE_KIND_LABEL: Record<string, string> = { spanish: t('Español'), english: t('Inglés') }

export const FIELD_INFO = {
  title: t('Viene de Radarr/Sonarr y se traduce al español con TMDb.'),
  year: t('Viene de Radarr/Sonarr. En una serie, el año en que empezó la temporada (lo pide eMuwarez), no el de la serie.'),
  season_episode: t('Temporada/episodio del release (SxxExx).'),
  resolution: t('Viene de Radarr/Sonarr. El botón «Ver MediaInfo» muestra la del archivo real.'),
  source: t('Prioridad: 1) nombre del archivo, 2) Radarr/Sonarr, 3) estimado con MediaInfo por bitrate (tamaño/duración) si ninguno de los dos anteriores da un source válido.'),
  provider: t('Sale del nombre del archivo. Si no lo trae y el source es WEB-DL, se sugiere con TMDb (suscripción antes que alquiler, según tu prioridad).'),
  video_codec: t('Se lee con MediaInfo del archivo real.'),
  audio: t('Se lee con MediaInfo del archivo real (por pista).'),
  subs: t('Se genera con MediaInfo del archivo real: «SUBS» si tiene pistas de subtítulos.'),
  tag: t('Por defecto, el grupo de release del archivo (columna Grupo de Biblioteca); si no lo tiene, el de Ajustes (o ninguno, con «Subir sin grupo»). En un pack, el de más capítulos, y solo cambia el nombre del pack. Puedes elegir otro de los guardados o «Sin Tag».'),
  idioma_pista_pack: t('Esta pista de audio no trae idioma, así que el nombre del pack no la incluye. El idioma que elijas vale para todos los capítulos: entra en el nombre del pack, en el de cada capítulo y se escribe en la pista al subir. Sin elegirlo no se puede subir; «Sin diálogo (zxx)» si la pista no tiene diálogo.'),
  idioma_pista_por_nombre: t('Esta pista de audio no trae la etiqueta de idioma: solo lo dice su nombre. Si eliges otro, vale para todos los capítulos: entra en el nombre del pack, en el de cada capítulo y se escribe en la pista al subir.'),
}

// Same value as the torrent name, just also used as the .mkv container's own
// title tag — one label reused everywhere this pairing shows up (single-file
// preview, season episode accordion, step 2 confirmation).
export const INTERNAL_TITLE_LABEL = (
  <span className="asist-fila-info">
    {t('Título del archivo')}
    <InfoIcon text={t('Es el nombre del torrent sin acentos y con puntos: también es el título interno, el que se graba dentro del propio contenedor .mkv.')} />
  </span>
)
