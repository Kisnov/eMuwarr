# Uploadrr

La parte de [eMuwarr](../README.md) que hace las subidas: prepara mediainfo, capturas, descripción y `.torrent`,
busca duplicados, sube al tracker y añade el torrent firmado a qBittorrent. eMuwarr la lanza sola en cada subida y va
incluida en su imagen, así que no hay que instalarla aparte. Esta página es para usarla a mano desde la terminal.

> [!NOTE]
> Solo se mantienen los trackers a los que sube eMuwarr, los que tienen tabla en `data/trackers/`. Solo sube
> películas y series: la música del Uploadrr original ya no está.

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
cd uploadrr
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

El código de salida es `0` solo si se ha subido algo.

Para tocar el código: [referencia del subproceso](../docs/uploadrr.md) (contrato con la aplicación, pruebas y CI).

## Origen y licencia

[Upload-Assistant](https://github.com/L4GSP1KE/Upload-Assistant) de L4G →
[Uploadrr](https://codeberg.org/CvT/Uploadrr) de CvT →
[Uploadrr-EMU](https://codeberg.org/ccx94/Uploadrr-EMU) de ccx94, que añadió eMuwarez →
[Kisnov/Uploadrr-EMU](https://github.com/Kisnov/Uploadrr-EMU) → esta carpeta. Desde octubre de 2026 no se sincroniza con
los proyectos anteriores. Licencia GPL-3.0, ver [LICENSE](LICENSE).
