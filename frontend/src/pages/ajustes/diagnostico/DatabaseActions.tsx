import { useState } from 'react'
import { previewVacuum, runIntegrityCheck, runVacuum } from '../../../api/maintenance'
import { useMaintenanceRuns } from '../../../hooks/useMaintenanceRuns'
import { MaintenanceResult } from '../MaintenanceResult'
import { useSettingsMessage } from '../mensajes'
import { t, tj } from '../../../i18n'

// Integridad y VACUUM, dentro de la tarjeta "Base de datos" de Diagnóstico.
export function DatabaseActions({ onRefresh }: { onRefresh: () => void }) {
  const [busy, setBusy] = useState(false)
  const [vacuumConfirm, setVacuumConfirm] = useState('')
  const showMessage = useSettingsMessage()

  // The check and VACUUM go on in the server: this card follows them, also after leaving the page.
  const { runs, start } = useMaintenanceRuns(operation => { if (operation === 'vacuum') onRefresh() })
  const checking = !!runs.integrity_check?.running
  const compacting = !!runs.vacuum?.running
  const blocked = busy || checking || compacting

  async function attempt(action: () => Promise<void>) {
    if (blocked) return
    setBusy(true)
    try {
      await action()
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally { setBusy(false) }
  }

  const handleIntegrity = () => attempt(() => start('integrity_check', runIntegrityCheck))

  const handlePreview = () => attempt(async () => {
    const r = await previewVacuum()
    showMessage(r.ok, r.ok ? `✓ ${r.message}` : `✗ ${r.error}`)
  })

  async function handleVacuum() {
    if (vacuumConfirm !== 'MANTENIMIENTO_DB') {
      showMessage(false, t('Escribe MANTENIMIENTO_DB para confirmar')); return
    }
    await attempt(() => start('vacuum', () => runVacuum(vacuumConfirm)))
  }

  return (
    <div className="aj-col-8 aj-mt-14">
      <p className="aj-sec-13 aj-m-0">
        {tj('{integrity} ejecuta {pragma} (solo lectura). {vacuum} compacta la BD y libera las páginas libres; escribe {confirm} para ejecutarlo.', {
          integrity: <strong>{t('Verificar integridad')}</strong>,
          pragma: <code>PRAGMA integrity_check</code>,
          vacuum: <strong>VACUUM</strong>,
          confirm: <code>MANTENIMIENTO_DB</code>,
        })}
      </p>
      <input
        type="text"
        placeholder={t('Confirmación: MANTENIMIENTO_DB')}
        aria-label={t('Confirmación de VACUUM')}
        data-no-autofocus
        value={vacuumConfirm}
        onChange={e => setVacuumConfirm(e.target.value)}
        className="form-input aj-campo-ancho"
      />
      <div className="aj-flex-8 aj-wrap">
        {/* aria-disabled: they take a while, and a disabled button would drop the keyboard focus. */}
        <button className="btn btn-secondary" onClick={handleIntegrity} aria-disabled={blocked || undefined}>
          {checking ? t('Verificando…') : t('Verificar integridad')}
        </button>
        <button className="btn btn-secondary" onClick={handlePreview} aria-disabled={blocked || undefined}>{t('Previsualizar VACUUM')}</button>
        <button className="btn btn-danger" onClick={handleVacuum} aria-disabled={blocked || undefined}>
          {compacting ? t('Compactando…') : t('Ejecutar VACUUM')}
        </button>
      </div>
      <MaintenanceResult run={runs.integrity_check} />
      <MaintenanceResult run={runs.vacuum} />
    </div>
  )
}
