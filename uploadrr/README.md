# Uploadrr

![Python 3.15](https://img.shields.io/badge/python-3.15-3776AB?logo=python&logoColor=white)
[![Lint: ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff/)
[![Licencia: GPL-3.0](https://img.shields.io/badge/licencia-GPL--3.0-blue)](LICENSE)

Antes Uploadrr-EMU. Derivado de [Uploadrr](https://codeberg.org/CvT/Uploadrr) y dedicado a subir a **eMuwarez**,
un tracker UNIT3D (clave `EMU`). Prepara la subida (mediainfo, capturas, descripción, `.torrent`), busca duplicados,
sube y añade el torrent firmado a qBittorrent para sembrarlo.

Lo usa **[eMuwarr](../README.md)**, el servicio web autoalojado de este mismo repositorio que cruza la biblioteca de
Radarr/Sonarr con eMuwarez y lanza este script sin intervención en cada subida. También se puede usar a mano desde la terminal.

> [!NOTE]
> Solo se mantienen los trackers a los que sube eMuwarr, los que tienen tabla en `data/trackers/`. Solo sube
> películas y series: la música del Uploadrr original ya no está.

## Qué cambia respecto al Uploadrr original

- **No sube a ciegas.** Si la búsqueda de duplicados falla (error de red, HTTP distinto de 200, redirección al login,
  respuesta mal formada), no se sube. La búsqueda recorre todas las páginas de resultados y trata 1080p y 1080i como
  la misma resolución.
- **Subida robusta.** Repite el envío ante cortes y errores 5xx sin duplicar el torrent, y descarga el `.torrent`
  firmado por eMuwarez con la misma autenticación que la subida, reintentando mientras el tracker lo prepara.
- **Salida pensada para otro programa.** Sale con `0` solo si ha subido algo. Tras una subida imprime
  `Torrent URL: https://emu-warez.com/torrents/<id>` en su propia línea, y muestra el progreso (hash, capturas)
  aunque la salida no sea una terminal.
- **En español.** Prefiere el tráiler en español (también en series y anime) y el logo de la ficha en español cuando
  TMDb lo tiene. Firma propia en la descripción.
- **Arreglos de hosts de imágenes.** pixhost (migró a `.cc`) e imgbb. Si ningún host acepta las capturas, la subida
  falla en vez de salir sin imágenes.
- Si qBittorrent falla después de subir, la subida no cuenta como fallida.
- Dependencias directas con versión fija en `requirements.txt`.

## Requisitos

- Python 3.15 (es la versión que se prueba).
- `ffmpeg` y `mediainfo`.
- Para las capturas de un Dolby Vision perfil 5: `ffmpeg` 6.1 o posterior con libplacebo y un driver de Vulkan (en
  Debian, `mesa-vulkan-drivers`). Sin ellos, esas capturas no salen.
- Opcional: [mkbrr](https://github.com/autobrr/mkbrr) para crear el `.torrent` más rápido (la imagen de la app lo trae).
- Opcional: [oxipng](https://github.com/oxipng/oxipng) en el `PATH` para optimizar las capturas sin pérdida
  (`SCREENS.use_oxipng: true`; la imagen de la app lo trae). Sin él, las optimiza `ffmpeg`.
- Solo para discos Blu-ray completos (carpeta `BDMV` o ISO): [go-bdinfo](https://github.com/autobrr/go-bdinfo) en el
  `PATH` (la imagen de la app lo trae) y, para las capturas de una ISO, un `ffmpeg` con libbluray.

```bash
git clone https://github.com/Kisnov/eMuwarr.git
cd eMuwarr/uploadrr
pip install -r requirements.txt
```

## Configuración

Todo está en `data/config.yaml`. Para empezar, copia el ejemplo y rellena tus claves (no las subas nunca a git):

```bash
cp data/backup/example_config.yaml data/config.yaml
```

El cliente de torrents por defecto del ejemplo es `watch`, que copia cada `.torrent` en `TORRENT_CLIENTS.watch.watch_folder` (`~/testtorrents`): crea esa carpeta antes de la primera subida, o cambia `default_torrent_client` por tu cliente real.

Para eMuwarez hace falta:

| Clave | Qué es |
|---|---|
| `DEFAULT.tmdb` | API key de [TMDb](https://developer.themoviedb.org/docs/getting-started) (v3) |
| `TRACKERS.EMU.api_key` | API key de tu cuenta de eMuwarez |
| `SCREENS.img_hosts`, `SCREENS.API_KEYS` | Hosts de imágenes para las capturas, en orden de preferencia, y sus claves |
| `TORRENT_CLIENTS.qbit` | qBittorrent al que se añade el torrent para sembrarlo |
| `TORRENT_CLIENTS.qbit.qui_proxy_url` | Opcional: la URL del proxy de [qui](https://getqui.com/docs/features/reverse-proxy) (`http://qui:7476/proxy/<clave>`). Con ella se habla con qBittorrent a través de qui y sobran `qbit_url`, `qbit_port`, `qbit_user` y `qbit_pass` |

Con eMuwarr no hace falta tocarlo a mano: para cada subida, la aplicación escribe un config propio (tu
`config.yaml` más estas claves) en un fichero privado, se lo pasa con `--config <ruta absoluta>` y lo borra al
terminar. Tu `config.yaml` nunca se escribe. El resto de opciones están en `data/backup/example_config.yaml` y en la
[guía de configuración de Uploadrr](https://codeberg.org/CvT/Uploadrr/wiki/Full-Config-Guide).

## Uso

Así lo lanza eMuwarr para una película:

```bash
python upload.py "/ruta/a/la/película" -tk EMU -mt "Nombre del torrent" -tmdb 603 -ua -c movie -res 1080p
```

Para series, `-c tv` y además `-season S01` (y `-episode E01` si es un episodio suelto).

| Opción | Qué hace |
|---|---|
| `-tk EMU` | Tracker al que se sube |
| `-mt` | Nombre del torrent, en lugar del que generaría Uploadrr |
| `-tmdb` | ID de TMDb |
| `-ua` | Sin preguntas. Ante un posible duplicado o un grupo vetado, no sube |
| `-c` | Categoría: `movie` o `tv`. También acepta `fanres` y `sports`, heredadas de Uploadrr |
| `-rs`, `--resume` | Reanuda: conserva y reutiliza lo que `tmp/<nombre>` tiene marcado como hecho (capturas, `.torrent`). Sin él, esa carpeta se borra entera antes de empezar cada ítem |
| `-res` | Resolución: `2160p`, `1080p`, `1080i`, `720p`, `576p`, `576i`, `480p`, `480i`, `4320p`, `8640p` u `other` |

`python upload.py --help` lista todas las opciones.

**Pasos hechos:** al terminar las capturas y el `.torrent`, Uploadrr lo anota en `tmp/<nombre>/meta.json`
(`pasos_hechos`) e imprime `Step done: screenshots` y `Step done: torrent`. Con `--resume` los pasos ya hechos se
reutilizan (y se vuelven a imprimir); un `BASE.torrent` sin marca o que no se puede leer se rehace. La marca de
«subido al tracker» sigue siendo `Torrent URL:`.

**Código de salida:** `0` solo si se ha subido. Un duplicado, un rechazo del tracker, un ID de TMDb sin ficha, una
carpeta sin vídeo o cualquier error que impida la subida salen con `1`. Un fallo de qBittorrent después de subir
no cambia el `0`.

## Desarrollo

```bash
pip install pytest
python -m pytest tests -q -p no:cacheprovider
```

Las pruebas lanzan la búsqueda de duplicados y la subida contra un tracker UNIT3D falso en local, sin salir de la máquina. En cada
PR de eMuwarr, el CI pasa las reglas graves de `ruff`, `compileall` y estas pruebas con cobertura, que sube a Codecov.
El CI falla si la cobertura total baja del 55 % (sin contar el código heredado que omite `pyproject.toml`).

Dependabot propone cada semana las versiones nuevas de `requirements.txt`, cuando llevan 7 días publicadas: las
menores y los parches juntos en un PR, y cada versión mayor en el suyo. Las de seguridad no esperan esos 7 días:
llegan en cuanto un aviso tiene versión corregida.

[`AGENTS.md`](AGENTS.md) recoge el contrato con la aplicación (qué líneas de la salida lee y qué claves de la configuración
toca): si cambias una de ellas, cambia la aplicación en el mismo PR.

## Origen y créditos

[Upload-Assistant](https://github.com/L4GSP1KE/Upload-Assistant) de L4G →
[Uploadrr](https://codeberg.org/CvT/Uploadrr) de CvT →
[Uploadrr-EMU](https://codeberg.org/ccx94/Uploadrr-EMU) de ccx94, que añadió eMuwarez → [Kisnov/Uploadrr-EMU](https://github.com/Kisnov/Uploadrr-EMU) →
esta carpeta de eMuwarr, desde noviembre de 2026, con su historial.

Desde octubre de 2026 es un proyecto independiente: no forma parte de la red de forks de GitHub ni se sincroniza
con los proyectos anteriores. Los cambios de ahí se traen a mano si interesan.

Todo el código de base es de L4G, CvT y quienes contribuyeron a esos proyectos. Licencia GPL-3.0, ver
[LICENSE](LICENSE).
