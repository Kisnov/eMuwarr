import { useCallback, useEffect, useRef, useState } from 'react'
import { getAi, testAi, updateAi, type AiStatus } from '../../../api/ai'
import { useAlEntrar } from '../../../context/SeccionVisible'
import { useUnsavedGuard } from '../../../utils/unsavedGuard'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { Campo, EstadoSecreto, Interruptor } from '../Campo'
import { t } from '../../../i18n'

export const AiIcon = ({ size }: { size: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
    <path d="M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z" /><path d="M18 15l.9 2.1L21 18l-2.1.9L18 21l-.9-2.1L15 18l2.1-.9z" />
  </svg>
)

const OPENAI = 'openai-chat'

function apiLabel(type: string): string {
  if (type === OPENAI) return t('Compatible con OpenAI (Ollama, LM Studio, OpenRouter, Gemini…)')
  if (type === 'anthropic-messages') return 'Claude (Anthropic)'
  return type
}

// ---------- Asistente de IA ----------
// One language model (a local one, or a cloud one) that suggests the title of a manual-folder file nothing else could
// identify. Off by default; its suggestions are confirmed by hand, never in bulk.
export function AiCard({ open = true }: { open?: boolean }) {
  const [status, setStatus] = useState<AiStatus | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [apiType, setApiType] = useState(OPENAI)
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)

  // Fields typed and not saved yet: a reload or the switch only refreshes the status, never what is being typed.
  const dirty = useRef(false)
  // Bumped by every load and by the start and end of every change: a load answering after either is stale.
  const loads = useRef(0)
  // Changes still waiting for the server: a load that answers meanwhile may predate them, so it is dropped.
  const pending = useRef(0)
  // A load dropped that way is made again once the changes are over (a test or a failed change answers no status).
  const dropped = useRef(false)

  const adopt = useCallback((s: AiStatus) => {
    setStatus(s)
    dirty.current = false
    setApiType(s.api_type)
    setBaseUrl(s.base_url)
    setModel(s.model)
    setKey('')
  }, [])

  const load = useCallback(async () => {
    const mine = ++loads.current
    setLoadError(false)
    try {
      const s = await getAi()
      if (mine !== loads.current) return  // a later load answers for both
      if (pending.current > 0) { dropped.current = true; return }
      if (dirty.current) setStatus(s)
      else adopt(s)
    } catch {
      if (mine === loads.current) setLoadError(true)
    }
  }, [adopt])

  const edit = (set: (v: string) => void) => (v: string) => { dirty.current = true; set(v) }
  useAlEntrar(() => { void load() })
  useEffect(() => { if (open) void load() }, [open, load])

  async function run(action: () => Promise<void>) {
    setBusy(true)
    setMsg(null)
    loads.current++
    pending.current++
    try {
      await action()
    } catch (e: unknown) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      pending.current--
      loads.current++
      setBusy(false)
      if (pending.current === 0 && dropped.current) {
        dropped.current = false
        void load()
      }
    }
  }

  const changed = status !== null && (apiType !== status.api_type || baseUrl.trim() !== status.base_url
    || model.trim() !== status.model || key.trim() !== '')
  useUnsavedGuard('asistente-ia', changed)

  const save = () => run(async () => {
    adopt(await updateAi({ api_type: apiType, base_url: baseUrl.trim(), model: model.trim(), ...(key.trim() ? { api_key: key.trim() } : {}) }))
    setMsg({ ok: true, text: t('✓ Guardado.') })
  })

  const test = () => run(async () => {
    setTesting(true)
    try {
      const r = await testAi()
      setMsg({ ok: r.ok, text: `${r.ok ? '✓' : '✗'} ${r.message}` })
    } finally {
      setTesting(false)
    }
  })

  const anthropic = apiType === 'anthropic-messages'
  // The saved key only goes to the server it was typed for: the backend forgets it when the URL or type changes.
  const moved = status !== null && (apiType !== status.api_type || baseUrl.trim() !== status.base_url)

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<AiIcon size={18} />}
        titulo={t('Asistente de IA')}
        descripcion={t('Un modelo de lenguaje que propone el título de los ficheros de las carpetas manuales que ni sus ids ni la búsqueda en TMDb han identificado. Solo propone: cada sugerencia la confirmas tú.')}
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
            {t('No se pudo cargar el asistente de IA.')}{' '}
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => { void load() }}>{t('Reintentar')}</button>
          </p>
        ) : (
          <p className="form-hint">{t('Cargando…')}</p>
        )
      ) : (
        <>
          <Interruptor
            etiqueta={t('Activar el asistente de IA')}
            ayuda={t('Guarda antes la conexión y pruébala.')}
            marcado={status.enabled}
            onCambio={v => { if (!busy) void run(async () => setStatus(await updateAi({ enabled: v }))) }}
          />
          <p className="form-hint">
            {t('Solo se envía la ruta del fichero dentro de su carpeta (sin la ruta completa ni nada más). Con un proveedor en la nube esos nombres salen de tu máquina: se recomienda un modelo local (Ollama, LM Studio).')}
          </p>
          <Campo etiqueta={t('Tipo de API')} ayuda={t('Casi todos los servidores hablan la API de OpenAI; Claude usa la suya.')}>
            {c => (
              <select {...c} className="form-input form-select" value={apiType} disabled={busy} onChange={e => edit(setApiType)(e.target.value)}>
                {status.api_types.map(a => <option key={a} value={a}>{apiLabel(a)}</option>)}
              </select>
            )}
          </Campo>
          <Campo
            etiqueta={t('URL')}
            ayuda={anthropic
              ? t('Vacía, la de Anthropic.')
              : t('La que acaba donde va /chat/completions. Ollama: http://<host>:11434/v1; LM Studio: http://<host>:1234/v1.')}
          >
            {c => (
              <input {...c} className="form-input" value={baseUrl} disabled={busy} onChange={e => edit(setBaseUrl)(e.target.value)}
                placeholder={anthropic ? 'https://api.anthropic.com' : 'http://ollama:11434/v1'} autoComplete="off" spellCheck={false} />
            )}
          </Campo>
          <Campo etiqueta={t('Modelo')} ayuda={t('Uno que siga bien instrucciones; basta uno pequeño.')}>
            {c => (
              <input {...c} className="form-input" value={model} disabled={busy} onChange={e => edit(setModel)(e.target.value)}
                placeholder={anthropic ? 'claude-haiku-5-5' : 'qwen3:8b'} autoComplete="off" spellCheck={false} />
            )}
          </Campo>
          <Campo
            etiqueta={status.api_key_configured ? t('Nueva clave') : t('Clave')}
            nota={!status.api_key_configured ? t('opcional en un modelo local')
              : moved ? t('al cambiar de servidor, escríbela de nuevo') : t('dejar vacío para mantener la actual')}
            ayuda={<EstadoSecreto configurado={status.api_key_configured} enmascarado={status.api_key_masked} optional />}
          >
            {c => (
              <input {...c} type="password" className="form-input" value={key} disabled={busy} onChange={e => edit(setKey)(e.target.value)}
                autoComplete="new-password" />
            )}
          </Campo>
          <div className="aj-acciones">
            <button type="button" className="btn btn-primary btn-sm" onClick={() => { void save() }} disabled={busy || !changed}>
              {t('Guardar la conexión')}
            </button>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => { void test() }} disabled={busy || changed}>
              {testing ? t('Probando…') : t('Probar conexión')}
            </button>
            {status.api_key_configured && (
              <button type="button" className="btn btn-secondary btn-sm"
                onClick={() => { void run(async () => setStatus(await updateAi({ clear_key: true }))) }} disabled={busy}>
                {t('Quitar la clave')}
              </button>
            )}
            {msg && <span role="status" className={`aj-resultado aj-resultado--${msg.ok ? 'ok' : 'error'}`}>{msg.text}</span>}
          </div>
        </>
      )}
    </div>
  )
}
