import type { MaintenanceStatus } from '../../api/maintenance'
import { formatBytes, formatPercent } from '../../utils/format'
import { VersionCard } from './diagnostico/VersionCard'
import { ComprobacionesCard } from './diagnostico/ComprobacionesCard'
import { InformeDeFallo } from '../../components/InformeDeFallo'
import { DatabaseActions } from './diagnostico/DatabaseActions'
import { PathMappingsCard } from './diagnostico/PathMappingsCard'
import { CabeceraTarjeta } from './CabeceraTarjeta'
import { ErrorDeCarga } from './ErrorDeCarga'
import { IconoAyuda, IconoBaseDatos, IconoCarpeta } from '../../components/Iconos'
import { t, tj } from '../../i18n'

export function DiagnosticsTab({ status, statusError = null, onRefresh, active = true }: {
  status: MaintenanceStatus | null
  // Whether Diagnóstico is the open area (it stays mounted, hidden, once opened).
  active?: boolean
  // Why the maintenance status could not be read: its parts say so instead of «Cargando…» for ever.
  statusError?: string | null
  onRefresh: () => void
}) {
  const db = status?.database
  const loading = <p className="aj-sec-13">{t('Cargando…')}</p>
  return (
    <div className="aj-col-16">
      <VersionCard active={active} />
      <ComprobacionesCard />
      <div className="placeholder-card">
        <CabeceraTarjeta
          icono={<IconoAyuda size={18} />}
          titulo={t('Informe de fallo')}
          descripcion={t('Para abrir un issue: copia la versión, el contrato de Uploadrr, las comprobaciones y los trackers activos, sin las claves que la app conoce. Revísalo antes de publicarlo.')}
        />
        <InformeDeFallo />
      </div>
      <div className="placeholder-card">
        <CabeceraTarjeta icono={<IconoBaseDatos size={18} />} titulo={t('Base de datos')} />
        {!db ? (statusError ? <ErrorDeCarga mensaje={t('No se pudo leer el estado.')} onReintentar={onRefresh} /> : loading) : !db.ok ? (
          <p className="aj-err-13">✗ {db.error}</p>
        ) : (
          <table className="aj-tabla aj-fs-13">
            <tbody>
              {[
                [t('Ruta'), db.db_path],
                [t('Tamaño'), formatBytes(db.size_bytes)],
                [t('Páginas'), db.page_count],
                [t('Páginas libres'), db.freelist_count],
                [t('Fragmentación'), formatPercent(db.fragmentation_pct ?? 0)],
              ].map(([k, v]) => (
                <tr key={String(k)} className="aj-fila-borde">
                  {/* El mismo ancho de etiqueta que la tabla de Versión, para que los valores casen en columna. */}
                  <td className="aj-td-etq-150">{k}</td>
                  {/* La ruta es un dato que se copia: en mono, y partida donde haga falta en vez de salirse. */}
                  <td className="aj-td-6">{k === t('Ruta') ? <span className="aj-ruta">{String(v ?? '—')}</span> : String(v ?? '—')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <DatabaseActions onRefresh={onRefresh} />
      </div>
      <div className="placeholder-card">
        <CabeceraTarjeta icono={<IconoCarpeta size={18} />} titulo={t('Inventario de configuración')} />
        {!status ? (statusError ? <p className="aj-err-13">✗ {t('No se pudo leer el estado.')}</p> : loading) : (
          <>
            <p className="aj-fs-13 aj-m-0-8">
              {tj('Directorio: {dir}', { dir: <code>{status.config_inventory.config_dir}</code> })}
            </p>
            <p className="aj-fs-13 aj-m-0-8 aj-meta">
              <span>{t('Archivos: {n}', { n: status.config_inventory.files.length })}</span>
              <span>{t('Tamaño: {size}', { size: formatBytes(status.config_inventory.total_size_bytes) })}</span>
            </p>
          </>
        )}
      </div>
      <PathMappingsCard />
    </div>
  )
}
