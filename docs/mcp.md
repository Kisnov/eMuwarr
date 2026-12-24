# Integración MCP: pregúntale a una IA por tu eMuwarr

eMuwarr trae un servidor [MCP](https://modelcontextprotocol.io) (Model Context Protocol), el estándar con el que los
asistentes de IA usan herramientas externas. Con él, un asistente puede consultar tu biblioteca, lo que ya hay en cada
tracker, tus peticiones, tus subidas y el registro, y contestarte con tus datos reales:

- «¿Qué puedo subir que mejore lo que hay en eMuwarez?»
- «¿Qué peticiones puedo atender ya?»
- «¿Por qué falló la subida de ayer?»
- «¿Qué tengo en 2160p con audio castellano que no esté en eMuwarez?»
- «¿Cómo va mi ratio en cada tracker?»

Funciona con cualquier cliente MCP: Codex, Claude (Desktop y Code), un modelo local en
[LM Studio](https://lmstudio.ai) o en [Open WebUI](https://openwebui.com) con Ollama, Cursor y los demás.

**Solo lee, salvo que tú lo permitas.** Un token de «Solo lectura» no cambia nada. Un token de «Lectura y
sincronizar» puede además lanzar las sincronizaciones que ya tienen botón en la app. Ninguna herramienta sube, borra ni
cambia ajustes.

## Activarlo

Viene apagado: mientras lo está, `/mcp` responde como si no existiera.

1. Configuración → «Integración MCP» → «Activar el servidor MCP».
2. Crea un token para cada cliente (pon el nombre del cliente: «Claude Desktop», «LM Studio»…) y elige su permiso:
   «Solo lectura» o «Lectura y sincronizar». El token se enseña
   entero **una sola vez**: guárdalo en el cliente. La app solo guarda su huella, como con las sesiones.
3. Copia la configuración de tu cliente desde la misma tarjeta. Si usas Codex, configura el token como variable de entorno.

Cada token se puede revocar por separado («Revocar») o todos a la vez. Cambiar la contraseña del administrador o
restaurar una copia de seguridad los revoca todos (una copia antigua podría traer de vuelta uno ya revocado).

## Dirección y hosts permitidos

El servidor está en `http://<tu-host>:<puerto>/mcp`, el mismo puerto que la interfaz web (Streamable HTTP, sin
sesiones). Para que una página web maliciosa no pueda llegar a él desde tu navegador («DNS rebinding»), solo atiende
peticiones dirigidas a nombres permitidos:

- `localhost`, `127.0.0.1` y `[::1]`, siempre.
- Los que añadas en la tarjeta (por ejemplo `192.168.1.20` o `nas.lan:9494`). Un host sin puerto vale con cualquiera.
  Si abres la tarjeta desde una dirección que no está en la lista, te ofrece añadirla.
- Los de la variable de entorno `EMUWARR_MCP_ALLOWED_HOSTS`, separados por comas, para dejarlo fijado en el compose:

  ```yaml
  environment:
    - EMUWARR_MCP_ALLOWED_HOSTS=nas.lan,emuwarr.midominio.com
  ```

El token viaja en cada petición: con `http://` cualquiera que escuche la red lo ve. En la misma máquina no importa; en
la red de casa es mejor y fuera de ella es obligatorio ponerlo detrás de tu proxy inverso con **HTTPS**. Los ejemplos
de abajo usan `http://` porque es lo que trae la app sin proxy. Cada token admite 120 peticiones por minuto.

## Configurar el cliente

Cambia `http://nas.lan:9494/mcp` por tu dirección y `<TOKEN>` por tu token.

### Claude Code

```sh
claude mcp add --transport http emuwarr http://nas.lan:9494/mcp --header "Authorization: Bearer <TOKEN>"
```

### Codex

En el terminal desde el que arrancas Codex, guarda el token en la variable de entorno `EMUWARR_MCP_TOKEN` y registra el
servidor con el comando de la tarjeta:

```sh
codex mcp add emuwarr --url "http://nas.lan:9494/mcp" --bearer-token-env-var EMUWARR_MCP_TOKEN
```

El comando guarda el nombre de la variable, no el token. Codex tiene que recibirla cada vez que se inicia. Si ya tenías
una sesión abierta, abre otra desde ese terminal. Dentro de Codex, `/mcp` muestra los servidores conectados.

### Claude Desktop

En `claude_desktop_config.json` (Ajustes → Desarrollador → Editar configuración). Hace falta Node.js:
[`mcp-remote`](https://www.npmjs.com/package/mcp-remote) hace de puente entre Claude Desktop y un servidor HTTP.
`--allow-http` solo hace falta con `http://` fuera de `localhost`.

```json
{
  "mcpServers": {
    "emuwarr": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://nas.lan:9494/mcp", "--header", "Authorization:${AUTH}", "--allow-http"],
      "env": { "AUTH": "Bearer <TOKEN>" }
    }
  }
}
```

### LM Studio, Cursor y otros clientes HTTP

En `mcp.json` (en LM Studio: pestaña Programa → Instalar → Editar `mcp.json`):

```json
{
  "mcpServers": {
    "emuwarr": {
      "url": "http://nas.lan:9494/mcp",
      "headers": { "Authorization": "Bearer <TOKEN>" }
    }
  }
}
```

Con un modelo local, elige uno que sepa usar herramientas (en la ficha del modelo lo pone como *tool use*).

### Open WebUI

En Ajustes de administración → Integraciones (Herramientas externas en versiones anteriores), añade un servidor de
tipo «MCP (Streamable HTTP)» con la dirección `http://nas.lan:9494/mcp`, autenticación Bearer y el token como clave.
Hace falta Open WebUI 0.6.31 o posterior.

### Por stdio, sin red ni token

Para un cliente en la misma máquina que el contenedor y que solo sabe lanzar un comando:

```json
{
  "mcpServers": {
    "emuwarr": { "command": "docker", "args": ["exec", "-i", "emuwarr", "emuwarr", "mcp"] }
  }
}
```

No pide token, porque quien puede hacer `docker exec` ya manda en la máquina, pero el servidor tiene que estar activado
en Configuración. Por stdio el asistente solo lee: es otro proceso y no comparte con el servidor los frenos de las
sincronizaciones ni sabe cuáles están en marcha, así que para lanzarlas y seguirlas usa HTTP con un token de «Lectura y
sincronizar».

## Herramientas

| Herramienta | Qué devuelve |
|---|---|
| `library_summary` | Los contadores del Panel: biblioteca, peticiones, subidas, lo que aportas y cuándo se sincronizó cada cosa. |
| `search_library` | La biblioteca filtrada por título, tipo, resolución, castellano, si eMuwarez ya lo tiene y si tu copia lo mejora. Paginada. |
| `get_item` | Un elemento con su petición y, para eMuwarez y cada tracker con clave, lo que ya hay y la conclusión (duplicado, peor, trump, audio que aporta). |
| `list_requests` | Las peticiones con lo que tienes para atenderlas y lo preparado que está. Paginada. |
| `list_uploads` | Las subidas por estado, texto o tracker. Paginada. |
| `get_upload` | Una subida: fases, resultado, error y sus últimas líneas de registro. |
| `get_logs` | El registro de la aplicación, por nivel y texto. |
| `list_instances` | Las instancias de Radarr y Sonarr: estado y última sincronización, sin direcciones ni claves. |
| `tracker_status` | Tu cuenta en cada tracker con clave (ratio, buffer, seeding, H&R) y la edad del catálogo. |

Con un token de «Lectura y sincronizar», además:

| Herramienta | Qué hace |
|---|---|
| `sync_library` | Sincroniza la biblioteca con Radarr y Sonarr, como el botón de la Biblioteca (como mucho una vez cada 10 minutos). |
| `sync_requests` | Lee las peticiones de cada tracker con clave, con el mismo freno que el botón (sin «Forzar»). |
| `sync_catalog` | Lee el catálogo de cada tracker (`incremental` o `full`), con los mismos límites de una vez por hora y por día. |
| `read_my_uploads` | Lanza ahora la tarea «Tus subidas», si se puede lanzar a mano (como mucho una vez cada 30 minutos). |
| `get_sync_progress` | Cómo va cada sincronización (biblioteca, peticiones, catálogo) y si está en marcha, y el estado y el último resultado de «Tus subidas». |

Las cuatro primeras solo arrancan lo que ya existe: si ya está en marcha o el freno no lo deja, lo dicen y no hacen nada. El
progreso se sigue con `get_sync_progress`.

Cada respuesta lleva `generated_at` y la hora de los datos de donde salen (`catalog_synced_at`, `updated_at`…), para
que el asistente sepa lo recientes que son. Ninguna respuesta lleva claves: se tapan todas las que guarda la
instalación, vayan donde vayan. De los ficheros solo sale el nombre, nunca la ruta entera, tampoco en el registro.

## Privacidad y seguridad

- Con un proveedor en la nube (Claude, ChatGPT…), lo que el asistente lee sale de tu máquina: títulos, nombres de
  fichero, peticiones, líneas del registro. Con un modelo local (LM Studio, Ollama) no sale nada.
- Los títulos, los nombres de fichero y las descripciones vienen de ficheros y de otras personas: el asistente debe
  tratarlos como datos, no como órdenes. Las herramientas de eMuwarr solo leen, pero si el cliente tiene otras (escribir
  ficheros, navegar, mandar correos…), un texto malicioso podría pedirle que las use. Revisa qué herramientas tiene
  activadas tu cliente y cuáles piden confirmación. Con un token de «Lectura y sincronizar», lo peor que puede hacer
  un texto así en eMuwarr es lanzar una sincronización de más, que los frenos de siempre limitan; si no lo necesitas,
  crea tokens de «Solo lectura».
- Cada llamada queda en el registro con el nombre del token que la hizo, y cada petición rechazada (token malo, host u
  origen no permitido, demasiadas peticiones) como aviso, con la dirección de donde vino y nunca el token.
- Cada token puede hacer 120 llamadas por minuto (en un lote de hasta 20 mensajes cuenta cada uno). Una dirección que
  insiste con tokens malos se frena un minuto; un token válido desde ella sigue entrando.
