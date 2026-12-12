import { useId, type ReactNode } from 'react'
import { THEMES, type Theme } from '../../../utils/theme'
import { withInfo } from '../Campo'
import { t } from '../../../i18n'

// The theme as a row of small previews instead of a drop-down: a radio group, so the arrow keys move between them
// and the choice applies at once, like the drop-down did. Each preview paints with its theme's own tokens through
// data-theme-preview (themes.css): the real theme, without a colour written here.
export function ThemePicker({ theme, onChoose, label, info }: {
  theme: Theme
  onChoose: (id: Theme) => void
  label: (id: Theme) => string
  info?: ReactNode
}) {
  const id = useId()
  return (
    <div className="form-group aj-campo aj-campo--fila">
      <div className="aj-campo__texto">
        <span className="form-label aj-campo__etiqueta" id={`${id}-etiqueta`}>{withInfo(t('Tema'), info)}</span>
        <span className="form-hint">{t('Se aplica al momento.')}</span>
      </div>
      <div className="aj-campo__control">
        <div className="aj-temas" role="radiogroup" aria-labelledby={`${id}-etiqueta`}>
          {THEMES.map(tm => (
              <label key={tm} className={`aj-tema${tm === theme ? ' aj-tema--elegido' : ''}`}>
                <input type="radio" name={`${id}-tema`} className="aj-tema__radio" value={tm} checked={tm === theme}
                  onChange={() => onChoose(tm)} />
                <span className="aj-tema__muestra" aria-hidden>
                  <span className="aj-tema__lienzo" data-theme-preview={tm}>
                    <span className="aj-tema__panel">
                      <span className="aj-tema__linea" />
                      <span className="aj-tema__linea aj-tema__linea--corta" />
                    </span>
                    <span className="aj-tema__acento" />
                  </span>
                </span>
                <span className="aj-tema__nombre">{label(tm)}</span>
              </label>
          ))}
        </div>
      </div>
    </div>
  )
}
