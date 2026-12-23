import { useCallback, useEffect, useState } from 'react'
import {
  createMcpToken, getMcp, revokeAllMcpTokens, revokeMcpToken, updateMcp, type McpStatus,
} from '../../../api/mcp'
import { useAlEntrar } from '../../../context/SeccionVisible'
import { Modal } from '../../../components/Modal'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { Interruptor } from '../Campo'
import { formatDate, timeAgo } from '../../../utils/format'
import { t, tj } from '../../../i18n'

const DOCS_URL = 'https://github.com/Kisnov/eMuwarr/blob/dev/docs/mcp.md'
const PLACEHOLDER = '<TOKEN>'

export const McpIcon = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <path d="M9 3v4M15 3v4M7 7h10v4a5 5 0 0 1-10 0z" /><path d="M12 16v5" />
  </svg>
)

/** Whether `host` (what the browser shows, host[:port]) is in the list: an entry without a port takes any port. */
export function hostAllowed(host: string, allowed: string[]): boolean {
  const h = host.toLowerCase()
  const bare = h.startsWith('[') ? h.slice(0, h.indexOf(']') + 1) : h.split(':')[0]
  return allowed.includes(h) || allowed.includes(bare)
}

interface Snippet { id: string; title: string; how: string; code: string }

/** The copy-paste configuration of each kind of client, with the endpoint and, where needed, the new token. */
export function snippets(url: string, token: string): Snippet[] {
  const isLocal = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:|\/)/.test(url)
  const allowHttp = url.startsWith('http://') && !isLocal ? ', "--allow-http"' : ''
  return [
    {
      id: 'claude-code', title: 'Claude Code',
      how: t('Ejecuta esto en un terminal:'),
      code: `claude mcp add --transport http emuwarr ${url} --header "Authorization: Bearer ${token}"`,
    },
    {
      id: 'codex', title: 'Codex',
      how: t('Guarda el token en la variable de entorno EMUWARR_MCP_TOKEN del terminal desde el que abres Codex y ejecuta:'),
      code: `codex mcp add emuwarr --url "${url}" --bearer-token-env-var EMUWARR_MCP_TOKEN`,
    },
    {
      id: 'claude-desktop', title: 'Claude Desktop',
      how: t('En claude_desktop_config.json (Ajustes → Desarrollador → Editar configuración). Necesita Node.js: mcp-remote hace de puente.'),
      code: `{
  "mcpServers": {
    "emuwarr": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "${url}", "--header", "Authorization:\${AUTH}"${allowHttp}],
      "env": { "AUTH": "Bearer ${token}" }
    }
  }
}`,
    },
    {
      id: 'http', title: t('LM Studio y otros clientes HTTP'),
      how: t('En mcp.json (en LM Studio: Programa → Instalar → Editar mcp.json), el formato que leen también Cursor y otros:'),
      code: `{
  "mcpServers": {
    "emuwarr": {
      "url": "${url}",
      "headers": { "Authorization": "Bearer ${token}" }
    }
  }
}`,
    },
    {
      id: 'open-webui', title: 'Open WebUI',
      how: t('En Ajustes de administración → Integraciones (Herramientas externas en versiones anteriores), añade un servidor de tipo «MCP (Streamable HTTP)» con autenticación Bearer:'),
      code: `URL: ${url}\nKey: ${token}`,
    },
    {
      id: 'stdio', title: t('Por stdio (sin red ni token)'),
      how: t('Para un cliente en la misma máquina que el contenedor que solo sabe lanzar un comando:'),
      code: `{
  "mcpServers": {
    "emuwarr": { "command": "docker", "args": ["exec", "-i", "emuwarr", "emuwarr", "mcp"] }
  }
}`,
    },
  ]
}

function scopeLabel(scope: string): string {
  if (scope === 'read') return t('Solo lectura')
  if (scope === 'process') return t('Lectura y sincronizar')
  return scope
}

type Confirmation = { kind: 'one'; id: number; name: string } | { kind: 'all' }

// ---------- Integración MCP ----------
// Lets an AI client read the library, requests and uploads
// through /mcp. Off by default; each client gets its own token, shown once.
export function McpCard({ open = true }: { open?: boolean }) {
  const [status, setStatus] = useState<McpStatus | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [clientName, setClientName] = useState('')
  const [scope, setScope] = useState('read')
  const [newHost, setNewHost] = useState('')
  const [created, setCreated] = useState<{ id: number; name: string; secret: string } | null>(null)
  const [confirming, setConfirming] = useState<Confirmation | null>(null)

  const load = useCallback(async () => {
    setLoadError(false)
    try {
      const fresh = await getMcp()
      setStatus(fresh)
      // Revoked elsewhere (a new password, another tab): its secret must not stay on screen.
      setCreated(n => n && fresh.tokens.some(tk => tk.id === n.id) ? n : null)
    } catch { setLoadError(true) }
  }, [])
  useAlEntrar(() => { void load() })
  // Settings keeps an opened area mounted: read again each time it is opened.
  useEffect(() => { if (open) void load() }, [open, load])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setMsg(null)
    try {
      await action()
    } catch (e: unknown) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy(false)
    }
  }

  const url = `${window.location.origin}${status?.path ?? '/mcp'}`
  const host = window.location.host
  const allHosts = status ? [...status.local_hosts, ...status.env_hosts, ...status.allowed_hosts] : []
  const thisHostAllowed = !status || hostAllowed(host, allHosts)

  const saveHosts = (hosts: string[]) => run(async () => {
    setStatus(await updateMcp({ allowed_hosts: hosts }))
    setNewHost('')
  })

  const create = () => run(async () => {
    const result = await createMcpToken(clientName.trim(), scope)
    setCreated({ id: result.token.id, name: result.token.name, secret: result.secret })
    setClientName('')
    setScope('read')
    // The token exists now: a failed re-read must not say the creation failed. The new token goes into the list as
    // the server returned it, and the re-read, when it answers, replaces the whole list.
    setStatus(prev => (prev && !prev.tokens.some(tk => tk.id === result.token.id)
      ? { ...prev, tokens: [...prev.tokens, result.token] } : prev))
    try {
      setStatus(await getMcp())
    } catch { /* the list already holds the new token */ }
  })

  function confirm() {
    const c = confirming
    setConfirming(null)
    if (!c) return
    void run(async () => {
      setStatus(c.kind === 'all' ? await revokeAllMcpTokens() : await revokeMcpToken(c.id))
      // A revoked secret must not stay on screen nor in the configurations below.
      if (c.kind === 'all' || c.id === created?.id) setCreated(null)
    })
  }

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text)
      setMsg({ ok: true, text: t('✓ Copiado.') })
    } catch {
      // The clipboard only exists over https or on localhost.
      setMsg({ ok: false, text: t('No se pudo copiar: selecciónalo y cópialo a mano.') })
    }
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<McpIcon size={18} />}
        titulo={t('Integración MCP')}
        descripcion={t('Deja que un asistente de IA (Codex, Claude o un modelo local en LM Studio u Open WebUI) consulte tu biblioteca, lo que ya hay en cada tracker, tus peticiones, subidas y registros. Con un token de solo lectura no cambia nada; uno de «Lectura y sincronizar» también puede lanzar las sincronizaciones. Ninguno sube ni borra.')}
        lateral={status === null ? undefined : (
          <span className={`aj-estado aj-estado--${status.enabled ? 'ok' : 'neutro'}`}>
            {status.enabled && <span className="aj-estado__punto" aria-hidden />}
            {status.enabled ? t('Activado') : t('Desactivado')}
          </span>
        )}
      />
      {status === null ? (
        loadError ? (
          <p className="form-hint">
            {t('No se pudo cargar el estado del servidor MCP.')}{' '}
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => { void load() }}>{t('Reintentar')}</button>
          </p>
        ) : (
          <p className="form-hint">{t('Cargando…')}</p>
        )
      ) : (
        <div className="mcp">
          <Interruptor
            etiqueta={t('Activar el servidor MCP')}
            ayuda={tj('Apagado, {path} responde como si no existiera.', { path: <code>/mcp</code> })}
            marcado={status.enabled}
            onCambio={v => { if (!busy) void run(async () => setStatus(await updateMcp({ enabled: v }))) }}
          />

          <section className="mcp__bloque" aria-labelledby="mcp-direccion">
            <h3 id="mcp-direccion" className="mcp__titulo">{t('Dirección')}</h3>
            <div className="widget-clave">
              <input className="form-input widget-clave__valor" readOnly value={url} aria-label={t('Dirección del servidor MCP')}
                onFocus={e => e.currentTarget.select()} />
              <button className="btn btn-secondary btn-sm" type="button" onClick={() => { void copy(url) }}>{t('Copiar')}</button>
              <p className="form-hint">
                {t('Fuera de tu red, ponlo detrás de tu proxy inverso con HTTPS: el token viaja en cada petición.')}
              </p>
            </div>
          </section>

          <section className="mcp__bloque" aria-labelledby="mcp-hosts">
            <h3 id="mcp-hosts" className="mcp__titulo">{t('Hosts permitidos')}</h3>
            <p className="form-hint mcp__texto">
              {t('Solo responde a peticiones dirigidas a uno de estos nombres (contra el «DNS rebinding»). Un host sin puerto vale con cualquiera.')}
            </p>
            <ul className="mcp__hosts">
              {status.local_hosts.map(h => <li key={`l-${h}`} className="mcp__host"><code>{h}</code></li>)}
              {status.env_hosts.map(h => (
                <li key={`e-${h}`} className="mcp__host" title={t('Puesto con EMUWARR_MCP_ALLOWED_HOSTS')}><code>{h}</code> <span className="form-hint">{t('(variable de entorno)')}</span></li>
              ))}
              {status.allowed_hosts.map(h => (
                <li key={`s-${h}`} className="mcp__host">
                  <code>{h}</code>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                    aria-label={t('Quitar {host}', { host: h })}
                    onClick={() => { void saveHosts(status.allowed_hosts.filter(x => x !== h)) }}>{t('Quitar')}</button>
                </li>
              ))}
            </ul>
            {!thisHostAllowed && (
              <p className="form-hint mcp__texto">
                {tj('Lo estás viendo en {host}, que no está en la lista: un cliente que use esta dirección recibirá un error.', { host: <code>{host}</code> })}{' '}
                <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                  onClick={() => { void saveHosts([...status.allowed_hosts, host]) }}>{t('Añadir {host}', { host })}</button>
              </p>
            )}
            <form className="mcp__fila" onSubmit={e => { e.preventDefault(); if (newHost.trim()) void saveHosts([...status.allowed_hosts, newHost.trim()]) }}>
              <input className="form-input" value={newHost} onChange={e => setNewHost(e.target.value)}
                placeholder={t('nas.lan:9494 o emuwarr.midominio.com')} aria-label={t('Host que añadir')} />
              <button className="btn btn-secondary btn-sm" type="submit" disabled={busy || !newHost.trim()}>{t('Añadir')}</button>
            </form>
          </section>

          <section className="mcp__bloque" aria-labelledby="mcp-tokens">
            <h3 id="mcp-tokens" className="mcp__titulo">{t('Tokens')}</h3>
            <p className="form-hint mcp__texto">
              {t('Uno por cliente, para poder revocarlo sin tocar los demás. Cambiar la contraseña los revoca todos.')}
            </p>
            {created && (
              <div className="widget-clave">
                <input className="form-input widget-clave__valor" readOnly value={created.secret}
                  aria-label={t('Token de {name}', { name: created.name })} onFocus={e => e.currentTarget.select()} />
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => { void copy(created.secret) }}>{t('Copiar')}</button>
                <p className="form-hint">{t('Guárdalo ahora: no se vuelve a mostrar.')}</p>
              </div>
            )}
            <form className="mcp__fila" onSubmit={e => { e.preventDefault(); if (clientName.trim()) void create() }}>
              <input className="form-input" value={clientName} maxLength={60} onChange={e => setClientName(e.target.value)}
                placeholder={t('Nombre del cliente (p. ej. Claude Desktop)')} aria-label={t('Nombre del cliente')} />
              {status.scopes.length > 1 && (
                <select className="form-input mcp__permiso" value={scope} onChange={e => setScope(e.target.value)}
                  aria-label={t('Permiso del token')}>
                  {status.scopes.map(s => <option key={s} value={s}>{scopeLabel(s)}</option>)}
                </select>
              )}
              <button className="btn btn-secondary btn-sm" type="submit" disabled={busy || !clientName.trim()}>{t('Crear token')}</button>
            </form>
            {status.tokens.length > 0 ? (
              <div className="sesiones-lista" role="region" aria-label={t('Tokens')}>
                {status.tokens.map(tk => (
                  <div key={tk.id} className="mcp__token">
                    <div>
                      <div className="sesiones-lista__nombre">
                        <span>{tk.name}</span>
                        <span className="badge">{scopeLabel(tk.scope)}</span>
                      </div>
                      <div className="form-hint aj-meta">
                        <span>{t('creado el {date}', { date: formatDate(tk.created_at) })}</span>
                        <span>{tk.last_used_at ? t('usado {time}', { time: timeAgo(tk.last_used_at) }) : t('sin usar todavía')}</span>
                      </div>
                    </div>
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                      onClick={() => setConfirming({ kind: 'one', id: tk.id, name: tk.name })}>{t('Revocar')}</button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="form-hint">{t('Todavía no hay ningún token.')}</p>
            )}
            {status.tokens.length > 1 && (
              <button className="btn btn-secondary btn-sm" type="button" disabled={busy} data-no-autofocus
                onClick={() => setConfirming({ kind: 'all' })}>{t('Revocar todos')}</button>
            )}
          </section>

          <section className="mcp__bloque" aria-labelledby="mcp-config">
            <h3 id="mcp-config" className="mcp__titulo">{t('Configurar el cliente')}</h3>
            {snippets(url, created?.secret ?? PLACEHOLDER).map(s => (
              <details key={s.id} className="mcp__cliente">
                <summary>{s.title}</summary>
                <p className="form-hint">{s.how}</p>
                <pre className="mcp__codigo"><code>{s.code}</code></pre>
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => { void copy(s.code) }}>{t('Copiar')}</button>
              </details>
            ))}
            <p className="form-hint mcp__texto">
              {tj('Ejemplos de preguntas y más detalles en la {guia}.', {
                guia: <a href={DOCS_URL} target="_blank" rel="noreferrer">{t('guía de la integración MCP')}</a>,
              })}
            </p>
          </section>

          {msg && (
            <p role={msg.ok ? 'status' : 'alert'} className={`aj-resultado aj-resultado--${msg.ok ? 'ok' : 'error'} widget-aviso`}>{msg.text}</p>
          )}
        </div>
      )}
      {confirming && (
        <Modal titulo={confirming.kind === 'all' ? t('Revocar todos los tokens') : t('Revocar el token de {name}', { name: confirming.name })}
          onClose={() => setConfirming(null)} className="modal-estrecho">
          <div className="modal-body">
            <p className="menores-sin-guardar-texto">
              {confirming.kind === 'all'
                ? t('Ningún cliente podrá usar el servidor MCP hasta que le crees un token nuevo.')
                : t('Ese cliente dejará de poder usar el servidor MCP hasta que le crees un token nuevo.')}
            </p>
            <div className="menores-sin-guardar-acciones">
              <button type="button" className="btn btn-secondary" onClick={() => setConfirming(null)} autoFocus>{t('Cancelar')}</button>
              <button type="button" className="btn btn-danger" onClick={confirm}>{t('Revocar')}</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
