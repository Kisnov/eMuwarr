import { useId, useRef } from 'react'
import { useWholeRows } from '../../hooks/useWholeRows'

// A Panel lane's frame: its title, a note on its right (and, if there is one, an action after it) and the body.
// The body doesn't scroll: within `alto` (how tall the whole lane may be, see useLaneRoom) it shows the rows
// (`data-row`) that fit whole and leaves the rest out (see useWholeRows), so a list never ends on half a row and the
// lane ends right under its last one. `pie` goes under the body; as a function it gets the `data-row` values of the
// rows left out, to say what's missing. Its pieces carry `data-foot`. `expanded`: everything is shown at its own
// height (the page scrolls instead). `liveNote`: the note is a status region, read when it changes («2 subiendo»).
// `minRows`: the lane asks the page for room for at least that many whole rows (see useLaneRoom's laneFloor).
export function Carril({ titulo, nota, liveNote = false, tour, accion, pie, alto = null, expanded = false, minRows, children }: {
  titulo: string; nota?: string; liveNote?: boolean; tour?: string; accion?: React.ReactNode
  pie?: React.ReactNode | ((clipped: string[]) => React.ReactNode); alto?: number | null; expanded?: boolean
  minRows?: number
  children: React.ReactNode
}) {
  const id = useId()
  const carril = useRef<HTMLElement>(null)
  const cuerpo = useRef<HTMLDivElement>(null)
  const clipped = useWholeRows(carril, cuerpo, expanded ? null : alto, expanded)
  // A live note is always there, empty or not: a region that appears together with its text isn't announced.
  const notaEl = liveNote
    ? <span className="panel-carril-nota" role="status">{nota ?? ''}</span>
    : nota && <span className="panel-carril-nota">{nota}</span>
  const clases = ['upload-panel', 'panel-bloque', 'panel-carril', expanded && 'panel-carril-expandida']
  return (
    <section className={clases.filter(Boolean).join(' ')} aria-labelledby={id} data-tour={tour} data-min-rows={minRows} ref={carril}>
      <div className="section-header">
        <h2 className="section-title" id={id}>{titulo}</h2>
        {accion ? <div className="panel-carril-fin">{notaEl}{accion}</div> : notaEl}
      </div>
      <div className="upload-panel-body panel-carril-cuerpo" ref={cuerpo}>{children}</div>
      {typeof pie === 'function' ? pie(clipped) : pie}
    </section>
  )
}
