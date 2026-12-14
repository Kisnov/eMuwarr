import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { guardarObjetivos } from '../api/estadisticas'
import { useAccountGoals, type AccountGoals } from '../hooks/useAccountGoals'
import type { PuntoCuenta, RitmosCuenta } from '../types/api'
import { formatNumero } from '../utils/format'
import {
  antiguedadTexto, progreso, textoPlazo, TIPOS, type Objetivo, type ObjetivosCuenta as Datos, type TipoObjetivo,
} from '../utils/objetivos'
import { t, tj } from '../i18n'

const ORDEN_TIPOS = Object.keys(TIPOS) as TipoObjetivo[]
const DECIMALES: Record<TipoObjetivo, number> = { subido: 2, ratio: 2, bonus: 0, seeding: 0, antiguedad: 1 }

const cifra = (tipo: TipoObjetivo, n: number, extra = 0) => {
  const unidad = TIPOS[tipo].unidad
  return `${formatNumero(n, DECIMALES[tipo] + extra)}${unidad ? ` ${unidad}` : ''}`
}

/** «actual / meta»; si el redondeo las iguala sin estar cumplida (1,231 y 1,234 → «1,23 / 1,23»), con los decimales
 * que hagan falta para distinguirlas (hasta 12). */
function cifras(tipo: TipoObjetivo, actual: number | null, meta: number, cumplido: boolean): string {
  if (actual === null) return `— / ${cifra(tipo, meta)}`
  let extra = 0
  while (!cumplido && extra < 12 && cifra(tipo, actual, extra) === cifra(tipo, meta, extra)) extra++
  return `${cifra(tipo, actual, extra)} / ${cifra(tipo, meta, extra)}`
}

const hoyIso = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

// En el editor cada fila lleva un id propio: con el tipo como clave, cambiar el tipo rehacía el selector y perdía el foco.
type Fila = Objetivo & { id: number }
type Borrador = { fecha_alta: string | null; objetivos: Fila[] }
let siguienteId = 0
const borradorDe = (d: Datos): Borrador => ({ ...d, objetivos: d.objetivos.map(o => ({ ...o, id: ++siguienteId })) })

// Tus objetivos en eMuwarez y tu antigüedad (la fecha de alta la escribes tú: la API no la da). El progreso sale de la
// última instantánea, y cuándo llegas, de los ritmos de la última semana. Se piden cada vez que se entra (`visible`).
// The page can hold the read itself (`goals`, from useAccountGoals) so that it outlives this panel: Estadísticas
// unmounts it on another tracker and shows it again, with its data, on coming back.
export function ObjetivosCuenta({ visible, ultimo, ritmos, goals }: {
  visible: boolean; ultimo: PuntoCuenta | undefined; ritmos: RitmosCuenta | null; goals?: AccountGoals
}) {
  const own = useAccountGoals(goals ? false : visible)
  const { data: datos, setData: setDatos, loadFailed: falloCarga, retry, generation: generacion } = goals ?? own
  const [editando, setEditando] = useState<Borrador | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [guardando, setGuardando] = useState(false)
  // Opening the editor moves focus to its first field, and closing it (Cancelar or a save) back to «Editar»: the
  // button that was pressed unmounts, and focus would otherwise fall to the page's body.
  const editButton = useRef<HTMLButtonElement>(null)
  const firstField = useRef<HTMLInputElement>(null)
  const focusNext = useRef<'form' | 'edit' | null>(null)
  const isOpen = editando !== null
  useEffect(() => {
    const target = focusNext.current === 'form' ? firstField.current : focusNext.current === 'edit' ? editButton.current : null
    if (!target) return
    focusNext.current = null
    target.focus()
  }, [isOpen])

  // After «Quitar», focus goes to the next goal's type, else the previous one's, else «Añadir objetivo»: the button
  // that was pressed is gone with its row.
  const typeSelects = useRef(new Map<number, HTMLSelectElement>())
  const addButton = useRef<HTMLButtonElement>(null)
  const focusAfterRemove = useRef<number | 'add' | null>(null)
  useEffect(() => {
    const target = focusAfterRemove.current
    if (target === null) return
    focusAfterRemove.current = null
    ;(target === 'add' ? addButton.current : typeSelects.current.get(target))?.focus()
  }, [editando])

  const hoy = new Date()
  // A pace needs two snapshots: until then every figure of `ritmos` is null. Each goal is judged by its own pace (the
  // bonus by the bonus per hour, the ratio by both upload and download per day), as `progreso` does.
  const hasPaceFor = (tipo: TipoObjetivo) => {
    if (ritmos === null) return false
    if (tipo === 'subido') return ritmos.subido_dia !== null
    if (tipo === 'bonus') return ritmos.bonus_hora !== null
    // The ratio's date also needs today's uploaded and downloaded totals, not just the pace (see `progreso`).
    if (tipo === 'ratio') {
      return ritmos.subido_dia !== null && ritmos.bajado_dia !== null
        && ultimo?.subido_bytes != null && ultimo.bajado_bytes != null
    }
    // Seeding has no pace to project (and the account's age always has its date): only the figures.
    return false
  }

  const guardar = async () => {
    if (!editando) return
    setGuardando(true)
    setError(null)
    generacion.current++
    try {
      const guardados = await guardarObjetivos({
        fecha_alta: editando.fecha_alta || null,
        objetivos: editando.objetivos.map(({ tipo, valor }) => ({ tipo, valor })),
      })
      generacion.current++   // también lo que se pidió mientras se guardaba (con «Reintentar») llega tarde
      setDatos(guardados)
      focusNext.current = 'edit'
      setEditando(null)
    } catch {
      setError(t('No se pudieron guardar. Revisa que cada cifra sea mayor que 0 y la fecha no sea futura.'))
    } finally {
      setGuardando(false)
    }
  }

  const cambiar = (id: number, o: Partial<Objetivo>) =>
    setEditando(e => e && { ...e, objetivos: e.objetivos.map(x => (x.id === id ? { ...x, ...o } : x)) })
  const libres = (e: Borrador) => ORDEN_TIPOS.filter(x => !e.objetivos.some(o => o.tipo === x))
  const cancel = () => { focusNext.current = 'edit'; setEditando(null); setError(null) }
  const removeGoal = (e: Borrador, id: number) => {
    const i = e.objetivos.findIndex(x => x.id === id)
    focusAfterRemove.current = e.objetivos[i + 1]?.id ?? e.objetivos[i - 1]?.id ?? 'add'
    setEditando({ ...e, objetivos: e.objetivos.filter(x => x.id !== id) })
  }
  // Escape inside the editor is «Cancelar» (a native select's open list takes its own Escape first).
  const onEditorKeyDown = (ev: KeyboardEvent) => {
    if (ev.key !== 'Escape' || guardando) return
    ev.preventDefault()
    ev.stopPropagation()
    cancel()
  }

  return (
    <section className="est-objetivos" aria-labelledby="est-grupo-objetivos">
      {/* One line: the heading, «Editar» beside it and the account's age on the right. */}
      <div className="est-objetivos-cab">
        <h3 className="est-grupo-titulo" id="est-grupo-objetivos">{t('Objetivos')}</h3>
        {datos && !editando && (
          <button type="button" ref={editButton} className="btn btn-ghost btn-sm"
            onClick={() => { focusNext.current = 'form'; setEditando(borradorDe(datos)) }}>
            {datos.objetivos.length || datos.fecha_alta ? t('Editar') : t('Añadir objetivos')}
          </button>
        )}
        {datos?.fecha_alta && !editando && (
          <span className="est-nota est-goals-age">{tj('Antigüedad: {value}.', { value: <strong>{antiguedadTexto(datos.fecha_alta, hoy)}</strong> })}</span>
        )}
      </div>

      {falloCarga && (
        <p className="est-nota est-aviso" role="status">
          {datos ? t('No se pudieron cargar tus objetivos; se enseñan los de la última vez.') : t('No se pudieron cargar tus objetivos.')}{' '}
          <button type="button" className="btn btn-ghost btn-sm" onClick={retry}>{t('Reintentar')}</button>
        </p>
      )}

      {/* The first read: the panel says so rather than standing empty between the pace strip and the charts. */}
      {!datos && !falloCarga && <p className="est-nota" role="status">{t('Cargando…')}</p>}

      {!datos ? null : editando ? (
        <form className="est-objetivos-form" onSubmit={e => { e.preventDefault(); void guardar() }} onKeyDown={onEditorKeyDown}>
          {/* Mientras se guarda no se toca nada: lo que se cambiara después de enviar se perdería al cerrar. */}
          <fieldset className="est-objetivos-campos" disabled={guardando}>
            <label className="est-objetivos-fila">
              <span>{t('Fecha de alta en eMuwarez')}</span>
              <input type="date" ref={firstField} className="form-input" aria-label={t('Fecha de alta en eMuwarez')} max={hoyIso()}
                value={editando.fecha_alta ?? ''} onChange={e => setEditando({ ...editando, fecha_alta: e.target.value || null })} />
            </label>
            {editando.objetivos.map(o => (
              <div className="est-objetivos-fila" key={o.id}>
                <select className="form-input form-select" aria-label={t('Tipo de objetivo')} value={o.tipo}
                  ref={el => { if (el) typeSelects.current.set(o.id, el); else typeSelects.current.delete(o.id) }}
                  onChange={e => cambiar(o.id, { tipo: e.target.value as TipoObjetivo })}>
                  {[o.tipo, ...libres(editando)].map(x => <option key={x} value={x}>{TIPOS[x].nombre}</option>)}
                </select>
                <input type="number" className="form-input" min="0" step="any" aria-label={t('Objetivo de {name}', { name: TIPOS[o.tipo].nombre })}
                  value={Number.isNaN(o.valor) ? '' : o.valor} onChange={e => cambiar(o.id, { valor: e.target.valueAsNumber })} />
                <span className="est-objetivos-unidad">{TIPOS[o.tipo].unidad}</span>
                <button type="button" className="btn btn-ghost btn-sm" aria-label={t('Quitar el objetivo de {name}', { name: TIPOS[o.tipo].nombre })}
                  onClick={() => removeGoal(editando, o.id)}>{t('Quitar')}</button>
              </div>
            ))}
            {error && <p className="est-nota est-aviso" role="alert">{error}</p>}
            <div className="est-objetivos-botones">
              {libres(editando).length > 0 && (
                <button type="button" ref={addButton} className="btn btn-secondary btn-sm"
                  onClick={() => setEditando({ ...editando, objetivos: [...editando.objetivos, { tipo: libres(editando)[0], valor: NaN, id: ++siguienteId }] })}>
                  {t('Añadir objetivo')}
                </button>
              )}
              <button type="submit" className="btn btn-primary btn-sm">{t('Guardar')}</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={cancel}>{t('Cancelar')}</button>
            </div>
          </fieldset>
        </form>
      ) : (
        <>
          {datos.objetivos.length === 0 && !datos.fecha_alta && (
            <p className="est-nota">{t('Ponte una meta (subido, ratio, bonus, seeding o antigüedad) y aquí verás cuánto te falta y cuándo llegas a este ritmo.')}</p>
          )}
          <ul className="est-objetivos-lista">
            {datos.objetivos.map(o => {
              const p = progreso(o, ultimo, ritmos, datos.fecha_alta, hoy)
              // «Sin fecha a este ritmo» is a conclusion from a pace: with no figure or no pace yet (no snapshots, a failed
              // load) there is none to draw, so no date is shown at all.
              const plazo = p.cumplido ? t('Cumplido') : p.dias !== null ? textoPlazo(p.dias)
                : o.tipo === 'antiguedad' && !datos.fecha_alta ? t('Falta tu fecha de alta')
                : p.actual !== null && hasPaceFor(o.tipo) ? t('Sin fecha a este ritmo') : null
              return (
                <li key={o.tipo}>
                  <div className="est-objetivo-texto">
                    <span className="est-objetivo-nombre">{TIPOS[o.tipo].nombre}</span>
                    <span className="est-objetivo-cifras">
                      {cifras(o.tipo, p.actual, o.valor, p.cumplido)}
                      {plazo && <span className={p.cumplido ? 'est-objetivo-cumplido' : 'est-objetivo-plazo'}> · {plazo}</span>}
                    </span>
                  </div>
                  {/* Sin cifra actual no se anuncia un 0 %: la barra queda vacía y sin valor. El avance va en scaleX,
                      como en el resto de .progress-bar (dashboard.css). */}
                  <div className="progress-bar" role="progressbar" aria-label={t('{name}: progreso', { name: TIPOS[o.tipo].nombre })}
                    aria-valuemin={0} aria-valuemax={100}
                    aria-valuenow={p.fraccion === null ? undefined : Math.round(p.fraccion * 100)}>
                    <div className="progress-fill" style={{ transform: `scaleX(${p.fraccion ?? 0})` }} />
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      )}
    </section>
  )
}
