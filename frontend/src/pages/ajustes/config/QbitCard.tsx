import { useState } from 'react'
import { testQbitConnection } from '../../../api/integrationTests'
import { usePrueba } from '../../../hooks/usePrueba'
import { ServiceIcon } from '../../../components/ServiceIcon'
import { useTooltip } from '../../../components/Tooltip'
import { t, tj } from '../../../i18n'
import { Campo, Pastilla, ResultadoPrueba, type TonoEstado } from '../Campo'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import type { ConfigForm } from './useConfigForm'

/** qBittorrent counts as set up the way the backend counts it (`qbit_configurado`): a WebUI URL or qui's proxy, as the
 *  form would save them. */
export function qbitConfigurado(form: Pick<ConfigForm, 'qbitUrl' | 'qbitQui' | 'quitarQui' | 'settings'>): boolean {
  return !!form.qbitUrl.trim() || !!form.qbitQui.trim() || (!!form.settings?.qbit_qui_configured && !form.quitarQui)
}

/** Its state, the same on the overview, the side list and its own header: amber while it is missing, because nothing
 *  seeds without it, though the upload itself goes ahead (`upload_checks.py` only warns). */
export function estadoQbit(configurado: boolean): { tono: TonoEstado; texto: string } {
  return configurado ? { tono: 'ok', texto: t('Configurado') } : { tono: 'aviso', texto: t('Sin URL') }
}

export function QbitCard({ form }: { form: ConfigForm }) {
  const { settings, qbitUrl, setQbitUrl, qbitPublicUrl, setQbitPublicUrl, qbitTag, setQbitTag, qbitUser, setQbitUser, qbitPass, setQbitPass, quitarQbitPass, setQuitarQbitPass, qbitQui, setQbitQui, quitarQui, setQuitarQui, errores, marcarTocado } = form
  // Lo que se prueba: la URL, el usuario, la contraseña (o «Quitar la contraseña») y qui.
  const prueba = usePrueba(
    JSON.stringify([qbitUrl.trim(), qbitUser.trim(), qbitPass.trim(), quitarQbitPass, quitarQui, qbitQui.trim()]), 'qbittorrent')
  const [showQbitUser, setShowQbitUser] = useState(false)
  const qbitUserEyeTip = useTooltip(showQbitUser ? t('Ocultar usuario') : t('Mostrar usuario'))

  function handleTestQbit() {
    return prueba.probar(() => testQbitConnection({
      url: qbitUrl.trim() || undefined,
      username: qbitUser.trim() || undefined,
      password: qbitPass.trim() || undefined,
      qui_proxy_url: quitarQui ? '' : (qbitQui.trim() || undefined),
    }))
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<ServiceIcon type="qbittorrent" size={18} />}
        titulo="qBittorrent"
        lateral={<Pastilla {...estadoQbit(qbitConfigurado(form))} />}
        descripcion={t('El cliente que siembra lo que subes. Sin él la subida sigue, pero nada de lo que subes se siembra.')}
      />
      <Campo etiqueta={t('URL del WebUI')} ayuda={t('Donde la app llega al WebUI de qBittorrent.')} error={errores.qbitUrl}>
        {c => <input {...c} className="form-input" value={qbitUrl} onChange={e => setQbitUrl(e.target.value)} onBlur={() => marcarTocado('qbitUrl')} placeholder="http://127.0.0.1" inputMode="url" autoComplete="off" spellCheck={false} />}
      </Campo>
      <Campo
        etiqueta={t('URL pública del WebUI')}
        nota={t('opcional')}
        ayuda={t('Cómo abres qBittorrent en tu navegador, si no es la URL de arriba (puede ser el nombre de un contenedor). Activa «Abrir en qBittorrent» en las subidas completadas.')}
        error={errores.qbitPublicUrl}
      >
        {c => <input {...c} className="form-input" value={qbitPublicUrl} onChange={e => setQbitPublicUrl(e.target.value)} onBlur={() => marcarTocado('qbitPublicUrl')} placeholder={t('https://qbittorrent.midominio.es')} inputMode="url" autoComplete="off" spellCheck={false} />}
      </Campo>
      <Campo etiqueta={t('Tag')} ayuda={t('La etiqueta que lleva en qBittorrent lo que subes.')}>
        {c => <input {...c} className="form-input" value={qbitTag} onChange={e => setQbitTag(e.target.value)} placeholder={t('Subidas')} autoComplete="off" />}
      </Campo>
      <Campo etiqueta={t('Usuario')} ayuda={t('El del WebUI; vacío si no pide iniciar sesión.')}>
        {c => (
          <div className="aj-con-ojo">
            <input
              {...c}
              className="form-input aj-pr-38"
              type={showQbitUser ? 'text' : 'password'}
              value={qbitUser}
              onChange={e => setQbitUser(e.target.value)}
              placeholder="admin"
              autoComplete="off"
            />
            <button
              type="button"
              onClick={() => setShowQbitUser(s => !s)}
              aria-label={showQbitUser ? t('Ocultar usuario') : t('Mostrar usuario')}
              aria-pressed={showQbitUser}
              className="aj-ojo"
              {...qbitUserEyeTip.triggerProps}
            >
              {qbitUserEyeTip.tooltipNode}
              {showQbitUser ? (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
                  <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                  <line x1="1" y1="1" x2="23" y2="23" />
                </svg>
              ) : (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              )}
            </button>
          </div>
        )}
      </Campo>
      <Campo etiqueta={t('Contraseña')} nota={t('dejar vacío para mantener la actual')}>
        {c => (
          <>
            <input {...c} type="password" className="form-input" value={qbitPass} onChange={e => { setQbitPass(e.target.value); setQuitarQbitPass(false) }} placeholder={quitarQbitPass ? t('Se quitará al guardar') : settings?.qbit_password_configured ? '••••••••' : t('Contraseña del WebUI')} autoComplete="new-password" />
            {settings?.qbit_password_configured && !qbitPass && (
              <button type="button" className="btn btn-secondary btn-sm aj-self-start" onClick={() => setQuitarQbitPass(q => !q)}>
                {quitarQbitPass ? t('No quitarla') : t('Quitar la contraseña')}
              </button>
            )}
          </>
        )}
      </Campo>
      <Campo
        etiqueta={tj('Proxy de {qui}', { qui: <a href="https://getqui.com/docs/features/reverse-proxy" target="_blank" rel="noreferrer">qui</a> })}
        nota={t('opcional; con él no hacen falta usuario ni contraseña')}
        error={errores.qbitQui}
      >
        {c => (
          <>
            <input
              {...c}
              type="password"
              className="form-input"
              value={qbitQui}
              onChange={e => { setQbitQui(e.target.value); setQuitarQui(false) }}
              onBlur={() => marcarTocado('qbitQui')}
              placeholder={quitarQui ? t('Se quitará al guardar') : settings?.qbit_qui_configured ? '••••••••' : t('http://qui:7476/proxy/<clave>')}
              autoComplete="off"
            />
            {settings?.qbit_qui_configured && !qbitQui && (
              <button type="button" className="btn btn-secondary btn-sm aj-self-start" onClick={() => setQuitarQui(q => !q)}>
                {quitarQui ? t('No quitarlo') : t('Quitar el proxy de qui')}
              </button>
            )}
          </>
        )}
      </Campo>
      <div className="aj-acciones">
        <button className="btn btn-secondary btn-sm" onClick={handleTestQbit} disabled={prueba.probando} type="button">
          {prueba.probando ? t('Probando…') : t('Probar conexión')}
        </button>
        <ResultadoPrueba resultado={prueba.resultado} />
      </div>
    </div>
  )
}
