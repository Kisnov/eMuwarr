import { useState } from 'react'
import { t } from '../i18n'
import {
  MAX_NOMBRE_VISTA, hayAlgoQueGuardar, mismosFiltros, type FiltrosDeVista, type VistaGuardada,
} from '../utils/vistasBiblioteca'

/** Las vistas guardadas de Biblioteca, una insignia cada una, y el botón para guardar la combinación de filtros de ahora.
 * `base`: the view last applied or saved; once its filters change, they can be saved over it without a name. */
export function VistasGuardadas({ vistas, actual, base, onAplicar, onGuardar, onSobrescribir, onQuitar }: {
  vistas: VistaGuardada[]
  actual: FiltrosDeVista
  base?: string | null
  onAplicar: (vista: VistaGuardada) => void
  onGuardar: (nombre: string) => void
  onSobrescribir: (vista: VistaGuardada) => void
  onQuitar: (vista: VistaGuardada) => void
}) {
  const [poniendoNombre, setPoniendoNombre] = useState(false)
  const [nombre, setNombre] = useState('')
  const yaGuardada = vistas.some(v => mismosFiltros(v.filtros, actual))
  const vistaBase = hayAlgoQueGuardar(actual) && !yaGuardada ? vistas.find(v => v.id === base) : undefined

  const cerrar = () => { setPoniendoNombre(false); setNombre('') }
  const guardar = () => {
    if (!nombre.trim()) return
    onGuardar(nombre)
    cerrar()
  }

  return (
    <>
      {vistas.map(v => {
        const activa = mismosFiltros(v.filtros, actual)
        return (
          <span key={v.id} className={`bib-vista${activa ? ' activa' : ''}`}>
            <button type="button" className="bib-vista-nombre" aria-pressed={activa} title={t('Volver a la vista «{name}»', { name: v.nombre })} onClick={() => onAplicar(v)}>
              {v.nombre}
            </button>
            <button type="button" className="bib-vista-quitar" aria-label={t('Quitar la vista «{name}»', { name: v.nombre })} title={t('Quitar la vista')} onClick={() => onQuitar(v)}>
              ×
            </button>
          </span>
        )
      })}
      {poniendoNombre ? (
        <form className="bib-vista-nueva" onSubmit={e => { e.preventDefault(); guardar() }}>
          <input
            className="form-input bib-vista-nombre-campo"
            name="nombre-vista"
            autoComplete="off"
            placeholder={t('Ej.: Sin subir en 1080p…')}
            aria-label={t('Nombre de la vista')}
            maxLength={MAX_NOMBRE_VISTA}
            value={nombre}
            autoFocus
            onChange={e => setNombre(e.target.value)}
            onKeyDown={e => { if (e.key === 'Escape') cerrar() }}
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={!nombre.trim()}>{t('Guardar')}</button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={cerrar}>{t('Cancelar')}</button>
        </form>
      ) : hayAlgoQueGuardar(actual) && !yaGuardada && (
        <>
          {vistaBase && (
            <button type="button" className="btn btn-primary btn-sm" title={t('Guarda los filtros, la búsqueda y el orden de ahora en la vista «{name}»', { name: vistaBase.nombre })} onClick={() => onSobrescribir(vistaBase)}>
              {t('Guardar en «{name}»', { name: vistaBase.nombre })}
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" title={t('Guarda los filtros, la búsqueda y el orden de ahora')} onClick={() => setPoniendoNombre(true)}>
            {t('+ Guardar vista')}
          </button>
        </>
      )}
    </>
  )
}
