import { useState, useEffect, useCallback, useRef } from 'react'
import { useUnsavedGuard } from '../../utils/unsavedGuard'
import { fetchSettings, updateSettings, type SettingsData } from '../../api/settings'
import { type IntegrationTestResult } from '../../api/integrationTests'
import { testDiscordNotification, testTelegramNotification } from '../../api/notifications'
import { ServiceIcon } from '../../components/ServiceIcon'
import { IconoCampana } from '../../components/Iconos'
import { InfoIcon } from '../../components/InfoIcon'
import { MODOS_AVISO_LOTE, MODO_AVISO_LOTE_POR_DEFECTO, conAvisoDeLote, type ModoAvisoLote } from '../../utils/lote'
import { MODOS_AVISO_PETICIONES, MODO_AVISO_PETICIONES_POR_DEFECTO, type ModoAvisoPeticiones } from '../../utils/avisoPeticiones'
import { useSettingsMessageAdapter } from './mensajes'
import { Campo, EstadoSecreto, Interruptor } from './Campo'
import { CabeceraTarjeta } from './CabeceraTarjeta'
import type { SaveExpose } from './tipos'
import { t, tj } from '../../i18n'

// One table instead of a checkbox list per channel: a row per event and a column per channel (the bell, Discord,
// Telegram). Each column still writes that channel's own list, exactly as the three lists did, and a channel that is
// off greys out its column. Each box sits in a label that fills its cell, so the whole cell takes the click.
interface MatrixChannel {
  id: string
  name: string
  icon: React.ReactNode
  active: boolean
  selected: string[]
  onToggle: (code: string, checked: boolean) => void
}

export function EventMatrix({ eventTypes, channels, labelledBy }: {
  eventTypes: { code: string; label: string }[]
  channels: MatrixChannel[]
  labelledBy: string
}) {
  if (eventTypes.length === 0) return null
  const off = channels.filter(c => !c.active).map(c => c.name)
  return (
    <div className="aj-matriz-marco">
      {/* On the narrowest phones the channel columns have no room for their «desactivado» note: one line here says it. */}
      {off.length > 0 && (
        <p className="aj-matriz__apagados">
          {off.length === 1
            ? t('{canales}: desactivado', { canales: off[0] })
            : t('{canales}: desactivados', { canales: t('{lista} y {ultimo}', { lista: off.slice(0, -1).join(', '), ultimo: off[off.length - 1] }) })}
        </p>
      )}
      <table className="aj-matriz" aria-labelledby={labelledBy}>
        <thead>
          <tr>
            <th scope="col">{t('Evento')}</th>
            {channels.map(c => (
              <th key={c.id} scope="col" className={c.active ? undefined : 'aj-matriz__apagado'}>
                <span className="aj-matriz__canal"><span className="aj-matriz__icono" aria-hidden>{c.icon}</span>{c.name}</span>
                {!c.active && <span className="aj-matriz__nota">{t('desactivado')}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {eventTypes.map(ev => (
            <tr key={ev.code}>
              <th scope="row">{ev.label}</th>
              {channels.map(c => (
                <td key={c.id} className={c.active ? undefined : 'aj-matriz__apagado'}>
                  <label className="aj-matriz__celda">
                    <input
                      type="checkbox"
                      checked={c.selected.includes(ev.code)}
                      disabled={!c.active}
                      aria-label={t('{event} en {channel}', { event: ev.label, channel: c.name })}
                      onChange={e => c.onToggle(ev.code, e.target.checked)}
                    />
                  </label>
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function notifSignature(v: {
  uiEnabled: boolean; uiEvents: string[]
  discordEnabled: boolean; discordWebhook?: string; telegramEnabled: boolean
  telegramToken?: string; telegramChatId: string; discordEvents: string[]; telegramEvents: string[]
  quitarDiscord?: boolean; quitarTelegram?: boolean; loteModo: ModoAvisoLote
  peticionesModo: ModoAvisoPeticiones; appUrl: string
}): string {
  return JSON.stringify([
    v.uiEnabled, v.uiEvents,
    v.discordEnabled, v.discordWebhook ?? '', v.telegramEnabled, v.telegramToken ?? '',
    v.telegramChatId, v.discordEvents, v.telegramEvents,
    v.quitarDiscord ?? false, v.quitarTelegram ?? false, v.loteModo, v.peticionesModo, v.appUrl.trim(),
  ])
}

// ---------- Notifications tab ----------
export function NotificationsTab({ onExposeSave, onSaved, initialSettings }: {
  onExposeSave: (a: SaveExpose | null) => void
  // Lets the overview show what was just saved.
  onSaved?: (s: SettingsData) => void
  // The settings the page already read: with them it doesn't ask the server again.
  initialSettings?: SettingsData | null
}) {
  const [settings, setSettings] = useState<SettingsData | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const setMsg = useSettingsMessageAdapter()

  const [discordEnabled, setDiscordEnabled] = useState(false)
  const [discordWebhook, setDiscordWebhook] = useState('')
  const [quitarDiscord, setQuitarDiscord] = useState(false)
  const [testingDiscord, setTestingDiscord] = useState(false)

  const [telegramEnabled, setTelegramEnabled] = useState(false)
  const [telegramToken, setTelegramToken] = useState('')
  const [quitarTelegram, setQuitarTelegram] = useState(false)
  const [telegramChatId, setTelegramChatId] = useState('')
  const [testingTelegram, setTestingTelegram] = useState(false)

  // In-app bell ("UI" card): a configurable channel like Discord/Telegram, but
  // on by default and without credentials.
  const [uiEnabled, setUiEnabled] = useState(true)
  const [uiEvents, setUiEvents] = useState<string[]>([])

  const [eventTypes, setEventTypes] = useState<{ code: string; label: string }[]>([])
  const [discordEvents, setDiscordEvents] = useState<string[]>([])
  const [telegramEvents, setTelegramEvents] = useState<string[]>([])
  // Las subidas de un lote: una notificación por subida o una sola cuando termina el lote.
  const [loteModo, setLoteModo] = useState<ModoAvisoLote>(MODO_AVISO_LOTE_POR_DEFECTO)
  // Request notices outside the app: one each as it happens or a daily digest; and the app's own address, for their
  // «Subir» link.
  const [peticionesModo, setPeticionesModo] = useState<ModoAvisoPeticiones>(MODO_AVISO_PETICIONES_POR_DEFECTO)
  const [appUrl, setAppUrl] = useState('')

  const [baseline, setBaseline] = useState('')
  const currentSig = notifSignature({
    uiEnabled, uiEvents,
    discordEnabled, discordWebhook, telegramEnabled, telegramToken, telegramChatId, discordEvents, telegramEvents,
    quitarDiscord, quitarTelegram, loteModo, peticionesModo, appUrl,
  })
  const dirty = baseline !== '' && currentSig !== baseline
  // The form as it is now, read after a save's answer: what was edited while it was on its way stays.
  const values = { uiEnabled, uiEvents, discordEnabled, discordWebhook, quitarDiscord, telegramEnabled, telegramToken, quitarTelegram, telegramChatId, discordEvents, telegramEvents, loteModo, peticionesModo, appUrl }
  const latest = useRef(values)
  useEffect(() => { latest.current = values })
  useUnsavedGuard('notificaciones', dirty)

  const saveRef = useRef<() => Promise<boolean>>(async () => false)
  saveRef.current = handleSave
  const stableSave = useRef(() => saveRef.current()).current
  const discardRef = useRef<() => void>(() => {})
  const stableDiscard = useRef(() => discardRef.current()).current
  useEffect(() => {
    onExposeSave({ dirty, saving, onSave: stableSave, onDiscard: stableDiscard, label: t('Guardar notificaciones') })
  }, [dirty, saving, onExposeSave, stableSave, stableDiscard])
  useEffect(() => () => onExposeSave(null), [onExposeSave])

  // Puts the form back to what `s` says is saved: on loading, and on «Descartar».
  const apply = useCallback((s: SettingsData) => {
    setSettings(s)
    setUiEnabled(s.notify_ui_enabled)
    setUiEvents(s.notify_ui_events ?? [])
    setDiscordEnabled(s.notify_discord_enabled)
    setTelegramEnabled(s.notify_telegram_enabled)
    setTelegramChatId(s.notify_telegram_chat_id ?? '')
    setEventTypes(s.notify_event_types ?? [])
    setDiscordEvents(s.notify_discord_events ?? [])
    setTelegramEvents(s.notify_telegram_events ?? [])
    setLoteModo(s.notify_lote_modo ?? MODO_AVISO_LOTE_POR_DEFECTO)
    setPeticionesModo(s.notify_peticiones_modo ?? MODO_AVISO_PETICIONES_POR_DEFECTO)
    setAppUrl(s.notify_app_url ?? '')
    setDiscordWebhook('')
    setTelegramToken('')
    setQuitarDiscord(false)
    setQuitarTelegram(false)
    setBaseline(notifSignature({
      uiEnabled: s.notify_ui_enabled, uiEvents: s.notify_ui_events ?? [],
      discordEnabled: s.notify_discord_enabled, telegramEnabled: s.notify_telegram_enabled,
      telegramChatId: s.notify_telegram_chat_id ?? '', discordEvents: s.notify_discord_events ?? [],
      telegramEvents: s.notify_telegram_events ?? [],
      loteModo: s.notify_lote_modo ?? MODO_AVISO_LOTE_POR_DEFECTO,
      peticionesModo: s.notify_peticiones_modo ?? MODO_AVISO_PETICIONES_POR_DEFECTO,
      appUrl: s.notify_app_url ?? '',
    }))
  }, [])

  discardRef.current = () => { if (settings) apply(settings) }

  const initial = useRef(initialSettings).current
  useEffect(() => {
    if (initial) { apply(initial); setLoading(false); return }
    fetchSettings()
      .then(apply)
      .catch(() => setMsg({ ok: false, text: t('Error cargando configuración') }))
      .finally(() => setLoading(false))
  }, [setMsg, apply, initial])

  function toggleEvent(setter: React.Dispatch<React.SetStateAction<string[]>>, code: string, checked: boolean) {
    setter(prev => (checked ? [...new Set([...prev, code])] : prev.filter(c => c !== code)))
  }

  // Al pasar a «Una por lote», cada canal que avisaba de las subidas avisa también del lote: si no, uno que guardó su
  // selección antes de existir ese aviso se quedaría sin ninguno de las subidas de un lote.
  function cambiarModoLote(modo: ModoAvisoLote) {
    setLoteModo(modo)
    if (modo !== 'por_lote') return
    setUiEvents(conAvisoDeLote)
    setDiscordEvents(conAvisoDeLote)
    setTelegramEvents(conAvisoDeLote)
  }

  async function handleSave(): Promise<boolean> {
    setSaving(true)
    setMsg(null)
    const sent = values
    try {
      const payload: Parameters<typeof updateSettings>[0] = {
        notify_ui_enabled: uiEnabled,
        notify_ui_events: uiEvents,
        notify_discord_enabled: discordEnabled,
        notify_telegram_enabled: telegramEnabled,
        notify_telegram_chat_id: telegramChatId.trim(),
        notify_discord_events: discordEvents,
        notify_telegram_events: telegramEvents,
        notify_lote_modo: loteModo,
        notify_peticiones_modo: peticionesModo,
        notify_app_url: appUrl.trim(),
      }
      if (discordWebhook.trim()) payload.notify_discord_webhook_url = discordWebhook.trim()
      else if (quitarDiscord) payload.clear = ['notify_discord_webhook_url']
      if (telegramToken.trim()) payload.notify_telegram_bot_token = telegramToken.trim()
      else if (quitarTelegram) payload.clear = [...(payload.clear ?? []), 'notify_telegram_bot_token']
      const updated = await updateSettings(payload)
      apply(updated)
      keepEditsMadeWhileSaving(sent, latest.current)
      onSaved?.(updated)
      setMsg({ ok: true, text: t('✓ Notificaciones guardadas') })
      return true
    } catch (e: unknown) {
      setMsg({ ok: false, text: `✗ ${e instanceof Error ? e.message : String(e)}` })
      return false
    } finally {
      setSaving(false)
    }
  }

  // After `apply` took the answer as the saved state: a field changed since it was sent keeps its new value, and so
  // stays a pending change.
  function keepEditsMadeWhileSaving(sent: typeof values, now: typeof values) {
    const changed = (k: keyof typeof values) => JSON.stringify(sent[k]) !== JSON.stringify(now[k])
    if (changed('uiEnabled')) setUiEnabled(now.uiEnabled)
    if (changed('uiEvents')) setUiEvents(now.uiEvents)
    if (changed('discordEnabled')) setDiscordEnabled(now.discordEnabled)
    if (changed('discordWebhook')) setDiscordWebhook(now.discordWebhook)
    if (changed('quitarDiscord')) setQuitarDiscord(now.quitarDiscord)
    if (changed('telegramEnabled')) setTelegramEnabled(now.telegramEnabled)
    if (changed('telegramToken')) setTelegramToken(now.telegramToken)
    if (changed('quitarTelegram')) setQuitarTelegram(now.quitarTelegram)
    if (changed('telegramChatId')) setTelegramChatId(now.telegramChatId)
    if (changed('discordEvents')) setDiscordEvents(now.discordEvents)
    if (changed('telegramEvents')) setTelegramEvents(now.telegramEvents)
    if (changed('loteModo')) setLoteModo(now.loteModo)
    if (changed('peticionesModo')) setPeticionesModo(now.peticionesModo)
    if (changed('appUrl')) setAppUrl(now.appUrl)
  }

  async function handleTestDiscord() {
    setTestingDiscord(true)
    try {
      const params: { webhook_url?: string } = {}
      if (discordWebhook.trim()) params.webhook_url = discordWebhook.trim()
      anunciarResultado(await testDiscordNotification(params))
    } catch {
      anunciarResultado({ ok: false, service: 'discord', status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setTestingDiscord(false)
    }
  }

  async function handleTestTelegram() {
    setTestingTelegram(true)
    try {
      const params: { bot_token?: string; chat_id?: string } = {}
      if (telegramToken.trim()) params.bot_token = telegramToken.trim()
      if (telegramChatId.trim()) params.chat_id = telegramChatId.trim()
      anunciarResultado(await testTelegramNotification(params))
    } catch {
      anunciarResultado({ ok: false, service: 'telegram', status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setTestingTelegram(false)
    }
  }

  // El resultado de la prueba va al hueco de la fila de pestañas, como el
  // resto de mensajes de esta pantalla, en vez de aparecer junto al botón.
  const textoResultado = (result: IntegrationTestResult): string =>
    result.ok ? t('Notificación de prueba enviada')
      : result.status === 'not_configured' ? t('Sin configurar')
      : result.status === 'invalid_key' ? t('Credenciales inválidas')
      : result.status === 'invalid_chat_id' ? t('Chat ID inválido')
      : result.status === 'timeout' ? t('Se agotó el tiempo de espera')
      : result.message

  const anunciarResultado = useCallback((result: IntegrationTestResult | null) => {
    if (!result) return
    setMsg({
      ok: result.ok,
      text: `${result.service === 'telegram' ? 'Telegram' : 'Discord'}: ${textoResultado(result)}`,
    })
  }, [setMsg])

  if (loading) return <p className="aj-cargando">{t('Cargando…')}</p>

  const estadoWebhook = settings?.notify_discord_webhook_configured
  const estadoToken = settings?.notify_telegram_bot_token_configured

  const channels: MatrixChannel[] = [
    { id: 'ui', name: t('Campana'), icon: <IconoCampana size={14} />, active: uiEnabled, selected: uiEvents, onToggle: (code, checked) => toggleEvent(setUiEvents, code, checked) },
    { id: 'discord', name: 'Discord', icon: <ServiceIcon type="discord" size={14} />, active: discordEnabled, selected: discordEvents, onToggle: (code, checked) => toggleEvent(setDiscordEvents, code, checked) },
    { id: 'telegram', name: 'Telegram', icon: <ServiceIcon type="telegram" size={14} />, active: telegramEnabled, selected: telegramEvents, onToggle: (code, checked) => toggleEvent(setTelegramEvents, code, checked) },
  ]

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoCampana size={18} />}
        titulo={t('Notificaciones')}
        descripcion={t('Por dónde avisa la app y de qué avisa cada canal.')}
      />

      <section className="aj-grupo" aria-labelledby="aj-notif-campana">
        <h3 className="aj-grupo__titulo" id="aj-notif-campana">{t('Campana')}</h3>
        <Interruptor etiqueta={t('Mostrar avisos en la campana')} ayuda={t('Avisos dentro de la propia app (icono de la campana en la barra superior).')} marcado={uiEnabled} onCambio={setUiEnabled} />
      </section>

      <section className="aj-grupo" aria-labelledby="aj-notif-eventos">
        <h3 className="aj-grupo__titulo" id="aj-notif-eventos">{t('Qué avisa cada canal')}</h3>
        <EventMatrix labelledBy="aj-notif-eventos" eventTypes={eventTypes} channels={channels} />
      </section>

      <section className="aj-grupo" aria-labelledby="aj-notif-discord">
        <h3 className="aj-grupo__titulo aj-grupo__titulo--con-estado" id="aj-notif-discord">
          <span className="aj-grupo__icono" aria-hidden><ServiceIcon type="discord" size={16} /></span>
          Discord
          <EstadoSecreto configurado={estadoWebhook} genero="m" optional />
        </h3>
        <Interruptor etiqueta={t('Activar notificaciones por Discord')} ayuda={t('Manda los avisos marcados a un canal de Discord.')} marcado={discordEnabled} onCambio={setDiscordEnabled} />
        <Campo
          etiqueta="Webhook URL"
          nota={estadoWebhook ? t('dejar vacío para mantener el actual') : undefined}
          ayuda={estadoWebhook && settings?.notify_discord_webhook_masked
            ? tj('Guardado: {value}', { value: <code>{settings.notify_discord_webhook_masked}</code> })
            : t('En Discord: Ajustes del canal › Integraciones › Webhooks.')}
        >
          {c => (
            <>
              <input
                {...c}
                type="password"
                className="form-input"
                value={discordWebhook}
                onChange={e => { setDiscordWebhook(e.target.value); setQuitarDiscord(false) }}
                placeholder={quitarDiscord ? t('Se quitará al guardar') : 'https://discord.com/api/webhooks/…'}
                autoComplete="new-password"
              />
              <div className="aj-acciones aj-acciones--en-control">
                <button className="btn btn-secondary btn-sm" onClick={handleTestDiscord} disabled={testingDiscord} type="button">
                  {testingDiscord ? t('Enviando…') : t('Probar notificación')}
                </button>
                {estadoWebhook && !discordWebhook && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setQuitarDiscord(q => !q)}>
                    {quitarDiscord ? t('No quitarlo') : t('Quitar el webhook')}
                  </button>
                )}
              </div>
            </>
          )}
        </Campo>
      </section>

      <section className="aj-grupo" aria-labelledby="aj-notif-telegram">
        <h3 className="aj-grupo__titulo aj-grupo__titulo--con-estado" id="aj-notif-telegram">
          <span className="aj-grupo__icono" aria-hidden><ServiceIcon type="telegram" size={16} /></span>
          Telegram
          <EstadoSecreto configurado={estadoToken} genero="m" optional />
        </h3>
        <Interruptor etiqueta={t('Activar notificaciones por Telegram')} ayuda={t('Manda los avisos marcados a un chat de Telegram, con tu bot.')} marcado={telegramEnabled} onCambio={setTelegramEnabled} />
        <Campo
          etiqueta="Bot token"
          nota={estadoToken ? t('dejar vacío para mantener el actual') : undefined}
          ayuda={estadoToken && settings?.notify_telegram_bot_token_masked
            ? tj('Guardado: {value}', { value: <code>{settings.notify_telegram_bot_token_masked}</code> })
            : t('El que te da @BotFather al crear el bot.')}
        >
          {c => (
            <>
              <input
                {...c}
                type="password"
                className="form-input"
                value={telegramToken}
                onChange={e => { setTelegramToken(e.target.value); setQuitarTelegram(false) }}
                placeholder={quitarTelegram ? t('Se quitará al guardar') : '123456:ABC-DEF…'}
                autoComplete="new-password"
              />
              {estadoToken && !telegramToken && (
                <button type="button" className="btn btn-secondary btn-sm aj-self-start" onClick={() => setQuitarTelegram(q => !q)}>
                  {quitarTelegram ? t('No quitarlo') : t('Quitar el token')}
                </button>
              )}
            </>
          )}
        </Campo>
        <Campo etiqueta="Chat ID" ayuda={t('El chat, grupo o canal al que escribe el bot.')}>
          {c => (
            <>
              <input {...c} className="form-input" value={telegramChatId} onChange={e => setTelegramChatId(e.target.value)} placeholder="-100123456789" autoComplete="off" />
              <div className="aj-acciones aj-acciones--en-control">
                <button className="btn btn-secondary btn-sm" onClick={handleTestTelegram} disabled={testingTelegram} type="button">
                  {testingTelegram ? t('Enviando…') : t('Probar notificación')}
                </button>
              </div>
            </>
          )}
        </Campo>
      </section>

      <section className="aj-grupo" aria-labelledby="aj-notif-peticiones">
        <h3 className="aj-grupo__titulo" id="aj-notif-peticiones">{t('Peticiones')}</h3>
        <Campo
          id="aviso-peticiones"
          etiqueta={t('Avisos de peticiones en Discord y Telegram')}
          info={<InfoIcon text={t('Las peticiones de eMuwarez y de cada otro tracker con clave que ya puedes rellenar («Contenido compatible» y «Petición nueva lista para subir»). Al momento: un aviso por cada una en cuanto la sincronización la encuentra. Un resumen al día: un solo mensaje con todas las que siguen abiertas, a la hora de la tarea «Resumen de peticiones» (en Tareas). La campana las enseña siempre al momento.')} />}
          ayuda={peticionesModo === 'resumen'
            ? t('El resumen sale por los canales que tengan marcado «Contenido compatible» o «Petición nueva lista para subir».')
            : t('Cada petición avisa por su cuenta en cuanto se puede rellenar.')}
        >
          {c => (
            <select {...c} className="form-input form-select" value={peticionesModo}
                    onChange={e => setPeticionesModo(e.target.value as ModoAvisoPeticiones)}>
              {MODOS_AVISO_PETICIONES.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          )}
        </Campo>
        <Campo
          id="aviso-direccion-app"
          etiqueta={t('Dirección de eMuwarr')}
          ayuda={t('La que abres en el navegador, también desde el móvil. Con ella, cada aviso de una petición en Discord o Telegram lleva un enlace «Subir» que abre el asistente con esa petición. Vacía: sin enlace.')}
        >
          {c => (
            <>
              <input {...c} className="form-input" type="url" value={appUrl} onChange={e => setAppUrl(e.target.value)}
                     placeholder={window.location.origin} autoComplete="off" spellCheck={false} />
              {appUrl.trim() !== window.location.origin && (
                <div className="aj-acciones aj-acciones--en-control">
                  <button className="btn btn-secondary btn-sm" type="button" onClick={() => setAppUrl(window.location.origin)}>
                    {t('Usar la de esta pestaña')}
                  </button>
                </div>
              )}
            </>
          )}
        </Campo>
      </section>

      <section className="aj-grupo" aria-labelledby="aj-notif-lotes">
        <h3 className="aj-grupo__titulo" id="aj-notif-lotes">{t('Subidas por lotes')}</h3>
        <Campo
          id="aviso-lote"
          etiqueta={t('Notificaciones de un lote')}
          info={<InfoIcon text={t('Cómo avisan las subidas lanzadas juntas (un lote o una tanda del asistente). Una por subida: cada una avisa al completarse o fallar, como una suelta. Una por lote: no avisa ninguna por separado y, cuando termina la última, llega un solo aviso con el resumen (cuántas se completaron, fallaron o se cancelaron). Si luego reintentas las fallidas, al terminar los reintentos llega otro resumen. Las subidas sueltas avisan siempre una a una.')} />}
          ayuda={loteModo === 'por_lote'
            ? t('El aviso del lote sale por los canales que tengan marcado «Lote de subidas terminado».')
            : t('Cada subida de un lote avisa por su cuenta, con «Subida completada» o «Subida fallida».')}
        >
          {c => (
            <select {...c} className="form-input form-select" value={loteModo}
                    onChange={e => cambiarModoLote(e.target.value as ModoAvisoLote)}>
              {MODOS_AVISO_LOTE.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          )}
        </Campo>
      </section>
    </div>
  )
}
