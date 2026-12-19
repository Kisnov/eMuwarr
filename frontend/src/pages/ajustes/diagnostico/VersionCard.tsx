import { useState, useEffect, useCallback, useRef } from 'react'
import { getNovedades, getVersionInfo, type NovedadesVersion, type VersionInfo } from '../../../api/maintenance'
import { NovedadesModal } from '../../../components/NovedadesModal'
import { HoverTitle } from '../../../components/Tooltip'
import { IconoVersion } from '../../../components/Iconos'
import { useSettingsMessage } from '../mensajes'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { t } from '../../../i18n'

/** `active`: Diagnóstico is the open area. It stays mounted once opened, so an answer can arrive after leaving it:
 *  then the passing «al día» message is not shown on whatever area is open now. */
export function VersionCard({ active = true }: { active?: boolean }) {
  const [info, setInfo] = useState<VersionInfo | null>(null)
  const [comprobando, setComprobando] = useState(false)
  // El historial de novedades, abierto con «Ver novedades» (se pide al pulsar: no hace falta hasta entonces).
  const [historial, setHistorial] = useState<NovedadesVersion[] | null>(null)
  const [errorHistorial, setErrorHistorial] = useState(false)
  // Mientras se pide, el botón no admite otro clic: una respuesta tardía no puede reabrir lo que ya se cerró.
  const [pidiendoHistorial, setPidiendoHistorial] = useState(false)
  const verNovedades = async () => {
    setErrorHistorial(false)
    setPidiendoHistorial(true)
    try { setHistorial((await getNovedades(true)).versiones) } catch { setErrorHistorial(true) } finally { setPidiendoHistorial(false) }
  }
  const mensaje = useSettingsMessage()
  const activeRef = useRef(active)
  activeRef.current = active

  const cargar = useCallback(async (refrescar = false) => {
    setComprobando(refrescar)
    try {
      const datos = await getVersionInfo(refrescar)
      setInfo(datos)
      // Al hueco de la fila de pestañas, como el resto de mensajes.
      //
      // Permanente solo cuando queda algo por hacer: hay versión nueva, o no
      // se ha podido comprobar. "Estás al día" es una confirmación de que la
      // comprobación se hizo, así que se comporta como los demás y desaparece
      // a los cinco segundos; dejarlo fijo era ruido en todas las pestañas.
      if (datos.estado === 'hay_novedad') {
        mensaje(false, datos.ultima.version ? t('Hay una versión más nueva: v{version}', { version: datos.ultima.version }) : t('Hay una versión más nueva'),
                { tono: 'aviso', permanente: true })
      } else if (datos.estado === 'al_dia') {
        // The older «new version» notice goes either way; the passing confirmation only on Diagnóstico.
        mensaje(true, activeRef.current ? t('Estás en la última versión publicada') : '', { borrarPermanente: true })
      } else {
        mensaje(false, datos.motivo || t('No se ha podido comprobar si hay una versión más nueva'),
                { tono: 'aviso', permanente: true })
      }
    } catch (e: unknown) {
      mensaje(false, e instanceof Error ? e.message : String(e), { permanente: true })
    } finally {
      setComprobando(false)
    }
  }, [mensaje])

  useEffect(() => { cargar() }, [cargar])

  const fila = (etiqueta: string, valor: React.ReactNode) => (
    <tr className="aj-fila-borde">
      <td className="aj-td-etq-150">{etiqueta}</td>
      <td className="aj-td-6 aj-corta">{valor}</td>
    </tr>
  )

  // El digest es largo y no aporta leído entero: se enseña recortado y entero
  // al pasar el ratón, como el resto de identificadores de la aplicación.
  const digest = (valor?: string | null) => {
    if (!valor) return <span className="aj-muted">—</span>
    const corto = valor.startsWith('sha256:') ? valor.slice(0, 19) + '…' : valor.slice(0, 12) + '…'
    return <HoverTitle tip={valor}><code className="aj-fs-12">{corto}</code></HoverTitle>
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoVersion size={18} />}
        titulo={t('Versión')}
        lateral={(
          <span className="aj-acciones">
            <button className="btn btn-secondary btn-sm" type="button" onClick={verNovedades} disabled={pidiendoHistorial}>{t('Ver novedades')}</button>
            <button className="btn btn-secondary btn-sm" type="button"
                    onClick={() => cargar(true)} disabled={comprobando}>
              {comprobando ? t('Comprobando…') : t('Comprobar ahora')}
            </button>
          </span>
        )}
      />
      {!info && <p className="aj-sec-13">{t('Cargando…')}</p>}
      {info && (
        <>
          <table className="aj-tabla aj-fs-13">
            <tbody>
              {fila(t('Versión'), info.version)}
              {fila('Commit', info.commit_corto
                ? <HoverTitle tip={info.commit!}><code className="aj-fs-12">{info.commit_corto}</code></HoverTitle>
                : <span className="aj-muted">{t('sin sellar')}</span>)}
              {fila(t('Construida'), info.construida || <span className="aj-muted">—</span>)}
              {fila('Digest', digest(info.digest))}
              {info.estado === 'hay_novedad' && fila(t('Última publicada'),
                <>
                  {info.ultima.commit_corto
                    ? <HoverTitle tip={info.ultima.commit!}><code className="aj-fs-12">{info.ultima.commit_corto}</code></HoverTitle>
                    : '—'}
                  {info.ultima.publicada ? <span className="aj-muted"> · {info.ultima.publicada}</span> : null}
                </>)}
              {info.estado === 'hay_novedad' && fila(t('Digest publicado'), digest(info.ultima.digest))}
            </tbody>
          </table>
          {info.estado === 'hay_novedad' && (info.ultima.novedades?.length ?? 0) > 0 && (
            <div className="aj-fs-13 novedades-nueva">
              <p className="aj-sec-13">{t('La versión {version} trae:', { version: info.ultima.version ?? '' })}</p>
              <ul className="novedades-lista">
                {info.ultima.novedades!.map(n => (
                  <li key={n.titulo}><strong>{n.titulo}</strong> <span className="text-muted">{n.detalle}</span></li>
                ))}
              </ul>
            </div>
          )}
          {errorHistorial && <p className="aj-sec-13">{t('No se pudieron cargar las novedades.')}</p>}
        </>
      )}
      {historial && <NovedadesModal versiones={historial} onClose={() => setHistorial(null)} />}
    </div>
  )
}
