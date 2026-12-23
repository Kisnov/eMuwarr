// Reference page synthesizing eMuwarez's official nomenclature spec and
// upload guidelines, PLUS — for each field — exactly where THIS APP gets
// that value from (Radarr/Sonarr, TMDb, the real file via MediaInfo,
// filename inference, or a Settings value), so a user can understand why a
// generated name looks the way it does. Purely informational, no state
// beyond which section's modal is currently open.

import { useEffect, useRef, useState } from 'react'
import { CheckStatusIcon } from '../components/DetailCard'
import { desplazarAlContenedor } from '../utils/desplazar'
import { t, tj } from '../i18n'

function Mono({ children }: { children: React.ReactNode }) {
  return (
    <div className="guia-mono-bloque">
      {children}
    </div>
  )
}

// Campo -> ejemplo -> de dónde lo obtiene la aplicación (con su cadena de fallback
// real, no simplificada) — verificado contra el código actual de
// services/nomenclature.py, source_assistant.py, emu_format.py y
// media_info_service.py.
const FIELD_SOURCES: { field: string; example: string; source: string }[] = [
  {
    field: t('Título'),
    example: 'La trama fenicia',
    source: t('Radarr/Sonarr (título original) → siempre se traduce al español vía TMDb (idioma configurado, por defecto es-ES). Para series/temporadas/episodios, el título es el de la SERIE (no el de la temporada). Si falla TMDb (sin API key o sin tmdb_id), se usa el título de Radarr/Sonarr tal cual.'),
  },
  { field: t('Año'), example: '2025', source: t('Directo de Radarr/Sonarr') },
  {
    field: t('Temporada/Episodio (SxxExx)'),
    example: 'S01E01',
    source: t('Números de temporada/episodio de Sonarr, formateados como SxxExx. Solo aparece para series/temporadas/episodios.'),
  },
  {
    field: t('Resolución'),
    example: '2160p 4K UHD',
    source: t('Resolución real del fichero según MediaInfo, normalizada a la nomenclatura eMuwarez (ver tabla técnica abajo). Si no se puede leer, el perfil de calidad de Radarr/Sonarr ("quality.name").'),
  },
  {
    field: t('Proveedor'),
    example: 'AMZN',
    source: t('Solo se busca cuando el Source es WEB-DL. 1º se busca el código en el propio nombre del archivo (AMZN, MA, DSNP, HMAX…). Si no aparece, en el asistente de subida se consulta TMDb (proveedores de streaming disponibles en tu región) y se elige según tu orden de prioridad configurado. Opcional: si no se encuentra por ningún lado, se omite.'),
  },
  {
    field: 'Source',
    example: 'WEB-DL',
    source: t('Perfil de calidad de Radarr/Sonarr. Si falta o no es válido, el asistente de subida lo estima leyendo el archivo real con la Internal Source Tool (MediaInfo + FFprobe + MKVToolNix); se avisa cuando el valor viene estimado.'),
  },
  {
    field: 'DV / HDR',
    example: 'DV HDR',
    source: t('MediaInfo del archivo real (campos HDR_Format / Format_Profile) cuando el archivo es accesible; si no, el dato que ya trae Radarr/Sonarr de su propio análisis.'),
  },
  {
    field: t('Códec de vídeo'),
    example: 'HEVC',
    source: t('MediaInfo del archivo real (distingue AVC/HEVC del genérico H264/H265 frente a x264/x265 del encoder) cuando el archivo es accesible; si no, el códec que ya trae Radarr/Sonarr.'),
  },
  {
    field: t('Audio (idioma + códec + canales)'),
    example: 'ESP DD+ Atmos 5.1',
    source: t('MediaInfo del archivo real, pista a pista (idioma, códec y canales de cada pista de audio); aplica las reglas DUAL/MULTI/ESP-ENG según cuántos idiomas haya. Si el archivo no es accesible, se usa el resumen agregado que ya trae Radarr/Sonarr (sin distinguir pistas).'),
  },
  {
    field: t('Subtítulos (SUBS)'),
    example: 'SUBS',
    source: t('MediaInfo del archivo real: aparece "SUBS" si hay alguna pista de subtítulos, sin más lógica de idioma o cantidad.'),
  },
  {
    field: t('Tag / Grupo'),
    example: 'EMUWAREZ',
    source: t('El grupo de release del archivo, el que Radarr/Sonarr leen del nombre (columna Grupo de Biblioteca). Si el archivo no tiene grupo, el tag de subida de Ajustes, y sin ninguno configurado, "EMUWAREZ". En un pack, el nombre lleva el grupo de más capítulos (sin Tag si lo que más hay son capítulos sin grupo) y cada capítulo el suyo; el que no tiene grupo va sin Tag. En el asistente se puede cambiar por cualquiera de los guardados o por «Sin Tag».'),
  },
]

const RESOLUTION_ROWS: [string, string][] = [
  ['Full Ultra HD 8k', '4320p 8K FUHD'],
  ['Ultra HD 4k', '2160p 4K UHD'],
  ['Full HD', '1080p'],
  ['HD', '720p'],
  ['SD', '576p'],
  ['SD', '540p'],
  ['SD', '480p'],
]

const SOURCE_ROWS: [string, string][] = [
  ['Full BD', 'FBD'],
  ['Full DVD', 'FDVD'],
  ['BD Remux', 'BDRemux'],
  ['BD Rip', 'BluRay'],
  ['Micro HD', t('MHD o BluRay')],
  ['Web DL', 'WEB-DL'],
  ['Web Rip', 'WEBRIP'],
  ['HDTV', 'HDTV'],
  ['DVD', t('SD (si no se sabe el formato del vídeo, se omite)')],
]

const VIDEO_CODEC_ROWS: [string, string][] = [
  ['MPEG-4', 'MPEG'],
  ['H264', 'AVC'],
  ['VC-1', 'VC-1'],
  ['H265', 'HEVC'],
  ['x264', 'x264'],
  ['x265', 'x265'],
  ['AV1', 'AV1'],
  ['VP8', 'VP8'],
  ['VP9', 'VP9'],
  ['H266', 'VVC'],
]

const HDR_ROWS: [string, string][] = [
  ['Dolby Vision', 'DV'],
  ['HDR5/10', 'HDR'],
  ['Dolby Vision HDR', 'DV HDR'],
]

const LANGUAGE_ROWS: [string, string][] = [
  [t('Castellano'), 'ESP'],
  [t('Latino'), 'LAT'],
  [t('Inglés'), 'ENG'],
  [t('Francés'), 'FRA'],
  [t('Alemán'), 'GER'],
  [t('Japonés'), 'JPN'],
  [t('Coreano'), 'KOR'],
  [t('Solo V.O.'), 'V.O. ENG'],
  [t('V.O. sin doblaje ESP pero con subs ESP'), 'VOSE ENG'],
  [t('V.O. ENG + ESP con códecs iguales'), 'DUAL'],
  [t('2 o 3 idiomas (ej. ESP+ITA)'), 'ESP-ITA'],
  [t('4 idiomas o más'), 'MULTI'],
]

const AUDIO_CODEC_ROWS: [string, string][] = [
  ['AAC', 'AAC'],
  ['AAC Low Complexity', 'AAC LC'],
  ['AAC Low Delay', 'AAC LD'],
  ['AAC High Efficiency', 'AAC HE'],
  ['AC3 (Dolby Digital)', 'DD'],
  ['E-AC3 (Dolby Digital Plus)', 'DD+'],
  ['Dolby Atmos', 'Atmos'],
  ['Dolby TrueHD', 'TrueHD'],
  ['Dolby Surround EX', 'EX'],
  ['DTS-HD Master Audio', 'DTS-HD MA'],
  ['DTS-HD High Resolution Audio', 'DTS-HD HRA'],
  ['DTS:X', 'DTS:X'],
  ['PCM', 'PCM'],
  ['MLP FBA', 'MLP'],
  ['MP3', 'MP3'],
  ['OPUS', 'OPUS'],
  ['ALAC', 'ALAC'],
  ['FLAC', 'FLAC'],
]

// Prioridad de calidad de los códecs de audio, de mejor a peor.
//
// OJO: es una copia de _AUDIO_CODEC_QUALITY en
// services/emu_format.py. El frontend no puede llamar a Python, así que la
// copia es inevitable, pero si tocas una TIENES que tocar la otra: esta tabla
// documenta lo que hace aquella, y una guía que miente es peor que ninguna.
const AUDIO_QUALITY_ROWS: [string, string][] = [
  ['PCM', t('Sin comprimir')],
  ['MLP', t('Sin pérdida')],
  ['TrueHD', t('Sin pérdida')],
  ['DTS-HD MA', t('Sin pérdida')],
  ['FLAC', t('Sin pérdida')],
  ['ALAC', t('Sin pérdida')],
  ['DTS:X', t('Objetos, con pérdida')],
  ['DTS-HD HRA', t('Alta resolución, con pérdida')],
  ['DD+', t('Con pérdida')],
  ['DTS', t('Con pérdida')],
  ['DD', t('Con pérdida')],
  ['AAC LC / AAC HE / AAC LD / AAC', t('Con pérdida')],
  ['OPUS', t('Con pérdida')],
  ['MP3', t('Con pérdida')],
]

const CHANNEL_ROWS: [string, string][] = [
  [t('Mudo'), 'Mudo'],
  [t('Un canal'), 'Mono'],
  [t('Dos canales'), '2.0'],
  [t('Tres canales'), '3.0'],
  [t('Cuatro canales'), '3.1'],
  [t('Cinco canales'), '5.0'],
  [t('Seis canales'), '5.1'],
  [t('Siete canales'), '6.1'],
  [t('Ocho canales'), '7.1'],
]

const EXAMPLES = [
  'Hora punta 1998 1080p BluRay x264 ESP DD 5.1 ENG DTS ES 5.1 SUBS-EMUWAREZ',
  'La trama fenicia 2025 1080p MA WEB-DL x264 ESP DD+ 5.1 ENG DD+ Atmos 5.1 SUBS-EMUWAREZ',
  'Brave - Indomable 2012 2160p 4K UHD AV1 MULTI DD 5.1 SUBS - EMUWAREZ',
  'La trama fenicia 2025 2160p 4K UHD MA WEB-DL DV HDR HEVC ESP DD+ 5.1 ENG DD+ Atmos 5.1 SUBS-EMUWAREZ',
  'Raíces profundas 1953 1080p BDRemux AVC ESP MLP TrueHD 2.0 ENG DD 2.0 SUBS-MATTS',
  'Anacleto: Agente secreto 2015 1080p BDRemux AVC ESP-CAT TrueHD 5.1 SUBS-MATTS',
  'Upload S01 2020 1080p AMZN WEB-DL AVC DUAL DD+ 5.1 SUBS-EMUWAREZ',
  'It: Bienvenidos a Derry S01E01 2025 1080p WEB-DL HBO AVC DUAL DD+ 5.1 SUBS-EMUWAREZ',
]

function TwoColTable({ head, rows }: { head: [string, string]; rows: [string, string][] }) {
  return (
    <div className="guia-desborde-x">
      <table className="data-table guia-tabla">
        <thead><tr><th>{head[0]}</th><th>{head[1]}</th></tr></thead>
        <tbody>
          {rows.map(([a, b], i) => (
            <tr key={i}><td>{a}</td><td className="guia-mono">{b}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function FormulaContent() {
  return (
    <>
      <p className="guia-texto guia-texto-inicio">
        {t('Cada elemento se identifica entre corchetes, que se omiten en el nombre real del fichero y en el título del aporte. El proveedor (cuando se conoce) va entre la resolución y el source.')}
      </p>
      <Mono>
{t('[Título] [Año] [Resolución] [Proveedor] [Source] [DV/HDR] [Códec vídeo] [Audio: idioma+códec+canales] [SUBS] - [Grupo/Uploader]')}
      </Mono>
      <p className="guia-texto guia-texto-tras-bloque">
        {tj('Para series de TV, la temporada/episodio ({s01} o {s01e03}) se añade justo antes del año. Para el nombre del archivo {mkv} se usa el mismo esquema cambiando los espacios por puntos.', {
          s01: <code>S01</code>, s01e03: <code>S01E03</code>, mkv: <code>.mkv</code>,
        })}
      </p>
    </>
  )
}

function FieldSourcesContent() {
  return (
    <div className="guia-desborde-x">
      <table className="data-table guia-tabla">
        <thead><tr><th>{t('Campo')}</th><th>{t('Ejemplo')}</th><th>{t('De dónde lo obtiene la aplicación')}</th></tr></thead>
        <tbody>
          {FIELD_SOURCES.map(f => (
            <tr key={f.field}>
              <td className="guia-campo">{f.field}</td>
              <td className="guia-mono guia-nowrap">{f.example}</td>
              <td>{f.source}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function TechSpecsContent() {
  return (
    <>
      <p className="guia-texto guia-texto-inicio">
        {t('Tablas oficiales del tracker. La aplicación aplica estas mismas equivalencias al leer MediaInfo del archivo real (o el dato de Radarr/Sonarr cuando el archivo no es accesible).')}
      </p>

      <h3 className="guia-subtitulo">{t('Resolución')}</h3>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={RESOLUTION_ROWS} />

      <h3 className="guia-subtitulo">{t('Formato (Source)')}</h3>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={SOURCE_ROWS} />
      <p className="guia-nota">
        {t('Subir un disco completo (Full BD o Full DVD) está en beta: solo se ha probado con discos de prueba. Un DVD se sube como carpeta (VIDEO_TS), nunca en ISO, y un Blu-ray en carpeta (BDMV) o en ISO UDF.')}
      </p>

      <h3 className="guia-subtitulo">{t('Códec de vídeo')}</h3>
      <p className="guia-nota">
        {t('Ojo: H264→AVC y x264→x264 son distintos (códec genérico vs. encoder concreto). Igual con H265→HEVC vs. x265→x265.')}
      </p>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={VIDEO_CODEC_ROWS} />

      <h3 className="guia-subtitulo">{t('Dolby Vision / HDR')}</h3>
      <p className="guia-nota">{t('Se coloca delante del códec de vídeo.')}</p>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={HDR_ROWS} />

      <h3 className="guia-subtitulo">{t('Idioma de audio')}</h3>
      <p className="guia-nota">{t('Las pistas de comentarios y de audiodescripción no salen en el nombre.')}</p>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={LANGUAGE_ROWS} />

      <h3 className="guia-subtitulo">{t('Códec de audio')}</h3>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={AUDIO_CODEC_ROWS} />

      <h3 className="guia-subtitulo">{t('Prioridad de audio')}</h3>
      <p className="guia-nota">
        {t('Cuando un mismo idioma viene en varias pistas, el nombre se queda con una sola: la de mejor calidad. El nombre dice qué vas a oír, no cuántas pistas trae el archivo. La ficha técnica sí las sigue mostrando todas.')}
      </p>
      <TwoColTable head={[t('Códec'), t('Tipo')]} rows={AUDIO_QUALITY_ROWS} />
      <div className="guia-ejemplos-audio">
        <div>
          {t('Dos pistas japonesas, TrueHD y DD:')}
          <br /><Mono>JPN TrueHD 5.1 JPN DD 5.1</Mono> → <Mono>JPN TrueHD 5.1</Mono>
        </div>
        <div>
          {t('Mismo códec y distintos canales, gana el que más tiene:')}
          <br /><Mono>ESP DD 5.1 ESP DD 2.0</Mono> → <Mono>ESP DD 5.1</Mono>
        </div>
        <div>
          {t('Atmos desempata dentro del mismo códec, porque es una capa por encima y no un códec aparte:')}
          <br /><Mono>ENG DD+ 5.1 ENG DD+ Atmos 5.1</Mono> → <Mono>ENG DD+ Atmos 5.1</Mono>
        </div>
        <div>
          {t('Idiomas distintos no se tocan, y si comparten códec y canales se juntan:')}
          <br /><Mono>ESP TrueHD 5.1 CAT TrueHD 5.1</Mono> → <Mono>ESP-CAT TrueHD 5.1</Mono>
        </div>
      </div>

      <h3 className="guia-subtitulo">{t('Canales de audio')}</h3>
      <TwoColTable head={['MediaInfo', t('Nombre')]} rows={CHANNEL_ROWS} />

      <p className="guia-texto guia-texto-pie">
        {tj('{etiqueta} cualquier pista de subtítulos, en cualquier idioma, se indica simplemente como {subs}.', {
          etiqueta: <strong>{t('Subtítulos:')}</strong>, subs: <code>SUBS</code>,
        })}
      </p>
    </>
  )
}

function ExamplesContent() {
  return (
    <div className="guia-rejilla">
      {EXAMPLES.map((ex, i) => <Mono key={i}>{ex}</Mono>)}
    </div>
  )
}

function RulesContent() {
  return (
    <ul className="guia-lista guia-lista-reglas">
      <li>{t('El título siempre va en Castellano (o como se haya publicado oficialmente en España).')}</li>
      <li>{t('El proveedor nunca es obligatorio en WEB-DL: si no se sabe, se omite en vez de arriesgarse a poner uno incorrecto.')}</li>
      <li>{tj('Los paréntesis y corchetes {signos} se eliminan del nombre del archivo y del título interno del .mkv (el título del aporte/torrent sí los conserva).', { signos: <code>( ) [ ] {'{'} {'}'}</code> })}</li>
      <li>{tj('No se usan caracteres que den problemas en el sistema de archivos: {signos}, etc., y se sustituyen espacios por puntos en el nombre del fichero.', { signos: <code>: / ? *</code> })}</li>
      <li>{t('El grupo/uploader (lo que va tras el último guion) no afecta a si el resto del nombre es correcto o no.')}</li>
    </ul>
  )
}

// --- Condiciones de subida ---------------------------------------------------

// Kept as data (not hand-written JSX rows) so the verdict column can be
// rendered consistently and a row can't accidentally ship without one.
type Verdict = 'ok' | 'blocked' | 'warn'

const VERDICT_LABEL: Record<Verdict, string> = {
  ok: t('Válida'),
  blocked: t('Bloqueada'),
  warn: t('No bloquea'),
}

// Same three colours and the same icon the pre-upload checks use
// (CheckStatusIcon), so a verdict here reads exactly like the check the user
// will meet when they actually press Subir.
const VERDICT_ICON: Record<Verdict, 'ok' | 'fail' | 'skip'> = {
  ok: 'ok',
  blocked: 'fail',
  warn: 'skip',
}

interface SpanishRow {
  kind: string
  audio: string
  subs: string
  verdict: Verdict
  verdictLabel?: string
  why: React.ReactNode
}

const SPANISH_ROWS: SpanishRow[] = [
  {
    kind: t('Temporada'), audio: t('spa en todos'), subs: t('ninguno'), verdict: 'ok',
    why: t('Está doblada, así que el audio ya cumple la condición él solo. Una temporada doblada no necesita ninguna pista de subtítulos, ni siquiera una.'),
  },
  {
    kind: t('Temporada'), audio: t('eng en todos'), subs: t('cap. 1-4 spa / eng, cap. 5-8 spa'), verdict: 'ok',
    why: t('Como no está doblada, cada capítulo tiene que traer castellano en sus subtítulos, y los ocho lo traen. Que unos lleven además inglés y otros no da igual: los subtítulos no tienen que ser iguales entre capítulos.'),
  },
  {
    kind: t('Temporada'), audio: t('eng en todos'), subs: t('todos spa salvo el cap. 6, con eng'), verdict: 'blocked',
    why: tj(
      'El capítulo 6 no está doblado y tampoco trae subtítulos en castellano, así que incumple él solo y tumba el pack entero. El aviso lo señala por número: {aviso}. Arreglando ese capítulo, la temporada pasa.',
      { aviso: <em>«{t('El capítulo 6 no tiene castellano ni en el audio (eng) ni en los subtítulos (eng)')}»</em> },
    ),
  },
  {
    kind: t('Temporada'), audio: t('cap. 1 spa, cap. 2 eng'), subs: t('todos spa'), verdict: 'ok',
    why: tj(
      'Todos los capítulos tienen castellano, uno doblado y otro subtitulado, y eso basta. Que los audios no coincidan ya {nobloquea}: los idiomas se suman en el nombre del pack ({dual} aquí), porque el pack contiene los dos y anunciarlos los dos es exacto.',
      { nobloquea: <strong>{t('no bloquea')}</strong>, dual: <code>DUAL</code> },
    ),
  },
  {
    kind: t('Capítulo suelto'), audio: 'eng', subs: 'spa', verdict: 'ok', verdictLabel: t('Válido'),
    why: t('No está doblado, pero trae subtítulos en castellano, que es exactamente la alternativa que acepta el tracker.'),
  },
  {
    kind: t('Capítulo suelto'), audio: 'es-419', subs: t('sin detectar'), verdict: 'blocked',
    verdictLabel: t('Bloqueado'),
    why: tj(
      'El audio es latino, que no cuenta como castellano, así que todo depende de los subtítulos. Y ahí no hay dato: puede ser que el archivo {notenga} pistas de subtítulos, o que {danadas} y MediaInfo no consiga leerlas, en cuyo caso el archivo necesitaría una reparación (remux). Sin ese dato no se puede afirmar que cumpla, aunque podría estar cumpliendo.',
      { notenga: <strong>{t('no tenga')}</strong>, danadas: <strong>{t('las tenga dañadas')}</strong> },
    ),
  },
  {
    kind: t('Película'), audio: 'spa / eng', subs: t('ninguno'), verdict: 'ok',
    why: t('Trae pista de audio en castellano, aunque también traiga inglés. Con que exista una basta, y entonces los subtítulos no se piden.'),
  },
  {
    kind: t('Película'), audio: 'eng', subs: 'eng', verdict: 'blocked',
    why: t('Ni doblada ni subtitulada al castellano: no cumple por ninguna de las dos vías. Necesita que le añadas una pista de subtítulos en castellano, o una de audio.'),
  },
  {
    kind: t('Película'), audio: 'spa / und', subs: t('cualquiera'), verdict: 'blocked', verdictLabel: t('Bloqueado'),
    why: t('Una pista sin idioma (und o vacía) es un dato que falta: en un MKV, hasta que le pongas el suyo en «Ver pistas» no se sube, y se escribe en la pista al preparar la subida. Un MP4 o un TS solo avisa de convertirlo a MKV; los demás (AVI, M2TS suelto…) no se suben: Uploadrr solo sube MKV, MP4 y TS. Un Blu-ray completo (ISO o carpeta BDMV) o un DVD completo (carpeta VIDEO_TS; un DVD en ISO no) sí se sube, pero la app no puede ponerles idioma a sus pistas: solo avisa. De una carpeta de disco, Radarr guarda uno de sus ficheros (un .m2ts o un .VOB): no la renombres ni la organices desde Radarr, que le cambiaría el nombre a ese fichero y el disco dejaría de valer.'),
  },
  {
    kind: t('Película'), audio: 'zxx', subs: t('ninguno'), verdict: 'ok',
    why: t('zxx no es «sin idioma»: es una pista etiquetada a propósito sin diálogo (Flow, 2024). No hay nada que doblar, así que vale en todos los trackers, y el nombre lleva su códec sin idioma.'),
  },
  {
    kind: t('Película o capítulo'), audio: t('sin detectar'), subs: t('cualquiera'), verdict: 'blocked',
    verdictLabel: t('Bloqueado'),
    why: tj(
      'Que no se detecte el audio es raro y casi siempre apunta a un problema del archivo: prácticamente todo vídeo trae al menos una pista de audio, así que si no aparece suele ser porque {danadas} o el contenedor está mal formado y MediaInfo no puede leerlo. Ese archivo necesita reparación (un remux) antes de subirse. También puede ocurrir que simplemente nunca se haya leído su MediaInfo todavía: en ese caso se resuelve leyéndolo desde la propia ficha.',
      { danadas: <strong>{t('las pistas están dañadas')}</strong> },
    ),
  },
]

interface OtherRow {
  applies: string
  condition: string
  verdict: Verdict
  verdictLabel?: string
  why: string
}

const OTHER_CONDITION_ROWS: OtherRow[] = [
  {
    applies: t('Pack de temporada'), condition: t('Falta algún capítulo por descargar'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Un pack de temporada es un único release que contiene la temporada completa. Con huecos, quien se lo descargue no recibe lo que el nombre promete.'),
  },
  {
    applies: t('Pack de temporada'), condition: t('Los capítulos están en carpetas distintas'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('El pack se arma sobre la carpeta que los capítulos ya comparten, con un enlace por capítulo. No se mueven archivos de sitio, así que si están repartidos no hay carpeta que usar. Muévelos a una común.'),
  },
  {
    applies: t('Pack de temporada'),
    condition: t('Los capítulos no coinciden en códec de vídeo'),
    verdict: 'warn', verdictLabel: t('No bloquea'),
    why: t('Lo recomendable es que coincidan, pero no está prohibido. El asistente avisa de qué capítulos tienen cada uno y el nombre del pack lleva el de más capítulos (si empatan, el del primero); tú decides si lo subes.'),
  },
  {
    applies: t('Pack de temporada'),
    condition: t('Unos capítulos son HDR o DV y otros no'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('El nombre del pack lo dice una sola vez, y un pack no puede ser HDR y SDR a la vez. Sus capítulos sí se pueden subir uno a uno.'),
  },
  {
    applies: t('Pack de temporada'),
    condition: t('Los capítulos no coinciden en resolución'),
    verdict: 'warn', verdictLabel: t('No bloquea'),
    why: t('Pasa en DVD, con capítulos a 480p y otros a 540p. El asistente avisa de qué capítulos tienen cada una y el nombre del pack lleva la de más capítulos (si empatan, la del primero); tú decides si lo subes.'),
  },
  {
    applies: t('Pack de temporada'),
    condition: t('Los capítulos no coinciden en source, códec de audio, idiomas de audio o subtítulos'),
    verdict: 'warn', verdictLabel: t('No bloquea'),
    why: t('Se resuelve en el nombre en vez de rechazar el pack: los audios se suman (ver «El audio de un pack: cuándo aparece CUSTOM») y con el source el asistente avisa y propone el de más capítulos, que puedes cambiar en Source.'),
  },
  {
    applies: t('Cualquiera'), condition: t('El contenido está Faltante'),
    verdict: 'blocked', verdictLabel: t('Ni se puede intentar'),
    why: t('El botón Subir aparece deshabilitado: no tienes el archivo en disco, así que no hay nada que subir.'),
  },
  {
    applies: t('Cualquiera'), condition: t('La carpeta de la biblioteca no permite escritura'),
    verdict: 'warn', verdictLabel: t('No bloquea'),
    why: t('El archivo de la biblioteca conserva su nombre: el de eMuwarez lo lleva su enlace. Sin permiso de escritura no se editan las pistas ni el título de un MKV de la biblioteca (se usa una copia o se omite).'),
  },
  {
    applies: t('Cualquiera'), condition: t('El directorio de salida de Uploadrr no permite escritura'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Es donde se generan el .torrent, las capturas y la descripción antes de enviarlos. Sin poder escribir ahí no hay nada que subir.'),
  },
  {
    applies: t('Cualquiera'), condition: t('eMuwarez no responde (si subes a eMuwarez)'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Es el destino de la subida. Suele ser la API key mal puesta o el tracker caído. La conexión con los otros trackers no se comprueba antes: un fallo suyo se ve al subir.'),
  },
  {
    applies: t('Cualquiera'), condition: t('El repositorio de imágenes no responde'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Las capturas son obligatorias en la publicación, y se suben a ese repositorio antes de crear el torrent.'),
  },
  {
    applies: t('Cualquiera'), condition: t('qBittorrent sin configurar'),
    verdict: 'warn', verdictLabel: t('No bloquea'),
    why: t('La subida se completa igual. Lo único que pierdes es que el .torrent se añada solo a la cola al terminar; tendrías que añadirlo a mano para sembrar.'),
  },
  {
    applies: t('DarkPeers, OnlyEncodes+ e InfinityHD'),
    condition: t('Sin audio ni subtítulos en un idioma que el tracker acepte'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Son trackers en inglés, pero no piden que la obra sea inglesa: basta con audio o subtítulos en inglés. DarkPeers acepta igual los nórdicos y, si solo los subtítulos están en inglés o nórdico, pide además el audio original. InfinityHD pide subtítulos en inglés en todo lo que no es inglés, aunque lleve doblaje. En ReelFliX solo avisa: sin subtítulos en inglés, otra copia la puede sustituir. Sin diálogo (zxx) vale en todos.'),
  },
  {
    applies: t('Según el tracker'),
    condition: t('Grupo vetado, una serie donde solo se admiten películas, una resolución por debajo del mínimo o un tipo que el tracker no tiene'),
    verdict: 'blocked', verdictLabel: t('Bloquea'),
    why: t('Son normas de cada tracker: DarkPeers y OnlyEncodes+ vetan grupos de release, ReelFliX solo admite películas, InfinityHD pide 1080 o más y OnlyEncodes+ no tiene WEBRip ni HDTV. En un pack se mira cada capítulo.'),
  },
]

function VerdictCell({ verdict, label }: { verdict: Verdict; label?: string }) {
  return (
    <span className={`guia-veredicto guia-veredicto-${verdict}`}>
      <CheckStatusIcon status={VERDICT_ICON[verdict]} />
      {label ?? VERDICT_LABEL[verdict]}
    </span>
  )
}

function UploadConditionsContent() {
  return (
    <>
      <h3 className="guia-h4">{t('Castellano (eMuwarez)')}</h3>
      <p className="guia-texto guia-texto-inicio">
        {tj('eMuwarez exige castellano, pero no importa por dónde venga. Si el audio está en castellano, la condición ya se cumple y los subtítulos no se piden. Si el audio no está en castellano, entonces hacen falta subtítulos en castellano. El latino ({codigo}) es un idioma distinto y no vale como castellano. N.O.B.S acepta castellano o latino en el audio, o subtítulos en español; Milnueve acepta además catalán en el audio; Torrenteros pide castellano o latino en el audio (los subtítulos solos no valen). Lat-Team pide el audio original y el doblaje latino (sin él, subtítulos en español, con [SUBS], o el castellano, con [CAST], si el latino no existe).', { codigo: <code>es-419</code> })}
      </p>
      <div className="guia-desborde-x">
        <table className="data-table guia-tabla">
          <thead>
            <tr>
              <th>{t('Tipo')}</th><th>Audio</th><th>{t('Subtítulos')}</th><th>{t('Resultado')}</th><th>{t('Por qué')}</th>
            </tr>
          </thead>
          <tbody>
            {SPANISH_ROWS.map((r, i) => (
              <tr key={i}>
                <td className="guia-nowrap">{r.kind}</td>
                <td className="guia-mono">{r.audio}</td>
                <td className="guia-mono">{r.subs}</td>
                <td><VerdictCell verdict={r.verdict} label={r.verdictLabel} /></td>
                <td>{r.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="guia-texto">
        {tj('{titulo} Un archivo cuyas pistas no se han podido leer no se puede dar por bueno: «no lo hemos mirado» o «no se ha podido leer» no es prueba de que cumpla. Si el dato falta de forma persistente después de leer el MediaInfo, sospecha del archivo, no de la comprobación. Esto no afecta al contenido doblado, porque a ese le basta con el audio.', {
          titulo: <strong>{t('Cuando no hay datos, se bloquea.')}</strong>,
        })}
      </p>

      <h3 className="guia-h4 guia-h4-sep">{t('Otras condiciones que bloquean')}</h3>
      <div className="guia-desborde-x">
        <table className="data-table guia-tabla">
          <thead>
            <tr><th>{t('Aplica a')}</th><th>{t('Condición')}</th><th>{t('Resultado')}</th><th>{t('Por qué')}</th></tr>
          </thead>
          <tbody>
            {OTHER_CONDITION_ROWS.map((r, i) => (
              <tr key={i}>
                <td className="guia-nowrap">{r.applies}</td>
                <td>{r.condition}</td>
                <td><VerdictCell verdict={r.verdict} label={r.verdictLabel} /></td>
                <td>{r.why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="guia-h4 guia-h4-sep">{t('El audio de un pack: cuándo aparece CUSTOM')}</h3>
      <p className="guia-texto guia-texto-inicio">
        {tj('El nombre de un pack solo puede anunciar una pista que {todos}. Esa es toda la regla, y de ahí sale el resto:', {
          todos: <strong>{t('tengan todos los capítulos')}</strong>,
        })}
      </p>
      <ul className="guia-lista">
        <li>
          {t('Un idioma que en todos los capítulos viene con la misma pista se anuncia tal cual. Si dentro de cada capítulo ese idioma trae además una pista peor, se nombra la mejor: no es mentira, todos la tienen.')}
        </li>
        <li>
          {tj('Un idioma cuya pista {cambia} de un capítulo a otro no se puede resumir en una sola. Anunciar la mejor mentiría sobre los capítulos que solo traen la peor, así que se listan {variantes} y el nombre se marca {custom}.', {
            cambia: <strong>{t('cambia')}</strong>, variantes: <strong>{t('todas sus variantes')}</strong>, custom: <code>CUSTOM</code>,
          })}
        </li>
        <li>
          {tj('Un idioma que solo está en {algunos} capítulos es el mismo caso: falta en los demás, así que también marca {custom}.', {
            algunos: <strong>{t('algunos')}</strong>, custom: <code>CUSTOM</code>,
          })}
        </li>
      </ul>
      <p className="guia-texto">
        {tj('Los canales cuentan como parte de la pista: 5.1 en unos capítulos y 2.0 en otros ya es CUSTOM, porque quien se baje el pack no recibe 5.1 en todos. Y {custom} es {soloaudio}: un source o un proveedor mezclados no lo activan. Va justo antes del proveedor ({ejemplo}), como en el resto del catálogo de eMuwarez.', {
          custom: <code>CUSTOM</code>, soloaudio: <strong>{t('solo por el audio')}</strong>, ejemplo: <code>… 1080p CUSTOM BluRay x264 …</code>,
        })}
      </p>
      <div className="guia-desborde-x">
        <table className="data-table guia-tabla">
          <thead>
            <tr><th>{t('Los capítulos traen')}</th><th>{t('El pack se llama')}</th><th>{t('Por qué')}</th></tr>
          </thead>
          <tbody>
            {([
              [t('Todos: ENG TrueHD Atmos 7.1 + ESP DD+ 5.1'),
               'ENG TrueHD Atmos 7.1 ESP DD+ 5.1',
               t('Nadie se queda fuera: las dos pistas están en los diez capítulos.')],
              [t('5 con ENG DD+ Atmos 5.1 y 5 con ENG DD+ 5.1 (ESP y JPN iguales)'),
               'CUSTOM … ENG DD+ Atmos 5.1 ENG-ESP-JPN DD+ 5.1',
               t('El Atmos solo está en la mitad. Se anuncian las dos versiones del inglés y CUSTOM avisa de que no todos los capítulos son iguales.')],
              [t('Todos con ESP, el JPN solo en 4 capítulos'),
               'CUSTOM … ESP DD+ 5.1 JPN FLAC 2.0',
               t('El japonés se anuncia porque está, y CUSTOM avisa de que no está en todos.')],
              [t('ESP DD+ 5.1 en unos, ESP DD+ 2.0 en otros'),
               'CUSTOM … ESP-ENG DD+ 5.1 ESP DD+ 2.0',
               t('Mismo códec, distintos canales: sigue siendo otra pista.')],
              [t('Todos: ESP DD 5.1 + ENG DD 5.1'),
               'DUAL DD 5.1',
               t('Sin CUSTOM, DUAL y MULTI siguen valiendo: ahí sí es verdad que todos los capítulos traen esos idiomas.')],
            ] as [string, string, string][]).map(([tienen, nombre, why], i) => (
              <tr key={i}>
                <td>{tienen}</td>
                <td className="guia-mono">{nombre}</td>
                <td>{why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="guia-texto">
        {tj('Ojo con la última fila: {dual} y {multi} son atajos que prometen que el release trae esos idiomas. En un pack CUSTOM un mismo idioma puede salir en dos sitios, así que ahí no se usan: los idiomas se escriben uno a uno.', {
          dual: <code>DUAL</code>, multi: <code>MULTI</code>,
        })}
      </p>

      <h3 className="guia-h4 guia-h4-sep">{t('Una temporada con datos mezclados')}</h3>
      <p className="guia-texto guia-texto-inicio">
        {tj('Como el source, los códecs y los idiomas ya no tienen que coincidir, una temporada puede tener {varios} en esos campos. La ficha te los enseña todos ({ejemplo}) en vez de dejarlos en blanco. Pero al cruzarla con una petición, un campo mezclado se comporta como {nose}: no puede prometerse. Solo deja de importar si la petición no restringe ese campo.', {
          varios: <strong>{t('varios valores')}</strong>, ejemplo: <code>WEB-DL, BluRay</code>, nose: <strong>{t('«no lo sé»')}</strong>,
        })}
      </p>
      <div className="guia-desborde-x">
        <table className="data-table guia-tabla">
          <thead>
            <tr><th>{t('La petición pide')}</th><th>{t('Tu temporada tiene')}</th><th>{t('Resultado')}</th><th>{t('Por qué')}</th></tr>
          </thead>
          <tbody>
            {([
              ['1080p · WEB-DL', t('1080p · WEB-DL en todos'), 'ok', t('Coincidencia perfecta.')],
              [t('1080p · cualquier source'), '1080p · WEB-DL, BluRay', 'ok', t('La petición no restringe el source, así que la mezcla da igual.')],
              ['1080p · WEB-DL', '1080p · WEB-DL, BluRay', 'warn', t('No puedes prometer WEB-DL: la mitad de los capítulos no lo son.')],
              [t('720p · cualquier source'), t('1080p en todos'), 'ok', t('La comparación es «iguala o mejora», y 1080p supera lo pedido.')],
              ['1080p · WEB-DL', t('1080p, 720p mezclado'), 'warn', t('No puedes prometer una resolución que no tienen todos.')],
              [t('Sin resolución · cualquier source'), t('1080p, 720p mezclado'), 'ok', t('La comparación no tiene nada que exigir, y una resolución mezclada no bloquea el pack: solo avisa al subirlo.')],
              ['2160p · BluRay', '1080p · WEB-DL', 'blocked', t('Fallan los dos campos.')],
            ] as [string, string, Verdict, string][]).map(([pide, tengo, verdict, why], i) => (
              <tr key={i}>
                <td className="guia-mono">{pide}</td>
                <td className="guia-mono">{tengo}</td>
                <td><VerdictCell verdict={verdict} label={verdict === 'ok' ? t('Compatible') : verdict === 'warn' ? t('Parcial') : t('No compatible')} /></td>
                <td>{why}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="guia-texto">
        {tj('{ojo} Si la petición no pide resolución, la comparación no tiene nada que exigir y saldría Compatible aunque la temporada esté descuadrada. Como ese pack no se puede armar, se baja a Parcial y se explica el motivo: prometer algo que la subida va a rechazar es peor que no prometerlo.', {
          ojo: <strong>{t('Ojo con la penúltima fila.')}</strong>,
        })}
      </p>
    </>
  )
}

interface GuideSection {
  id: string
  label: string
  title: string
  render: () => React.ReactNode
}

const SECTIONS: GuideSection[] = [
  { id: 'formula', label: t('Fórmula del nombre'), title: t('Fórmula del nombre'), render: FormulaContent },
  { id: 'fields', label: t('Campos y de dónde los obtiene la aplicación'), title: t('Campos y de dónde los obtiene la aplicación'), render: FieldSourcesContent },
  { id: 'tech', label: t('Especificaciones técnicas (MediaInfo → Nombre)'), title: t('Especificaciones técnicas (MediaInfo → Nombre)'), render: TechSpecsContent },
  { id: 'examples', label: t('Ejemplos completos'), title: t('Ejemplos completos'), render: ExamplesContent },
  { id: 'rules', label: t('Reglas de nombrado de archivo'), title: t('Reglas de nombrado de archivo'), render: RulesContent },
  { id: 'upload', label: t('Condiciones de subida'), title: t('Condiciones de subida'), render: UploadConditionsContent },
]

// Los subtítulos de la sección abierta, para saltar a ellos: se leen del propio contenido, así que no hay que
// mantener una lista aparte cuando se añade una tabla.
function useSubtitulos(cuerpo: React.RefObject<HTMLElement | null>, seccion: string) {
  const [subtitulos, setSubtitulos] = useState<{ id: string; texto: string }[]>([])
  useEffect(() => {
    const el = cuerpo.current
    if (!el) return
    const lista = [...el.querySelectorAll<HTMLElement>('h3')].map((h, i) => {
      if (!h.id) h.id = `guia-${seccion}-${i}`
      return { id: h.id, texto: h.textContent ?? '' }
    })
    setSubtitulos(lista)
  }, [cuerpo, seccion])
  return subtitulos
}

// La sección abierta va en la URL (`/guide?seccion=rules`): así se puede enlazar a una sección concreta.
function seccionDeLaUrl(): string {
  const pedida = new URLSearchParams(window.location.search).get('seccion')
  return SECTIONS.some(s => s.id === pedida) ? pedida! : 'formula'
}

export function GuidePage() {
  const [openId, setOpenId] = useState<string>(seccionDeLaUrl)
  const openSection = SECTIONS.find(s => s.id === openId) ?? SECTIONS[0]
  const listaPestanas = useRef<HTMLDivElement>(null)
  const cuerpo = useRef<HTMLDivElement>(null)
  const subtitulos = useSubtitulos(cuerpo, openId)

  // Con la fila de secciones desplazable (≤768 px), la elegida se trae al centro de la fila: si llega por el enlace
  // (?seccion=) o con las flechas, puede estar fuera de la vista. Solo mueve la fila, nunca la página.
  useEffect(() => {
    const lista = listaPestanas.current
    const pestana = lista?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')
    if (!lista || !pestana || lista.scrollWidth <= lista.clientWidth) return
    const a = pestana.getBoundingClientRect(), fila = lista.getBoundingClientRect()
    const left = Math.max(0, lista.scrollLeft + (a.left - fila.left) - (lista.clientWidth - a.width) / 2)
    const reducido = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    lista.scrollTo?.({ left, behavior: reducido ? 'auto' : 'smooth' })
  }, [openId])

  function elegir(id: string) {
    setOpenId(id)
    cuerpo.current?.scrollTo?.({ top: 0 })
    // Sin entrada nueva en el historial: cambiar de sección no es cambiar de página.
    if (window.location.pathname === '/guide') {
      window.history.replaceState(window.history.state, '', `/guide?seccion=${id}`)
    }
  }

  // Flechas (arriba/abajo o izquierda/derecha según la disposición), Inicio y Fin: el foco y la sección van juntos.
  function alTeclear(e: React.KeyboardEvent<HTMLDivElement>) {
    const i = SECTIONS.findIndex(s => s.id === openId)
    const sig = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? (i + 1) % SECTIONS.length
      : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? (i - 1 + SECTIONS.length) % SECTIONS.length
      : e.key === 'Home' ? 0
      : e.key === 'End' ? SECTIONS.length - 1
      : -1
    if (sig < 0) return
    e.preventDefault()
    elegir(SECTIONS[sig].id)
    listaPestanas.current?.querySelectorAll<HTMLElement>('[role="tab"]')[sig]?.focus()
  }

  function saltarA(id: string) {
    const reducido = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    desplazarAlContenedor(document.getElementById(id), { behavior: reducido ? 'auto' : 'smooth', block: 'start' })
  }

  return (
    <div data-tour="guide-content" className="guia-pagina">
      <div className="page-header guia-cabecera">
        <div>
          <h1 className="page-title">{t('Guía')}</h1>
          <p className="guia-resumen">
            {t('Nomenclatura oficial de eMuwarez y de dónde obtiene la aplicación cada dato para construirla.')}
          </p>
        </div>
      </div>

      <div className="guia-cuerpo">
        {/* Las secciones: una lista a la izquierda con pantalla ancha y una fila que se desplaza con poca. La
            sección elegida se enseña debajo (o al lado), no en un modal. Fórmula del nombre es la de partida. */}
        <div
          className="guia-pestanas"
          role="tablist"
          aria-label={t('Secciones de la guía')}
          aria-orientation="vertical"
          ref={listaPestanas}
          onKeyDown={alTeclear}
        >
          {SECTIONS.map(s => {
            const active = s.id === openId
            return (
              <button
                key={s.id}
                id={`guia-pestana-${s.id}`}
                type="button"
                role="tab"
                aria-selected={active}
                aria-controls="guia-panel"
                tabIndex={active ? 0 : -1}
                onClick={() => elegir(s.id)}
                className={`guia-pestana${active ? ' guia-pestana-activa' : ''}`}
              >
                {s.label}
              </button>
            )
          })}
        </div>

        {/* Fills the remaining vertical space and scrolls internally — same
            fill+internal-scroll pattern as Biblioteca's Temporadas/Capítulos
            and Subidas' "Progreso de la subida", so long content (like the
            técnicas tables) never grows the page past the usual bottom margin. */}
        <div className="detail-card guia-panel" id="guia-panel" role="tabpanel" aria-labelledby={`guia-pestana-${openId}`}>
          <h2 className="guia-panel-titulo">{openSection.title}</h2>
          {subtitulos.length >= 3 && (
            <nav className="guia-saltos" aria-label={t('En esta sección')}>
              {subtitulos.map(sub => (
                <button key={sub.id} type="button" className="guia-salto" onClick={() => saltarA(sub.id)}>{sub.texto}</button>
              ))}
            </nav>
          )}
          <div className="guia-panel-cuerpo" ref={cuerpo} tabIndex={0} aria-label={t('Contenido de «{title}»', { title: openSection.title })}>
            {openSection.render()}
          </div>
        </div>
      </div>
    </div>
  )
}
