# Contribuir

Gracias por querer ayudar. eMuwarr lo mantiene una sola persona, así que cuanto más concreto sea lo que propones,
antes se podrá revisar.

## Reportar un fallo o proponer algo

Abre un [issue](https://github.com/Kisnov/eMuwarr/issues/new/choose) con la plantilla de fallo o de sugerencia. Un
fallo de seguridad no va en un issue: sigue [`SECURITY.md`](SECURITY.md). No pegues nunca API keys, passkeys ni tokens.

## Ramas

- `dev` es la rama por defecto: todo el trabajo y todos los PR van ahí.
- `main` es siempre la última versión publicada. Solo avanza cuando se publica una versión; no abras PR contra `main`.
- Nombra la rama por lo que hace: `feat/…`, `fix/…`, `docs/…` o `chore/…`. El prefijo pone la etiqueta del PR y decide
  en qué apartado de las notas de la versión sale.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/es/) en una línea, en inglés, contando lo que cambia
para quien usa la aplicación: `fix: upload uses the uploads-folder link`. El título del PR va en castellano, porque
sale tal cual en las notas de la versión. El código nuevo, sus comentarios y la descripción del PR, en inglés; la
interfaz, en castellano. Un cambio por PR.

## Antes de abrir el PR

Pasa los tests del backend y las comprobaciones del frontend (los comandos están en
[Desarrollo](README.md#desarrollo)). Los tests del backend necesitan Linux: hardlinks, `mediainfo` y `mkvtoolnix`.

Si el cambio toca el contrato con [Uploadrr](uploadrr/) (argumentos, claves de `config.yaml` o líneas de
salida que se leen), cambia los dos lados en el mismo PR: [`AGENTS.md`](AGENTS.md) explica cómo. Un cambio en
`uploadrr/` pasa también sus tests.

## Revisión

El CI corre en cada PR. Cada PR de una rama de este repo construye además la imagen `ghcr.io/kisnov/emuwarr:pr-<número>`
para probarlo antes de fusionarlo. CodeRabbit revisa solo los PR a `dev`; los que van sobre otra rama, cuando se le pide
con un comentario `@coderabbitai review`.
Qodo y PR-Agent (con el plan gratuito de Gemini, `.github/workflows/pr-agent.yml`) revisan cada PR al abrirlo.

## Licencia

Al contribuir aceptas que tu código se publique bajo la [GPL-3.0-or-later](LICENSE), como el resto del proyecto.
