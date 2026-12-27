import { useState } from 'react'
import { Popover, PopoverContent, PopoverTrigger } from '@ui-sdk/react/popover'
import { useTooltip } from './Tooltip'
import { t } from '../i18n'
import { resumenFiltro, siguienteSeleccion, siguienteExclusion, opcionesQueCoinciden, EXCLUIDO } from '../utils/filtroColumna'

export interface FilterOption { value: string; label: string }

// With multiple selection each option is a real checkbox: that shows more than one can be ticked, the space bar works
// and a screen reader announces it. «Desmarcar todo» (value '') stays a button: it clears the filter, it isn't a value.
// With `onOcultar` a button beside the checkbox hides that value: the row is struck through and leaves the table.
function FilterOptionButton({ option, selected, oculta, multiple, onClick, onOcultar, disabled = false }: {
  option: FilterOption; selected: boolean; oculta: boolean; multiple: boolean; onClick: () => void; onOcultar?: () => void
  disabled?: boolean
}) {
  if (multiple) {
    return (
      <div className="hf-fila">
        <label className={`hf-option hf-check${selected ? ' selected' : ''}${oculta ? ' hf-oculta' : ''}`}>
          <input type="checkbox" checked={selected} onChange={onClick} />
          <span>{option.label}</span>
        </label>
        {onOcultar && (
          <button
            type="button"
            className={`hf-ocultar${oculta ? ' on' : ''}`}
            onClick={onOcultar}
            aria-pressed={oculta}
            aria-label={t('Ocultar {name}', { name: option.label })}
            title={oculta ? t('Dejar de ocultar') : t('Ocultar')}
          >⊘</button>
        )}
      </div>
    )
  }
  return (
    <button
      type="button"
      className={`hf-option${selected ? ' selected' : ''}`}
      onClick={onClick}
      disabled={disabled}
    >
      {option.label}
    </button>
  )
}

// Column filter in the header: the whole header is the button, and its <th> gives up its padding so it fills the cell
// (components.css, `th:has(> .hf-trigger)`). With a list as `value` the menu stays open while options are ticked.
// UI SDK's Popover places it, moves the focus in and out, and closes it with Escape, Tab or a press outside.
export function HeaderFilter<T extends string | string[]>({ label, value, options, onChange, ocultable }: {
  label: string
  value: T
  options: FilterOption[]
  onChange: (v: T) => void
  // Cada opción puede ocultarse, además de marcarse (solo con selección múltiple).
  ocultable?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [texto, setTexto] = useState('')
  const multiple = Array.isArray(value)
  const elegidos: string[] = Array.isArray(value) ? value : value ? [value] : []
  const active = elegidos.length > 0
  const accent = 'var(--text-accent)'
  const resumen = resumenFiltro(elegidos, options)
  // Con muchas opciones (los grupos de release son cientos) se busca escribiendo.
  const buscador = options.length > 10
  const visibles = opcionesQueCoinciden(options, texto)
  const { triggerProps: caretTip, tooltipNode: caretTooltip } = useTooltip(
    active ? t('Filtrado: {summary}', { summary: resumen }) : multiple ? t('Filtrar (puedes marcar varios)') : t('Filtrar'),
  )
  const alCambiar = (abierto: boolean) => {
    if (abierto) setTexto('')
    setOpen(abierto)
  }
  const elegir = (v: string) => {
    if (!multiple) {
      onChange(v as T)
      setOpen(false)
      return
    }
    const sig = siguienteSeleccion(elegidos, v)
    if (sig !== elegidos) onChange(sig as T)
  }
  const ocultar = (v: string) => onChange(siguienteExclusion(elegidos, v) as T)

  return (
    <Popover open={open} onOpenChange={alCambiar}>
      <PopoverTrigger
        className={`hf-trigger${active ? ' active' : ''}`}
        onClick={e => e.stopPropagation()}
        aria-label={active ? t('Filtrar {column} (filtrado: {summary})', { column: label, summary: resumen }) : t('Filtrar {column}', { column: label })}
        style={{ color: active ? accent : undefined }}
        {...caretTip}
      >
        <span>{label}</span>
        <span aria-hidden className="hf-caret" style={{ color: active ? accent : undefined }}>▼</span>
        {multiple && elegidos.length > 1 && <span aria-hidden className="hf-count">{elegidos.length}</span>}
        {/* Con el menú abierto taparía el buscador. */}
        {!open && caretTooltip}
      </PopoverTrigger>

      <PopoverContent
        container={document.body}
        align="start"
        collisionPadding={8}
        aria-label={t('Filtrar {column}', { column: label })}
        onClick={e => e.stopPropagation()}
        className="menores-filtro-panel"
      >
        {buscador && (
          <input
            type="search"
            name="buscar-valor"
            autoComplete="off"
            className="form-input hf-search"
            placeholder={t('Buscar…')}
            aria-label={t('Buscar en {column}', { column: label })}
            value={texto}
            onChange={e => setTexto(e.target.value)}
          />
        )}
        {multiple && <div className="hf-hint">{ocultable ? t('Marca uno o varios · ⊘ oculta') : t('Marca uno o varios')}</div>}
        {visibles.map(o => (
          <FilterOptionButton
            key={o.value || '__all__'}
            // En selección múltiple la opción '' no elige «Todos»: desmarca
            // lo marcado. Llamarla «Todos» al lado de casillas confundía.
            option={multiple && o.value === '' ? { ...o, label: t('Desmarcar todo') } : o}
            // «Desmarcar todo» no es una opción elegida: sin nada marcado se apaga en vez de salir resaltada.
            selected={o.value === '' ? !multiple && !active : elegidos.includes(o.value)}
            disabled={multiple && o.value === '' && !active}
            oculta={elegidos.includes(EXCLUIDO + o.value)}
            onOcultar={ocultable && multiple && o.value !== '' ? () => ocultar(o.value) : undefined}
            // «Desmarcar todo» no es una casilla sino el botón que lo quita: con
            // nada elegido saldría marcada y desmarcarla no haría nada.
            multiple={multiple && o.value !== ''}
            onClick={() => elegir(o.value)}
          />
        ))}
        {texto.trim() && visibles.every(o => o.value === '') && <div className="hf-hint hf-empty">{t('Sin coincidencias')}</div>}
      </PopoverContent>
    </Popover>
  )
}
