import { createContext, useContext, useId, type ReactNode } from 'react'
import type { IntegrationTestResult } from '../../api/integrationTests'
import { testResultLabel, UPLOADS_FOLDER_NOT_SEEN } from '../../utils/integrationResult'
import { IconoAviso } from '../../components/Iconos'
import { desplazarAlContenedor } from '../../utils/desplazar'
import { t } from '../../i18n'

// Lo que el control de dentro tiene que llevar para quedar ligado a su etiqueta, su ayuda y su error.
export interface PropsDeControl {
  id: string
  'aria-describedby'?: string
  'aria-invalid'?: true
}

// How a field lays out. 'stacked' (the default everywhere else: setup wizard, modals) puts the label above the
// control; 'row' (Configuración's area pages) puts the label and its description on the left and the control on the
// right, with a hairline between rows, and stacks again on a narrow screen.
export type FieldLayout = 'stacked' | 'row'
export const FieldLayoutContext = createContext<FieldLayout>('stacked')

// A label's last word and its «?» never part: the button can't wrap onto a line of its own.
export function withInfo(label: ReactNode, info: ReactNode): ReactNode {
  if (!info) return label
  if (typeof label !== 'string') return <>{label}<span className="aj-pegado">{info}</span></>
  const cut = label.lastIndexOf(' ') + 1
  return <>{label.slice(0, cut)}<span className="aj-pegado">{label.slice(cut)}{info}</span></>
}

// Una etiqueta ligada a su control (clic en la etiqueta y lectores de pantalla), con la nota entre paréntesis,
// la ayuda debajo y el error en rojo. El control se pinta con una función para recibir su id y sus aria-*.
// `wide`: in a 'row' layout, a control that needs the whole width (a list, a long text) goes under its label.
export function Campo({ id, etiqueta, nota, info, ayuda, error, className, wide, children }: {
  // Un id fijo, para quien necesita enlazar al control (una prueba, un ancla); si no, se genera.
  id?: string
  etiqueta: ReactNode
  nota?: string
  info?: ReactNode
  ayuda?: ReactNode
  error?: string | null
  className?: string
  wide?: boolean
  children: (control: PropsDeControl) => ReactNode
}) {
  const layout = useContext(FieldLayoutContext)
  const automatico = useId()
  const base = id ?? automatico
  const idAyuda = ayuda ? `${base}-ayuda` : undefined
  const idError = error ? `${base}-error` : undefined
  const idNote = nota && layout === 'row' ? `${base}-nota` : undefined
  const describedby = [idError, idNote, idAyuda].filter(Boolean).join(' ') || undefined
  const control = children({ id: base, 'aria-describedby': describedby, 'aria-invalid': error ? true : undefined })
  const errorNode = error && <span id={idError} className="form-error aj-campo__error" role="alert">{error}</span>
  const hintNode = ayuda && <span id={idAyuda} className="form-hint">{ayuda}</span>
  if (layout === 'row') {
    return (
      <div className={`form-group aj-campo aj-campo--fila${wide ? ' aj-campo--ancho' : ''}${className ? ` ${className}` : ''}`}>
        <div className="aj-campo__texto">
          <label className="form-label aj-campo__etiqueta" htmlFor={base}>{withInfo(etiqueta, info)}</label>
          {nota && <span id={idNote} className="form-hint aj-campo__nota">{nota}</span>}
          {hintNode}
        </div>
        <div className="aj-campo__control">
          {control}
          {errorNode}
        </div>
      </div>
    )
  }
  return (
    <div className={`form-group aj-campo${className ? ` ${className}` : ''}`}>
      <label className="form-label aj-campo__etiqueta" htmlFor={base}>
        {etiqueta}
        {nota && <>{' '}<span className="form-hint">({nota})</span></>}
        {info}
      </label>
      {control}
      {errorNode}
      {hintNode}
    </div>
  )
}

// A yes/no setting: the label (with its «?») on the left and the switch on the right. It is a checkbox with
// role="switch", so the keyboard and screen readers treat it as a switch. `ayuda` is the short grey line under the
// label in a 'row' layout.
export function Interruptor({ etiqueta, info, ayuda, marcado, onCambio, className }: {
  etiqueta: ReactNode
  info?: ReactNode
  ayuda?: ReactNode
  marcado: boolean
  onCambio: (marcado: boolean) => void
  className?: string
}) {
  const layout = useContext(FieldLayoutContext)
  const id = useId()
  const toggle = (
    <input
      id={id}
      type="checkbox"
      role="switch"
      className="aj-interruptor__control"
      checked={marcado}
      aria-describedby={ayuda ? `${id}-ayuda` : undefined}
      onChange={e => onCambio(e.target.checked)}
    />
  )
  if (layout === 'row') {
    return (
      <div className={`form-group aj-campo aj-campo--fila aj-interruptor--fila${className ? ` ${className}` : ''}`}>
        <div className="aj-campo__texto">
          <label className="form-label aj-campo__etiqueta" htmlFor={id}>{withInfo(etiqueta, info)}</label>
          {ayuda && <span id={`${id}-ayuda`} className="form-hint">{ayuda}</span>}
        </div>
        <div className="aj-campo__control">{toggle}</div>
      </div>
    )
  }
  return (
    <div className={`form-group aj-interruptor${className ? ` ${className}` : ''}`}>
      <label className="form-label aj-interruptor__etiqueta" htmlFor={id}>{withInfo(etiqueta, info)}</label>
      {toggle}
      {ayuda && <span id={`${id}-ayuda`} className="form-hint">{ayuda}</span>}
    </div>
  )
}

// Una clave o un secreto guardado: dice si hay uno sin enseñarlo (la parte enmascarada que da el servidor basta para reconocerlo).
// `opcional`: a key nothing needs (another tracker's) shows its absence in a neutral tone, not as an error.
// A secret's state in the same words as the overview and the side list: «Configurada» or «Sin clave» for a key (the
// default), «Configurado» or «Sin configurar» for anything else (a webhook, a bot token). Red only when it is missing
// and something needs it (`opcional` false: the TMDb key blocks an upload, and so does eMuwarez's while no other tracker has one); an optional one is neutral.
export function EstadoSecreto({ configurado, enmascarado, genero = 'f', optional = false }: {
  configurado: boolean | undefined
  enmascarado?: string | null
  genero?: 'f' | 'm'
  optional?: boolean
}) {
  const si = genero === 'f' ? t('Configurada') : t('Configurado')
  const no = genero === 'f' ? t('Sin clave') : t('Sin configurar')
  const tone = configurado ? 'ok' : optional ? 'neutro' : 'falta'
  return (
    <span className="aj-estado-secreto">
      <span className={`aj-estado aj-estado--${tone}`}>
        {tone !== 'neutro' && <span className="aj-estado__punto" aria-hidden />}
        {configurado ? si : no}
      </span>
      {configurado && enmascarado && <code className="aj-code-mascara">{enmascarado}</code>}
    </span>
  )
}

// Asks for a saved tracker key to be removed on the next save, or takes that back.
export function QuitarClave({ quitar, onCambio }: { quitar: boolean; onCambio: (quitar: boolean) => void }) {
  return (
    <button type="button" className="btn btn-secondary btn-sm aj-self-start" onClick={() => onCambio(!quitar)}>
      {quitar ? t('No quitarla') : t('Quitar la clave')}
    </button>
  )
}

// A state pill: a word and its tone, with a dot unless it is neutral. The overview, the side list and an area's header
// say the same thing with it.
export type StatusTone = 'ok' | 'falta' | 'aviso' | 'neutro'
export function Pill({ tone, text, id }: { tone: StatusTone; text: string; id?: string }) {
  return (
    <span id={id} className={`aj-estado aj-estado--${tone}`}>
      {tone !== 'neutro' && <span className="aj-estado__punto" aria-hidden />}
      {text}
    </span>
  )
}

// El resultado de un «Probar conexión»: texto de siempre (con su icono) y un color por tono, no solo por color.
export function ResultadoPrueba({ resultado }: { resultado: IntegrationTestResult | null }) {
  if (!resultado) return null
  const tono = resultado.status === 'not_configured' || resultado.status === UPLOADS_FOLDER_NOT_SEEN ? 'aviso' : resultado.ok ? 'ok' : 'error'
  const texto = testResultLabel(resultado)
  // El aviso lleva el icono del sistema en vez del glifo ⚠, que se pinta con el grosor de la fuente.
  return (
    <span role="status" className={`aj-resultado aj-resultado--${tono}`}>
      {texto.startsWith('⚠ ') ? <><IconoAviso /> {texto.slice(2)}</> : texto}
    </span>
  )
}

// Tras un intento de guardar con errores, el foco va al primer campo inválido de `raiz` (cuando React ya lo ha marcado).
export function enfocarPrimerError(raiz: string) {
  requestAnimationFrame(() => {
    const campo = document.querySelector<HTMLElement>(`${raiz} [aria-invalid="true"]`)
    campo?.focus()
    desplazarAlContenedor(campo, { block: 'center', behavior: 'auto' })
  })
}
