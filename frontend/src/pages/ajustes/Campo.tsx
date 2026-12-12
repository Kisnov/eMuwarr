import { createContext, useContext, useId, type ReactNode } from 'react'
import type { IntegrationTestResult } from '../../api/integrationTests'
import { testResultLabel } from '../../utils/integrationResult'
import { IconoAviso } from '../../components/Iconos'
import { desplazarAlContenedor } from '../../utils/desplazar'
import { t } from '../../i18n'

// Lo que el control de dentro tiene que llevar para quedar ligado a su etiqueta, su ayuda y su error.
export interface PropsDeControl {
  id: string
  'aria-describedby'?: string
  'aria-invalid'?: true
}

// How a field lays out. 'apilado' (the default everywhere else: setup wizard, modals) puts the label above the
// control; 'fila' (Configuración's area pages) puts the label and its description on the left and the control on the
// right, with a hairline between rows, and stacks again on a narrow screen.
export type DisposicionCampo = 'apilado' | 'fila'
export const DisposicionCampoContext = createContext<DisposicionCampo>('apilado')

// A label's last word and its «?» never part: the button can't wrap onto a line of its own.
export function conInfo(etiqueta: ReactNode, info: ReactNode): ReactNode {
  if (!info) return etiqueta
  if (typeof etiqueta !== 'string') return <>{etiqueta}<span className="aj-pegado">{info}</span></>
  const corte = etiqueta.lastIndexOf(' ') + 1
  return <>{etiqueta.slice(0, corte)}<span className="aj-pegado">{etiqueta.slice(corte)}{info}</span></>
}

// Una etiqueta ligada a su control (clic en la etiqueta y lectores de pantalla), con la nota entre paréntesis,
// la ayuda debajo y el error en rojo. El control se pinta con una función para recibir su id y sus aria-*.
// `ancho`: in a 'fila' layout, a control that needs the whole width (a list, a long text) goes under its label.
export function Campo({ id, etiqueta, nota, info, ayuda, error, className, ancho, children }: {
  // Un id fijo, para quien necesita enlazar al control (una prueba, un ancla); si no, se genera.
  id?: string
  etiqueta: ReactNode
  nota?: string
  info?: ReactNode
  ayuda?: ReactNode
  error?: string | null
  className?: string
  ancho?: boolean
  children: (control: PropsDeControl) => ReactNode
}) {
  const disposicion = useContext(DisposicionCampoContext)
  const automatico = useId()
  const base = id ?? automatico
  const idAyuda = ayuda ? `${base}-ayuda` : undefined
  const idError = error ? `${base}-error` : undefined
  const idNota = nota && disposicion === 'fila' ? `${base}-nota` : undefined
  const describedby = [idError, idNota, idAyuda].filter(Boolean).join(' ') || undefined
  const control = children({ id: base, 'aria-describedby': describedby, 'aria-invalid': error ? true : undefined })
  const errorNodo = error && <span id={idError} className="form-error aj-campo__error" role="alert">{error}</span>
  const ayudaNodo = ayuda && <span id={idAyuda} className="form-hint">{ayuda}</span>
  if (disposicion === 'fila') {
    return (
      <div className={`form-group aj-campo aj-campo--fila${ancho ? ' aj-campo--ancho' : ''}${className ? ` ${className}` : ''}`}>
        <div className="aj-campo__texto">
          <label className="form-label aj-campo__etiqueta" htmlFor={base}>{conInfo(etiqueta, info)}</label>
          {nota && <span id={idNota} className="form-hint aj-campo__nota">{nota}</span>}
          {ayudaNodo}
        </div>
        <div className="aj-campo__control">
          {control}
          {errorNodo}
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
      {errorNodo}
      {ayudaNodo}
    </div>
  )
}

// Un ajuste de sí o no: la etiqueta (con su «?») a la izquierda y el interruptor a la derecha. Es un checkbox con
// role="switch", así que el teclado y los lectores de pantalla lo tratan como un interruptor. `ayuda` is the short
// grey line under the label in a 'fila' layout.
export function Interruptor({ etiqueta, info, ayuda, marcado, onCambio, className }: {
  etiqueta: ReactNode
  info?: ReactNode
  ayuda?: ReactNode
  marcado: boolean
  onCambio: (marcado: boolean) => void
  className?: string
}) {
  const disposicion = useContext(DisposicionCampoContext)
  const id = useId()
  const interruptor = (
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
  if (disposicion === 'fila') {
    return (
      <div className={`form-group aj-campo aj-campo--fila aj-interruptor--fila${className ? ` ${className}` : ''}`}>
        <div className="aj-campo__texto">
          <label className="form-label aj-campo__etiqueta" htmlFor={id}>{conInfo(etiqueta, info)}</label>
          {ayuda && <span id={`${id}-ayuda`} className="form-hint">{ayuda}</span>}
        </div>
        <div className="aj-campo__control">{interruptor}</div>
      </div>
    )
  }
  return (
    <div className={`form-group aj-interruptor${className ? ` ${className}` : ''}`}>
      <label className="form-label aj-interruptor__etiqueta" htmlFor={id}>{conInfo(etiqueta, info)}</label>
      {interruptor}
      {ayuda && <span id={`${id}-ayuda`} className="form-hint">{ayuda}</span>}
    </div>
  )
}

// Una clave o un secreto guardado: dice si hay uno sin enseñarlo (la parte enmascarada que da el servidor basta para reconocerlo).
// `opcional`: a key nothing needs (another tracker's) shows its absence in a neutral tone, not as an error.
// A secret's state in the same words as the overview and the side list: «Configurada» or «Sin clave» for a key (the
// default), «Configurado» or «Sin configurar» for anything else (a webhook, a bot token). Red only when it is missing
// and something needs it (`opcional` false: the eMuwarez and TMDb keys block an upload); an optional one is neutral.
export function EstadoSecreto({ configurado, enmascarado, genero = 'f', opcional = false }: {
  configurado: boolean | undefined
  enmascarado?: string | null
  genero?: 'f' | 'm'
  opcional?: boolean
}) {
  const si = genero === 'f' ? t('Configurada') : t('Configurado')
  const no = genero === 'f' ? t('Sin clave') : t('Sin configurar')
  const tono = configurado ? 'ok' : opcional ? 'neutro' : 'falta'
  return (
    <span className="aj-estado-secreto">
      <span className={`aj-estado aj-estado--${tono}`}>
        {tono !== 'neutro' && <span className="aj-estado__punto" aria-hidden />}
        {configurado ? si : no}
      </span>
      {configurado && enmascarado && <code className="aj-code-mascara">{enmascarado}</code>}
    </span>
  )
}

// A state pill: a word and its tone, with a dot unless it is neutral. The overview, the side list and an area's header
// say the same thing with it.
export type TonoEstado = 'ok' | 'falta' | 'aviso' | 'neutro'
export function Pastilla({ tono, texto, id }: { tono: TonoEstado; texto: string; id?: string }) {
  return (
    <span id={id} className={`aj-estado aj-estado--${tono}`}>
      {tono !== 'neutro' && <span className="aj-estado__punto" aria-hidden />}
      {texto}
    </span>
  )
}

// El resultado de un «Probar conexión»: texto de siempre (con su icono) y un color por tono, no solo por color.
export function ResultadoPrueba({ resultado }: { resultado: IntegrationTestResult | null }) {
  if (!resultado) return null
  const tono = resultado.ok ? 'ok' : resultado.status === 'not_configured' ? 'aviso' : 'error'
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
