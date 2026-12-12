import { useState, useCallback } from 'react'
import { getSessions, closeOtherSessions, type SesionAbierta } from '../../../api/auth'
import { timeAgo, formatDate } from '../../../utils/format'
import { descripcionDeSesion } from '../../../utils/sesiones'
import { useAlEntrar } from '../../../context/SeccionVisible'
import { IconoUsuario } from '../../../components/Iconos'
import { useSettingsMessageAdapter } from '../mensajes'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { t } from '../../../i18n'

// ---------- Sesiones abiertas ----------
// Caducan a los 30 días sin usarse. «Cerrar las demás» deja solo esta: sirve tras un
// dispositivo perdido o una contraseña que se ha visto de más.
export function SessionsCard() {
  const [datos, setDatos] = useState<{ sessions: SesionAbierta[]; inactive_days: number } | null>(null)
  const [cerrando, setCerrando] = useState(false)
  const setMsg = useSettingsMessageAdapter()

  const [errorCarga, setErrorCarga] = useState(false)
  const cargar = useCallback(async () => {
    setErrorCarga(false)
    try { setDatos(await getSessions()) } catch { setErrorCarga(true) }
  }, [])
  useAlEntrar(() => { void cargar() })

  async function handleCerrarLasDemas() {
    setCerrando(true)
    try {
      const { closed } = await closeOtherSessions()
      setMsg({ ok: true, text: closed === 1 ? t('✓ Se ha cerrado 1 sesión.') : t('✓ Se han cerrado {n} sesiones.', { n: closed }) })
      await cargar()
    } catch (e: unknown) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setCerrando(false)
    }
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoUsuario size={18} />}
        titulo={t('Sesiones abiertas')}
        descripcion={datos ? t('Los navegadores donde has iniciado sesión. Una sesión se cierra sola a los {n} días sin usarse.', { n: datos.inactive_days }) : undefined}
      />
      {datos === null ? (
        errorCarga ? (
          <p className="form-hint">
            {t('No se pudo cargar la lista de sesiones.')}{' '}
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => { void cargar() }}>{t('Reintentar')}</button>
          </p>
        ) : (
          <p className="form-hint">{t('Cargando…')}</p>
        )
      ) : (
        <>
          {/* Con muchas sesiones se desplaza por dentro, y entonces el navegador la hace enfocable: con nombre y el foco de la app. */}
          <div className="sesiones-lista" role="region" aria-label={t('Sesiones abiertas')}>
            {datos.sessions.map(s => (
              <div key={s.id}>
                <div className="sesiones-lista__nombre">
                  <span title={s.user_agent ?? undefined}>{descripcionDeSesion(s.user_agent)}</span>
                  {s.current && <span className="badge status-available">{t('Esta sesión')}</span>}
                </div>
                <div className="form-hint aj-meta">
                  <span>{s.ip_address ?? t('IP desconocida')}</span>
                  <span>{s.current ? t('activa ahora') : t('última actividad {time}', { time: timeAgo(s.last_used_at) })}</span>
                  <span>{t('abierta el {date}', { date: formatDate(s.created_at) })}</span>
                </div>
              </div>
            ))}
          </div>
          {/* It closes them at once, with no question: the search never puts the focus on it. */}
          <button className="btn btn-secondary btn-sm" type="button" onClick={handleCerrarLasDemas} disabled={cerrando || datos.sessions.length < 2}
            data-no-autofocus>
            {cerrando ? t('Cerrando…') : t('Cerrar las demás')}
          </button>
        </>
      )}
    </div>
  )
}
