# Asistente de IA: nombres difíciles en las carpetas manuales

En una carpeta manual, eMuwarr identifica cada película o serie por los ids de su nombre o de su `.nfo` y, si no hay,
buscando en TMDb el título que saca del nombre del fichero. Con nombres raros (abreviados, sin título, en otro idioma,
con basura de la escena) esa búsqueda no encuentra nada y el título se queda «por identificar».

El asistente de IA es opcional y viene **apagado**. Encendido, la tarea «Identificar carpetas manuales» le pregunta a un
modelo de lenguaje qué es cada uno de esos títulos, busca en TMDb lo que contesta y, si TMDb lo tiene, lo deja como
**sugerencia de IA**. Nunca se confirma solo: la confirmas tú en «Identificar», y «Confirmar las sugeridas» no las toca.

## Qué proveedor usar

Funciona con cualquier modelo que hable una de estas dos API:

| Tipo de API | Para | URL base de ejemplo |
|---|---|---|
| `openai-chat` | Ollama, LM Studio, llama.cpp, OpenRouter, el endpoint compatible de Gemini, OpenAI… | `http://ollama:11434/v1` |
| `anthropic-messages` | Claude (API de Anthropic) | vacía = `https://api.anthropic.com` |

**Recomendado: un modelo local** (Ollama o LM Studio en tu NAS o tu PC), con uno pequeño que siga bien las instrucciones
(por ejemplo `qwen3:8b`). Con un proveedor en la nube, las rutas de los ficheros salen de tu máquina.

## Activarlo

1. Configuración → «Asistente de IA».
2. Elige el tipo de API, escribe la URL base y el modelo y, si el proveedor la pide, la clave. Guarda.
3. «Probar conexión» le pregunta por un nombre de ejemplo y te dice qué ha contestado.
4. Activa el interruptor.

La clave se guarda como las demás: no se vuelve a enseñar, no sale en los registros y no va en las copias de la
configuración.

## Qué se envía

Solo la ruta del fichero **relativa a la carpeta manual** (por ejemplo `Pelis/xq7.rarisimo.2019.mkv`; de una serie, la
de uno de sus capítulos), nunca la ruta completa del disco ni nada más. Se pide un JSON con título, año, tipo,
temporada, capítulos, título original y confianza; una respuesta que no lo sea se ignora.

## Cuánto pregunta

- Solo por títulos que ni los ids ni la búsqueda en TMDb han resuelto, y cada uno una vez (hasta que cambien sus ids).
- Como mucho 10 por pasada de la tarea, en el tiempo que le quede; el resto, en las siguientes.
- Si el proveedor falla (no responde, clave rechazada, cuota agotada), la pasada se para y lo vuelve a intentar con el
  intervalo normal de la tarea. Si solo rechaza una pregunta o contesta en blanco, ese título se marca y sigue con el
  siguiente. El registro de la tarea dice cuántas sugerencias ha hecho y por qué ha parado.
- Una pregunta no pasa del tiempo que le queda a la pasada: si no da para otra, espera a la siguiente.
- Con modelos que razonan (`qwen3`, `deepseek-r1`, los o-series de OpenAI) se descarta el bloque `<think>` y se toma
  el JSON de la respuesta.
