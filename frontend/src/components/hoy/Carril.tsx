import { useId, useRef } from 'react'
import { useWholeRows } from '../../hooks/useWholeRows'

// A Panel lane's frame: its title, a note on its right (and, if there is one, an action after it) and the body.
// The body doesn't scroll: within `alto` (how tall the whole lane may be, see useLaneRoom) it shows the rows
// (`data-row`) that fit whole and leaves the rest out (see useWholeRows), so a list never ends on half a row and the
// lane ends right under its last one. `pie` goes under the body; as a function it gets the `data-row` values of the
// rows left out, to say what's missing. Its pieces carry `data-foot`. `expandida`: everything is shown at its own
// height (the page scrolls instead). `notaViva`: the note is a status region, read when it changes («2 subiendo»).
// `filasMinimas`: the lane asks the page for room for at least that many whole rows (see useLaneRoom's laneFloor).
export function Carril({ titulo, nota, notaViva = false, tour, accion, pie, alto = null, expandida = false, filasMinimas, children }: {
  titulo: string; nota?: string; notaViva?: boolean; tour?: string; accion?: React.ReactNode
  pie?: React.ReactNode | ((clipped: string[]) => React.ReactNode); alto?: number | null; expandida?: boolean
  filasMinimas?: number
  children: React.ReactNode
}) {
  const id = useId()
  const carril = useRef<HTMLElement>(null)
  const cuerpo = useRef<HTMLDivElement>(null)
  const clipped = useWholeRows(carril, cuerpo, expandida ? null : alto)
  // A live note is always there, empty or not: a region that appears together with its text isn't announced.
  const notaEl = notaViva
    ? <span className="panel-carril-nota" role="status">{nota ?? ''}</span>
    : nota && <span className="panel-carril-nota">{nota}</span>
  const clases = ['upload-panel', 'panel-bloque', 'panel-carril', expandida && 'panel-carril-expandida']
  return (
    <section className={clases.filter(Boolean).join(' ')} aria-labelledby={id} data-tour={tour} data-min-rows={filasMinimas} ref={carril}>
      <div className="section-header">
        <h2 className="section-title" id={id}>{titulo}</h2>
        {accion ? <div className="panel-carril-fin">{notaEl}{accion}</div> : notaEl}
      </div>
      <div className="upload-panel-body panel-carril-cuerpo" ref={cuerpo}>{children}</div>
      {typeof pie === 'function' ? pie(clipped) : pie}
    </section>
  )
}
