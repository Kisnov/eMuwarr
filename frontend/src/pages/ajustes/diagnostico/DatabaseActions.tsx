import { useState } from 'react'
import { runIntegrityCheck, runVacuum } from '../../../api/maintenance'
import { useSettingsMessage } from '../mensajes'
import { t, tj } from '../../../i18n'

// Integridad y VACUUM, dentro de la tarjeta "Base de datos" de Diagnóstico.
export function DatabaseActions({ onRefresh }: { onRefresh: () => void }) {
  const [busy, setBusy] = useState(false)
  const [vacuumConfirm, setVacuumConfirm] = useState('')
  const showMessage = useSettingsMessage()

  async function handleIntegrity() {
    setBusy(true)
    try {
      const r = await runIntegrityCheck()
      showMessage(r.ok, r.ok ? `✓ ${r.message}` : `✗ ${r.message || r.error}`)
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally { setBusy(false) }
  }

  async function handleVacuum(dry: boolean) {
    if (!dry && vacuumConfirm !== 'MANTENIMIENTO_DB') {
      showMessage(false, t('Escribe MANTENIMIENTO_DB para confirmar')); return
    }
    setBusy(true)
    try {
      const r = await runVacuum({ dry_run: dry, apply: !dry, confirmation: dry ? undefined : vacuumConfirm })
      showMessage(r.ok ?? false, r.ok ? `✓ ${r.message}` : `✗ ${r.error}`)
      if (r.ok && !dry) onRefresh()
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally { setBusy(false) }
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
        data-sin-autofoco
        value={vacuumConfirm}
        onChange={e => setVacuumConfirm(e.target.value)}
        className="form-input aj-campo-ancho"
      />
      <div className="aj-flex-8 aj-wrap">
        <button className="btn btn-secondary" onClick={handleIntegrity} disabled={busy}>{t('Verificar integridad')}</button>
        <button className="btn btn-secondary" onClick={() => handleVacuum(true)} disabled={busy}>{t('Previsualizar VACUUM')}</button>
        <button className="btn btn-danger" onClick={() => handleVacuum(false)} disabled={busy}>{t('Ejecutar VACUUM')}</button>
      </div>
    </div>
  )
}
