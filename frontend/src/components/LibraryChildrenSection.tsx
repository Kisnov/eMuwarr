import { useState, useEffect, useContext, useRef } from 'react'
import { getLibrary } from '../api/library'
import { SyncContext } from '../context/SyncContext'
import type { LibraryItemResponse, InstanceSafeResponse } from '../types/api'
import { LibraryTreeRow, type LibraryActionKind } from './LibraryTreeRow'
import { useTooltip } from './Tooltip'
import { t } from '../i18n'

// Direct children (seasons of a series, or episodes of a season) shown below an
// item's detail panel — reuses LibraryTreeRow unchanged, just seeded with the
// parent's children instead of a top-level list. Shared by the Series detail
// (Temporadas) and the Season detail (Capítulos).
export function LibraryChildrenSection({ parentId, childType, title, instances, onSelect, onAction, fichaPlegada, onAlternarFicha }: {
  parentId: number
  childType: 'season' | 'episode'
  title: string
  instances: InstanceSafeResponse[]
  onSelect: (item: LibraryItemResponse) => void
  onAction: (kind: LibraryActionKind, item: LibraryItemResponse) => void
  // Pliega la ficha de arriba (póster y las tres tarjetas) para que esta tabla
  // se quede con el alto que ocupaban. La lleva el padre porque lo que se
  // pliega vive allí; aquí solo está el botón, que es donde el usuario lo
  // busca: al lado del título de la tabla que quiere agrandar.
  fichaPlegada?: boolean
  onAlternarFicha?: () => void
}) {
  const [children, setChildren] = useState<LibraryItemResponse[]>([])
  const [loading, setLoading] = useState(true)
  // The first read failed: said as such, with a retry, not as «Sin temporadas».
  const [failed, setFailed] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)

  // Solo cuenta la última petición, la de entrar o la de tras una sincronización: una más vieja no pisa la nueva.
  const ultimaPedida = useRef(0)
  // Whether this parent's list has been read once: a refresh that fails keeps it, but with none there is nothing to keep.
  const leida = useRef(false)
  const tituloRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const esta = ++ultimaPedida.current
    leida.current = false
    setLoading(true)
    setFailed(false)
    getLibrary({ parent_id: parentId, type: childType, limit: 500 })
      .then(r => { if (esta === ultimaPedida.current) { leida.current = true; setChildren(r.items) } })
      .catch(() => { if (esta === ultimaPedida.current) { setChildren([]); setFailed(true) } })
      .finally(() => { if (esta === ultimaPedida.current) setLoading(false) })
  }, [parentId, childType, reloadKey])

  // Tras una sincronización se vuelven a pedir sin «Cargando…»: la tabla, su desplazamiento y lo desplegado se quedan.
  // Si falla, se queda lo que había.
  // With no list yet (it overtook the first read, which then gave way), its failure is shown with the retry.
  const lastInvalidatedAt = useContext(SyncContext)?.lastInvalidatedAt ?? 0
  useEffect(() => {
    if (!lastInvalidatedAt) return
    const esta = ++ultimaPedida.current
    getLibrary({ parent_id: parentId, type: childType, limit: 500 })
      .then(r => { if (esta === ultimaPedida.current) { leida.current = true; setChildren(r.items); setFailed(false) } })
      .catch(() => { if (esta === ultimaPedida.current && !leida.current) { setChildren([]); setFailed(true) } })
      .finally(() => { if (esta === ultimaPedida.current) setLoading(false) })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo cuando algo invalida la lista
  }, [lastInvalidatedAt])

  const emptyLabel = childType === 'season' ? t('Sin temporadas') : t('Sin capítulos')

  const ampliarTip = useTooltip(
    onAlternarFicha
      ? (fichaPlegada ? t('Volver a mostrar la ficha') : t('Plegar la ficha para agrandar la tabla'))
      : null)

  return (
    <div className="hijos-seccion">
      <div className="hijos-titulo">
        <h2 className="hijos-nombre" ref={tituloRef} tabIndex={-1}>{title}</h2>
        {!loading && children.length > 0 && <span className="hijos-cuenta">{children.length}</span>}
        {/* La flecha apunta a donde va a ir la tabla: arriba para comerse el
            hueco de la ficha, abajo para devolvérselo. Mismo .tree-expander
            que el desplegable de las filas en la lista, para que se lea como
            el mismo gesto. */}
        {onAlternarFicha && (
          <button
            type="button"
            className="tree-expander"
            onClick={onAlternarFicha}
            aria-expanded={!fichaPlegada}
            aria-label={fichaPlegada ? t('Volver a mostrar la ficha') : t('Plegar la ficha para agrandar la tabla')}
            {...ampliarTip.triggerProps}
          >
            {fichaPlegada ? '▼' : '▲'}
            {ampliarTip.tooltipNode}
          </button>
        )}
      </div>
      {loading ? (
        <div className="hijos-aviso">{t('Cargando…')}</div>
      ) : failed ? (
        <div className="hijos-aviso" role="alert">
          {t('No se pudo cargar')}{' '}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => {
            // The button goes with the error: the focus stays in the section, on its title.
            setReloadKey(k => k + 1)
            tituloRef.current?.focus()
          }}>{t('Reintentar')}</button>
        </div>
      ) : children.length === 0 ? (
        <div className="hijos-aviso">{emptyLabel}</div>
      ) : (
        <div className="activity-section hijos-caja">
          {/* Fills the remaining space below the detail page's fixed-height
              content (poster/fields/comparison) — same fill+internal-scroll
              pattern as Biblioteca's own list table. */}
          <div className="hijos-scroll">
            <table className="data-table bib-tabla">
              <thead>
                {/* The same grouped columns as Biblioteca's list (LibraryTreeRow), each header naming its two lines. */}
                <tr>
                  <th className="hijos-col-titulo">{t('Título')}</th>
                  <th><DoubleHeader top={[t('Resolución'), t('Source')]} bottom={[t('Grupo'), t('Proveedor')]} /></th>
                  <th><DoubleHeader top={[t('Estado')]} bottom={[t('Origen')]} /></th>
                  <th><DoubleHeader top={[t('Español'), 'eMuwarez']} bottom={[t('Petición')]} /></th>
                  <th>{t('Tamaño')}</th>
                  <th className="col-actions" id="bib-cab-acciones">{t('Acciones')}</th>
                </tr>
              </thead>
              <tbody>
                {children.map(child => (
                  <LibraryTreeRow key={child.id} item={child} depth={0} instances={instances} onSelect={onSelect} onAction={onAction} onReload={() => setReloadKey(k => k + 1)} tituloCorto />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

/** A grouped column's header with no filters: the names of its top line over those of its bottom line. */
function DoubleHeader({ top, bottom }: { top: string[]; bottom: string[] }) {
  return (
    <span className="bib-cab-doble bib-cab-fija">
      <span className="bib-cab-linea">{top.map(n => <span key={n} className="bib-cab-nombre">{n}</span>)}</span>
      <span className="bib-cab-linea">{bottom.map(n => <span key={n} className="bib-cab-nombre">{n}</span>)}</span>
    </span>
  )
}
