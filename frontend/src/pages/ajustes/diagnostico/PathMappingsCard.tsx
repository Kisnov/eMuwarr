import { useState, useEffect } from 'react'
import { useUnsavedGuard } from '../../../utils/unsavedGuard'
import { fetchSettings, updateSettings } from '../../../api/settings'
import { useTooltip } from '../../../components/Tooltip'
import { IconoCerrar, IconoRutas } from '../../../components/Iconos'
import { useSettingsMessageAdapter } from '../mensajes'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { ErrorDeCarga } from '../ErrorDeCarga'
import { t } from '../../../i18n'

function RemoveMappingRuleButton({ onClick, disabled }: { onClick: () => void; disabled: boolean }) {
  const { triggerProps, tooltipNode } = useTooltip(t('Quitar regla'))
  return (
    <button className="btn btn-ghost btn-sm" type="button" onClick={onClick} disabled={disabled} aria-label={t('Quitar regla')} {...triggerProps}><IconoCerrar size={14} />{tooltipNode}</button>
  )
}

// ---------- Path mappings card (library.path_mappings only) ----------
// Self-contained like AccountCard: its own load/save, untouched by
// ConfigTab's dirty-tracking or "Guardar configuración" button. PUT /settings
// only writes fields it's given, so saving here never touches anything else.
export function PathMappingsCard() {
  const [mappings, setMappings] = useState<{ from: string; to: string }[]>([])
  const [loading, setLoading] = useState(true)
  // Si la carga falla no se enseña el editor: con una lista vacía, guardar borraría las reglas que sí existen.
  const [errorCarga, setErrorCarga] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)
  const [saving, setSaving] = useState(false)
  const setMsg = useSettingsMessageAdapter()
  const [baseline, setBaseline] = useState('[]')

  useEffect(() => {
    fetchSettings()
      .then(s => {
        const m = s.path_mappings ?? []
        setMappings(m)
        setBaseline(JSON.stringify(m))
      })
      .catch((e: unknown) => setErrorCarga((e instanceof Error ? e.message : String(e)) || t('error desconocido')))
      .finally(() => setLoading(false))
  }, [intento])

  function reintentar() {
    setErrorCarga(null)
    setLoading(true)
    setIntento(n => n + 1)
  }

  const dirty = JSON.stringify(mappings) !== baseline
  useUnsavedGuard('rutas', dirty)

  async function handleSave() {
    setSaving(true)
    setMsg(null)
    try {
      const cleaned = mappings.map(m => ({ from: m.from.trim(), to: m.to.trim() })).filter(m => m.from && m.to)
      const updated = await updateSettings({ path_mappings: cleaned })
      const m = updated.path_mappings ?? []
      setMappings(m)
      setBaseline(JSON.stringify(m))
      setMsg({ ok: true, text: t('✓ Mapeo de rutas guardado') })
    } catch (e: unknown) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoRutas size={18} />}
        titulo={t('Mapeo de rutas (biblioteca remota)')}
        descripcion={t('Traduce la ruta que reporta Radarr/Sonarr a la ruta donde la app alcanza el archivo (monta la biblioteca por SSHFS/NFS/SMB donde quieras). Se aplica al leer MediaInfo, verificar y subir. Sin reglas, no cambia nada.')}
      />
      {loading ? (
        <p className="aj-muted-13">{t('Cargando…')}</p>
      ) : errorCarga ? (
        <ErrorDeCarga mensaje={t('No se pudieron cargar las reglas: {error}', { error: errorCarga })} onReintentar={reintentar} />
      ) : (
        <>
          <div className="aj-col-8">
            {mappings.length === 0 && (
              <span className="form-hint">{t('No hay reglas. Añade una para acceder a una biblioteca remota.')}</span>
            )}
            {mappings.map((m, i) => (
              <div key={i} className="aj-flex-c-8 aj-wrap">
                <input
                  className="form-input aj-campo-ruta"
                  aria-label={t('Regla {n}: ruta de Radarr/Sonarr', { n: i + 1 })}
                  value={m.from} disabled={saving} placeholder={t('Ruta de Radarr/Sonarr: /data/media')}
                  onChange={e => setMappings(p => p.map((x, j) => j === i ? { ...x, from: e.target.value } : x))}
                />
                <span className="aj-muted" aria-hidden>→</span>
                <input
                  className="form-input aj-campo-ruta"
                  aria-label={t('Regla {n}: ruta local', { n: i + 1 })}
                  value={m.to} disabled={saving} placeholder={t('Ruta local: /home/alvaro/mnt/emu-media')}
                  onChange={e => setMappings(p => p.map((x, j) => j === i ? { ...x, to: e.target.value } : x))}
                />
                <RemoveMappingRuleButton disabled={saving} onClick={() => setMappings(p => p.filter((_, j) => j !== i))} />
              </div>
            ))}
          </div>
          <div className="aj-flex-c-12 aj-mt-10">
            <button className="btn btn-secondary btn-sm" type="button" disabled={saving}
              onClick={() => setMappings(p => [...p, { from: '', to: '' }])}>{t('+ Añadir regla')}</button>
            <button className="btn btn-primary btn-sm" type="button" onClick={handleSave} disabled={saving || !dirty}>
              {saving ? t('Guardando…') : t('Guardar cambios')}
            </button>
          </div>
        </>
      )}
    </div>
  )
}
