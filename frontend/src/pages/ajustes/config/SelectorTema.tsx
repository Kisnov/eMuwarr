import { useId, useMemo, type CSSProperties, type ReactNode } from 'react'
import { THEMES, DEFAULT_THEME, type Theme } from '../../../utils/theme'
import { conInfo } from '../Campo'
import { t } from '../../../i18n'

// The tokens a preview paints with: the page, a panel and its edge, the accent and two lines of text.
const TOKENS = ['--bg-base', '--hud-fill', '--hud-line', '--hud-cyan', '--text-primary', '--text-muted'] as const

// Every theme's own values of those tokens, read from the stylesheets themselves (`:root` and `:root:has(.hud-app)`
// for the default, `:root[data-theme="<id>"]` for the rest): a preview shows the real theme without a single colour
// written here, and a theme edited in themes.css shows up as it is.
export function leerTemas(): Record<Theme, Record<string, string>> {
  const base: Record<string, string> = {}
  const propios: Partial<Record<Theme, Record<string, string>>> = {}
  for (const hoja of Array.from(document.styleSheets)) {
    let reglas: CSSRuleList
    try { reglas = hoja.cssRules } catch { continue }
    for (const regla of Array.from(reglas)) {
      if (!(regla instanceof CSSStyleRule)) continue
      const sel = regla.selectorText
      const tema = /^:root\[data-theme="([\w-]+)"\]$/.exec(sel)?.[1] as Theme | undefined
      const destino = sel === ':root' || sel === ':root:has(.hud-app)' ? base
        : tema && (THEMES as readonly string[]).includes(tema) ? (propios[tema] ??= {}) : null
      if (!destino) continue
      for (const token of TOKENS) {
        const valor = regla.style.getPropertyValue(token).trim()
        if (valor && !valor.startsWith('var(')) destino[token] = valor
      }
    }
  }
  return Object.fromEntries(THEMES.map(id => [id, { ...base, ...(id === DEFAULT_THEME ? {} : propios[id]) }])) as Record<Theme, Record<string, string>>
}

// The theme as a row of small previews instead of a drop-down: a radio group, so the arrow keys move between them
// and the choice applies at once, like the drop-down did.
export function SelectorTema({ tema, onElegir, nombre, info }: {
  tema: Theme
  onElegir: (id: Theme) => void
  nombre: (id: Theme) => string
  info?: ReactNode
}) {
  const id = useId()
  const valores = useMemo(leerTemas, [])
  return (
    <div className="form-group aj-campo aj-campo--fila">
      <div className="aj-campo__texto">
        <span className="form-label aj-campo__etiqueta" id={`${id}-etiqueta`}>{conInfo(t('Tema'), info)}</span>
        <span className="form-hint">{t('Se aplica al momento.')}</span>
      </div>
      <div className="aj-campo__control">
        <div className="aj-temas" role="radiogroup" aria-labelledby={`${id}-etiqueta`}>
          {THEMES.map(tm => {
            const v = valores[tm]
            const estilo = Object.fromEntries(TOKENS.filter(k => v[k]).map(k => [`--muestra${k.slice(1)}`, v[k]])) as CSSProperties
            return (
              <label key={tm} className={`aj-tema${tm === tema ? ' aj-tema--elegido' : ''}`}>
                <input type="radio" name={`${id}-tema`} className="aj-tema__radio" value={tm} checked={tm === tema}
                  onChange={() => onElegir(tm)} />
                <span className="aj-tema__muestra" style={estilo} aria-hidden>
                  <span className="aj-tema__panel">
                    <span className="aj-tema__linea" />
                    <span className="aj-tema__linea aj-tema__linea--corta" />
                  </span>
                  <span className="aj-tema__acento" />
                </span>
                <span className="aj-tema__nombre">{nombre(tm)}</span>
              </label>
            )
          })}
        </div>
      </div>
    </div>
  )
}
