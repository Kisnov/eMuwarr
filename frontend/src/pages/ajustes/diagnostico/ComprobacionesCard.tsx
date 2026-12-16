import { useState, useEffect, useCallback } from 'react'
import { getDiagnosticoRuntime, type DiagnosticoRuntime } from '../../../api/maintenance'
import { IconoComprobar } from '../../../components/Iconos'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { ErrorDeCarga } from '../ErrorDeCarga'
import { t } from '../../../i18n'

// Nombre de cada comprobación de runtime_diagnostics.py; una nueva sin entrada sale con su nombre interno.
const ETIQUETAS: Record<string, string> = {
  environment: t('Entorno'),
  config_dir: t('Carpeta /config'),
  database: t('Base de datos'),
  frontend_dist: t('Interfaz web'),
  uploadrr_mount: 'Uploadrr',
  allowed_roots: t('Rutas permitidas'),
  uploads_dirs: t('Carpetas de subidas'),
  required_secrets: t('Claves'),
  arr_health_config: t('Radarr y Sonarr'),
  herramienta_ffmpeg: 'ffmpeg',
  herramienta_mediainfo: 'mediainfo',
  herramienta_mkvmerge: 'mkvmerge',
  herramienta_mkbrr: 'mkbrr',
  dolby_vision: 'Dolby Vision',
}

const TONO = { ok: 'ok', warning: 'aviso', error: 'error', unknown: 'aviso' } as const
const SIMBOLO = { ok: '✓', warning: '⚠', error: '✗', unknown: '?' } as const

export function ComprobacionesCard() {
  const [datos, setDatos] = useState<DiagnosticoRuntime | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [comprobando, setComprobando] = useState(false)

  const cargar = useCallback(async () => {
    setComprobando(true)
    setError(null)
    try {
      setDatos(await getDiagnosticoRuntime())
    } catch (e: unknown) {
      setError((e instanceof Error ? e.message : String(e)) || t('error desconocido'))
    } finally {
      setComprobando(false)
    }
  }, [])

  useEffect(() => { cargar() }, [cargar])

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoComprobar size={18} />}
        titulo={t('Comprobaciones')}
        descripcion={t('Lo mismo que «web doctor»: carpetas, base de datos, claves, instancias y las herramientas de la imagen.')}
        lateral={(
          <button className="btn btn-secondary btn-sm" type="button" onClick={cargar} disabled={comprobando}>
            {comprobando ? t('Comprobando…') : t('Volver a comprobar')}
          </button>
        )}
      />
      {error ? (
        <ErrorDeCarga mensaje={t('No se pudieron hacer las comprobaciones: {error}', { error })} onReintentar={cargar} />
      ) : !datos ? (
        <p className="aj-sec-13">{t('Comprobando…')}</p>
      ) : (
        <table className="aj-tabla aj-fs-13">
          <tbody>
            {datos.checks.map(c => (
              <tr key={c.name} className="aj-fila-borde">
                <td className="aj-td-etq-150">{ETIQUETAS[c.name] ?? c.name}</td>
                <td className="aj-td-6 aj-corta">
                  <span className={`aj-resultado--${TONO[c.status] ?? 'aviso'}`}>{SIMBOLO[c.status] ?? '?'} {c.message}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
