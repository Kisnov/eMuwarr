import { useState, useEffect, useCallback, useRef } from 'react'
import {
  createBackup,
  listBackups,
  downloadBackup,
  uploadBackup,
  restoreBackup,
  type MaintenanceStatus,
  type BackupInfo,
} from '../../api/maintenance'
import { endSession, releaseClosedSession, retainClosedSession } from '../../api/client'
import { formatBytes, formatDate } from '../../utils/format'
import { hasUnsavedChanges } from '../../utils/unsavedGuard'
import { t, tj } from '../../i18n'
import { useMaintenanceRuns } from '../../hooks/useMaintenanceRuns'
import { useSettingsMessage } from './mensajes'
import { MaintenanceResult } from './MaintenanceResult'
import { CabeceraTarjeta } from './CabeceraTarjeta'
import { IconoArchivo, IconoGuardar, IconoRestaurar } from '../../components/Iconos'

const TIPO_COPIA: Record<BackupInfo['tipo'], string> = {
  manual: t('Manual'), automatica: t('Automática'), antes_de_restaurar: t('Antes de restaurar'), subida: t('Subida|copia'),
}

export function BackupTab({ status, onRefresh, onRestoring, onRestored, unsavedChanges = false }: {
  status: MaintenanceStatus | null
  onRefresh: () => void
  // A real restore replaced the settings: the page reads them again, so no form saves its older copy over them.
  onRestored?: () => void
  // A real restore is sent (true) or answered (false), whatever the result.
  onRestoring?: (busy: boolean) => void
  // The page's forms hold unsaved edits: a real restore waits until they are saved or discarded, not to drop them.
  unsavedChanges?: boolean
}) {
  const [backups, setBackups] = useState<BackupInfo[]>([])
  const [backupDir, setBackupDir] = useState('')
  const [busy, setBusy] = useState(false)
  const [restoreName, setRestoreName] = useState('')
  const [restoreConfirm, setRestoreConfirm] = useState('')
  // The answer of a restore that closed every session, this one too: it stays in view (it names the copy that undoes
  // it) until the user goes to the login page, since any request from here on would get a 401 and leave at once.
  const [sesionCerrada, setSesionCerrada] = useState<string | null>(null)
  const subirRef = useRef<HTMLInputElement>(null)

  const showMessage = useSettingsMessage()

  const loadBackups = useCallback(async () => {
    try {
      const r = await listBackups()
      setBackups(r.backups)
      setBackupDir(r.backup_dir)
    } catch { /* ignore */ }
  }, [])

  useEffect(() => { loadBackups() }, [loadBackups])

  // Leaving the page while a closed session's answer is on screen ends the hold: otherwise every request would keep
  // failing as «No autorizado» with no button left to log in again. A restore still in flight settles it on arrival.
  const montada = useRef(true)
  const mostrada = useRef(false)
  useEffect(() => {
    montada.current = true
    return () => {
      montada.current = false
      if (mostrada.current) { mostrada.current = false; endSession() }
    }
  }, [])

  function iniciarSesion() {
    mostrada.current = false
    endSession()
  }

  // A backup goes on in the server: this page follows it, also one started before leaving it or in another tab.
  const { runs, start } = useMaintenanceRuns(operation => {
    if (operation !== 'backup') return
    void loadBackups()
    onRefresh()
  })
  const creating = !!runs.backup?.running

  async function handleBackup() {
    if (busy || creating) return
    setBusy(true)
    try {
      await start('backup', createBackup)
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setBusy(false)
    }
  }

  async function handleDownload(b: BackupInfo) {
    try {
      await downloadBackup(b.name)
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleUpload(file: File | undefined) {
    if (!file) return
    setBusy(true)
    try {
      const r = await uploadBackup(file)
      showMessage(true, t('✓ Backup subido: {name} ({size}). Ya puedes elegirlo para restaurar', { name: r.name, size: formatBytes(r.size_bytes) }))
      loadBackups()
      onRefresh()
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setBusy(false)
      if (subirRef.current) subirRef.current.value = ''
    }
  }

  async function handleRestore(dry: boolean) {
    if (!restoreName) { showMessage(false, t('Elige un backup')); return }
    if (!dry && restoreConfirm !== 'RESTAURAR_CONFIG') {
      showMessage(false, t('Escribe RESTAURAR_CONFIG para confirmar')); return
    }
    // Every draft counts, also those outside the save bar (the path mappings in Diagnóstico).
    if (!dry && (unsavedChanges || hasUnsavedChanges())) { showMessage(false, t('Guarda o descarta los cambios sin guardar antes de restaurar')); return }
    setBusy(true)
    if (!dry) onRestoring?.(true)
    let sesionesCerradas = false
    if (!dry) retainClosedSession()  // the sessions close before the answer arrives: a poll's 401 must not leave first
    try {
      const r = await restoreBackup(restoreName, {
        dry_run: dry,
        apply: !dry,
        confirmation: dry ? undefined : restoreConfirm,
      })
      // Also a restore that failed once the copy's database was in place: its message names the copy that undoes it.
      sesionesCerradas = !dry && !!r.sesiones_cerradas
      if (sesionesCerradas) {
        if (montada.current) {
          mostrada.current = true
          setSesionCerrada(r.ok ? `✓ ${r.message}` : `✗ ${r.error}`)
        } else {
          endSession()  // nobody is left to show it: leave as a 401 would
        }
      } else {
        showMessage(r.ok, r.ok ? `✓ ${r.message}` : `✗ ${r.error}`)
        if (r.ok && !dry) { loadBackups(); onRefresh() }  // la copia de antes de restaurar
      }
    } catch (e: unknown) {
      showMessage(false, `✗ ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setBusy(false)
      // A real restore that failed may still have written part of the copy: the forms read the settings again either
      // way. Nothing is lost, since a real restore only starts without drafts.
      if (!dry) {
        if (!sesionesCerradas) { releaseClosedSession(); onRestored?.() }
        onRestoring?.(false)
      }
    }
  }

  return (
    <div className="aj-col-16">
      <div className="placeholder-card">
        <CabeceraTarjeta
          icono={<IconoGuardar size={18} />}
          titulo={t('Crear backup')}
          descripcion={tj('Crea un archivo {ext} del directorio de configuración, sin las claves: las API keys, la contraseña de qBittorrent, el webhook de Discord y el token de Telegram van vacíos, y no entran el {config} ni las cookies de Uploadrr.', {
            ext: <code>.tar.gz</code>,
            config: <code>config.yaml</code>,
          })}
        />
        {/* aria-disabled: it takes a while, and a disabled button would drop the keyboard focus. */}
        <button className="btn btn-primary aj-mb-8" onClick={handleBackup} aria-disabled={busy || creating || undefined}>
          {creating ? t('Creando…') : t('Crear backup ahora')}
        </button>
        <MaintenanceResult run={runs.backup}
          text={r => t('✓ Backup creado: {name} ({size})', { name: r.archive_name ?? '', size: formatBytes(r.size_bytes) })} />
      </div>

      <div className="placeholder-card">
        <CabeceraTarjeta icono={<IconoArchivo size={18} />} titulo={t('Backups existentes ({n})', { n: status?.backups_count ?? backups.length })} />
        {backupDir && (
          <p className="aj-sec-12 aj-m-0-10">
            {tj('Ubicación: {dir}', { dir: <code>{backupDir}</code> })}
          </p>
        )}
        <p className="aj-sec-12 aj-m-0-10">
          {t('Las automáticas las crea la tarea Copia de seguridad (en Tareas) y se guardan las últimas; las manuales y las que subas no se borran solas.')}
        </p>
        {backups.length === 0 ? (
          <p className="aj-sec-13">{t('No hay backups.')}</p>
        ) : (
          // En una caja estrecha (tableta, móvil) Tipo, Tamaño y Fecha pasan a una segunda línea bajo el nombre, que se
          // parte, y «Descargar» sigue a la vista (`.aj-backups` en ajustes.css).
          <div className="aj-desborde-x aj-backups">
            <table className="aj-tabla aj-fs-12">
              <thead>
                <tr>
                  <th className="aj-th">{t('Nombre')}</th>
                  {[t('Tipo'), t('Tamaño'), t('Fecha')].map(h => (
                    <th key={h} className="aj-th aj-backups__col">{h}</th>
                  ))}
                  <th className="aj-th"><span className="solo-lector">{t('Acciones')}</span></th>
                </tr>
              </thead>
              <tbody>
                {backups.map(b => {
                  const tipo = `${TIPO_COPIA[b.tipo]}${b.con_claves ? t(' · con claves') : b.con_claves === null ? t(' · puede llevar claves') : ''}`
                  return (
                  <tr key={b.path} className="aj-fila-borde">
                    <td className="aj-td-5">
                      <span className="aj-ruta">{b.name}</span>
                      <span className="aj-backups__meta">{tipo} · {formatBytes(b.size_bytes)} · {formatDate(b.created_at)}</span>
                    </td>
                    <td className="aj-td-5 aj-backups__col">{tipo}</td>
                    <td className="aj-td-5 aj-backups__col">{formatBytes(b.size_bytes)}</td>
                    <td className="aj-td-5 aj-backups__col">{formatDate(b.created_at)}</td>
                    <td className="aj-td-5 aj-der">
                      <button className="btn btn-secondary btn-sm" onClick={() => handleDownload(b)} aria-label={t('Descargar {name}', { name: b.name })}>{t('Descargar')}</button>
                    </td>
                  </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <div className="aj-mt-12">
          <input
            ref={subirRef}
            type="file"
            accept=".gz,.tgz,application/gzip"
            hidden
            onChange={e => handleUpload(e.target.files?.[0])}
          />
          <button className="btn btn-secondary" onClick={() => subirRef.current?.click()} disabled={busy}>
            {busy ? t('Trabajando…') : t('Subir un backup…')}
          </button>
        </div>
      </div>

      <div className="placeholder-card">
        <CabeceraTarjeta
          icono={<IconoRestaurar size={18} />}
          titulo={t('Restaurar backup')}
          descripcion={tj('Elige uno de los backups existentes en {dir}. Las claves que el backup no lleve se quedan como las tienes ahora.', {
            dir: <code>{backupDir || '…'}</code>,
          })}
        />
        <select
          aria-label={t('Backup que restaurar')}
          className="form-input form-select aj-w-100 aj-mb-8"
          value={restoreName}
          onChange={e => setRestoreName(e.target.value)}
        >
          <option value="">{t('Selecciona un backup…')}</option>
          {backups.map(b => (
            <option key={b.path} value={b.name}>{b.name} ({formatBytes(b.size_bytes)})</option>
          ))}
        </select>
        <input
          type="text"
          aria-label={t('Confirmación de la restauración')}
          data-no-autofocus
          autoComplete="off"
          placeholder={t('Confirmación: RESTAURAR_CONFIG (solo para restauración real)')}
          value={restoreConfirm}
          onChange={e => setRestoreConfirm(e.target.value)}
          className="form-input aj-campo-ancho aj-mb-10"
        />
        <div className="aj-flex-8">
          <button className="btn btn-secondary" onClick={() => handleRestore(true)} disabled={busy || !!sesionCerrada}>{t('Previsualizar')}</button>
          <button className="btn btn-danger" onClick={() => handleRestore(false)} disabled={busy || !!sesionCerrada}>{t('Restaurar')}</button>
        </div>
        {sesionCerrada && (
          <div role="status" className="aj-mt-12">
            <p className="aj-m-0-10">{sesionCerrada}</p>
            <p className="aj-sec-12 aj-m-0-10">{t('Esta sesión se ha cerrado con la restauración.')}</p>
            <button className="btn btn-primary" onClick={iniciarSesion}>{t('Iniciar sesión')}</button>
          </div>
        )}
      </div>
    </div>
  )
}
