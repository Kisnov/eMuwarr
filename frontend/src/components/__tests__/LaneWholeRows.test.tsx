// @vitest-environment jsdom
/**
 * A Panel lane never ends on half a row nor leaves a gap under its last one: within the room it is given (`alto`, the
 * whole lane), the rows that don't fit whole are left out (`data-clipped`, `display: none`) and the footer is told
 * which, so it can offer «Ver todas». jsdom has no layout, so the sizes are stubbed: a lane is 1000 px and its body
 * 900 (100 px of header and footer around it), and each row says where it sits (`data-top`, `data-h`; 60 px rows, one
 * under the other, when it doesn't).
 */
// @ts-expect-error -- the app's tsconfig has no Node types; vitest runs in Node and has this module.
import { readFileSync } from 'node:fs'
import { act, useState } from 'react'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import type { DashboardRecommendationItem } from '../../api/dashboard'
import { laneFloor } from '../../hooks/useLaneRoom'
import { Carril } from '../hoy/Carril'
import { CarrilEnCurso } from '../hoy/CarrilEnCurso'
import { CarrilListo, type SeleccionCarril } from '../hoy/CarrilListo'
import type { UploadJob } from '../../types/api'
import { boton, desmontar, montar, pulsar } from './dom'

const CROMO = 100
// Focusing a row's title opens its tooltip, which measures the text with a Range: jsdom has none to give.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList
const props = ['offsetTop', 'offsetHeight'] as const
const antes = props.map(p => Object.getOwnPropertyDescriptor(HTMLElement.prototype, p))
const antesRect = Element.prototype.getBoundingClientRect
// Where the body starts in the lane (its header) when a lane doesn't say (`data-head`).
const CABECERA = 70

// A lane marked `data-viva` is laid out from its rows, like a browser does: a row left out (`data-clipped`) takes no
// room, the body is as tall as the rows on view, and the lane is its header, body and footer. Sizes may be fractional
// (a UI size of 150 %); offsets round them one by one, as browsers do.
const numero = (el: Element, attr: string) => (el.hasAttribute(attr) ? Number(el.getAttribute(attr)) : null)
const viva = (el: Element) => el.closest('.panel-carril')?.hasAttribute('data-viva') ?? false
function alto(el: HTMLElement): number {
  if (viva(el)) {
    const lane = el.closest<HTMLElement>('.panel-carril')!
    const cuerpo = lane.querySelector<HTMLElement>('.panel-carril-cuerpo')!
    const filas = () => [...cuerpo.querySelectorAll<HTMLElement>('[data-row]')].filter(r => !r.hasAttribute('data-clipped'))
    const deCuerpo = () => filas().reduce((sum, r) => sum + Number(r.dataset.h), 0)
    const pie = () => [...lane.querySelectorAll<HTMLElement>(':scope > [data-foot]')].length * 30
    if (el === lane) return Number(lane.dataset.head) + deCuerpo() + pie()
    if (el === cuerpo) return deCuerpo()
    if (el.hasAttribute('data-foot')) return 30
    if (el.hasAttribute('data-row')) return el.hasAttribute('data-clipped') ? 0 : Number(el.dataset.h)
    return 0
  }
  if (el.classList.contains('panel-carril')) return 1000
  if (el.classList.contains('panel-carril-cuerpo')) return 1000 - CROMO
  if (el.hasAttribute('data-foot')) return 30
  return numero(el, 'data-h') ?? (el.hasAttribute('data-row') ? 60 : 0)
}
function arriba(el: HTMLElement): number {
  if (viva(el) && el.hasAttribute('data-row')) {
    let top = 0
    for (const r of el.parentElement!.querySelectorAll<HTMLElement>('[data-row]')) {
      if (r === el) break
      if (!r.hasAttribute('data-clipped')) top += Number(r.dataset.h)
    }
    return top
  }
  return numero(el, 'data-top') ?? (el.hasAttribute('data-row') ? [...el.parentElement!.children].indexOf(el) * 60 : 0)
}

beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, 'offsetTop', {
    configurable: true,
    get() { return Math.round(arriba(this as HTMLElement)) },
  })
  Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
    configurable: true,
    get() { return Math.round(alto(this as HTMLElement)) },
  })
  // Rects keep the fractions: the body starts under the lane's header, each row where it sits in the body.
  Element.prototype.getBoundingClientRect = function (this: Element) {
    const el = this as HTMLElement
    const head = viva(el) ? Number(el.closest<HTMLElement>('.panel-carril')!.dataset.head) : CABECERA
    const top = el.classList.contains('panel-carril-cuerpo') ? head : el.hasAttribute('data-row') ? head + arriba(el) : 0
    const height = alto(el)
    return { top, bottom: top + height, height, left: 0, right: 0, width: 0, x: 0, y: top, toJSON: () => ({}) } as DOMRect
  }
})
afterAll(() => {
  props.forEach((p, i) => { if (antes[i]) Object.defineProperty(HTMLElement.prototype, p, antes[i]!) })
  Element.prototype.getBoundingClientRect = antesRect
})

// Rows of 60 px, one under the other; `tipos` are their `data-row` values. `alto`: the whole lane's room.
function Lista({ tipos, alto, expanded = false, visto, conPie = true }: {
  tipos: string[]; alto: number | null; expanded?: boolean; visto: (c: string[]) => void; conPie?: boolean
}) {
  return (
    <Carril titulo="Lista" alto={alto} expanded={expanded} pie={c => {
      visto(c)
      return conPie || c.length ? <p className="pie" data-foot>{c.length}</p> : null
    }}>
      {tipos.map((tipo, i) => <div key={i} data-row={tipo} data-top={i * 60} data-h={tipo === 'heading' ? 30 : 60}>{tipo}</div>)}
    </Carril>
  )
}

const ocultas = () => [...document.querySelectorAll('[data-row]')].map(el => el.hasAttribute('data-clipped'))
// The lane's room for rows of 200 px: the header and footer, a pixel kept aside for rounding, and the rows.
const PARA_200 = CROMO + 1 + 200

describe('Carril: filas enteras', () => {
  afterEach(desmontar)

  it('deja fuera la fila que no cabe entera y las de detrás, y se lo dice al pie', async () => {
    let visto: string[] = []
    await montar(<Lista tipos={['fila', 'fila', 'fila', 'fila', 'fila']} alto={PARA_200} visto={c => { visto = c }} />)
    // 0-60, 60-120, 120-180 fit in 200; 180-240 doesn't.
    expect(ocultas()).toEqual([false, false, false, true, true])
    expect(visto).toEqual(['fila', 'fila'])
    expect(document.querySelector('.pie')!.textContent).toBe('2')
  })

  it('sin pie a la vista, guarda sitio para el que saldrá al dejar filas fuera', async () => {
    await montar(<Lista tipos={['fila', 'fila', 'fila', 'fila', 'fila']} alto={PARA_200} conPie={false} visto={() => {}} />)
    // 40 px kept for the footer: 200 - 40 = 160 leaves room for two rows.
    expect(ocultas()).toEqual([false, false, true, true, true])
  })

  it('si caben todas no deja nada fuera', async () => {
    let visto: string[] = ['x']
    await montar(<Lista tipos={['fila', 'fila', 'fila']} alto={PARA_200} visto={c => { visto = c }} />)
    expect(ocultas()).toEqual([false, false, false])
    expect(visto).toEqual([])
  })

  it('un título que se quedaría sin ninguna de sus filas se va con ellas', async () => {
    let visto: string[] = []
    // fila 0-60, fila 60-120, heading 120-150, fila 180-240 (doesn't fit).
    await montar(<Lista tipos={['fila', 'fila', 'heading', 'fila']} alto={PARA_200} visto={c => { visto = c }} />)
    expect(ocultas()).toEqual([false, false, true, true])
    expect(visto).toEqual(['heading', 'fila'])
  })

  it('desplegado no deja nada fuera', async () => {
    await montar(<Lista tipos={['fila', 'fila', 'fila', 'fila', 'fila']} alto={PARA_200} expanded visto={() => {}} />)
    expect(ocultas()).toEqual([false, false, false, false, false])
    expect(document.querySelector('.panel-carril-expandida')).not.toBeNull()
  })

  it('sin medir aún (alto null) no deja nada fuera', async () => {
    await montar(<Lista tipos={['fila', 'fila', 'fila', 'fila', 'fila']} alto={null} visto={() => {}} />)
    expect(ocultas()).toEqual([false, false, false, false, false])
  })
})

const rec = (n: number): DashboardRecommendationItem => ({
  id: n, rec_group: 1, item_type: 'movie', title: `P${n}`, content_name: `Película ${n}`, year: null, poster_url: null,
  local_status: null, season_number: null, episode_number: null, size_bytes: null, resolution: null, source: null,
  instance_type: null, instance_id: null, tmdb_id: null, title_slug: null, missing_count: null,
  rec_request_id: 100 + n, rec_points: 1000 - n,
})

describe('«Listo para subir»: Ver todas / Ver menos', () => {
  afterEach(desmontar)
  const nada = () => {}
  const filas = () => [...document.querySelectorAll('li.panel-item')]

  it('«Ver todas» lleva el foco a la primera petición que no se veía; «Ver menos» lo deja en el mismo botón', async () => {
    const peticiones = [1, 2, 3, 4, 5].map(rec)
    await montar(
      <CarrilListo recomendaciones={{ peticiones, unicos: [], faltantes: [], mejoras: [] }} alto={PARA_200}
        onSubir={nada} onVerPeticion={nada} onVerFicha={nada} />,
    )
    // Some of five fit (with room kept for the footer the first time; jsdom has no ResizeObserver to measure again).
    const primeraFuera = filas().findIndex(f => f.hasAttribute('data-clipped'))
    expect(primeraFuera).toBeGreaterThan(0)
    const ver = boton('Ver todas (5)')!
    ver.focus()
    await pulsar(ver)
    expect(filas().some(f => f.hasAttribute('data-clipped'))).toBe(false)
    expect(document.activeElement).toBe(filas()[primeraFuera].querySelector('a.panel-item-titulo'))

    // Folding back: the same button, still in the page and still focused, so the focus doesn't fall to the page's top.
    const menos = boton('Ver menos')!
    expect(menos).toBe(ver)
    menos.focus()
    await pulsar(menos)
    await act(async () => {})
    expect(menos.isConnected).toBe(true)
    expect(document.activeElement).toBe(menos)
    expect(menos.textContent).toBe('Ver todas (5)')
    // Measured again with its footer on view (30 px): three of five.
    expect(filas().map(f => f.hasAttribute('data-clipped'))).toEqual([false, false, false, true, true])
  })

  it('the other ideas are one link to Ideas in the footer, with how many of each kind, and never a clipped row', async () => {
    const onVerIdeas = vi.fn()
    await montar(
      <CarrilListo recomendaciones={{ peticiones: [rec(1)], unicos: [rec(10), rec(11)], faltantes: [rec(12)], mejoras: [] }} alto={PARA_200 - 60}
        onSubir={nada} onVerPeticion={nada} onVerFicha={nada} onVerIdeas={onVerIdeas} />,
    )
    const enlace = document.querySelector<HTMLElement>('.panel-pie .panel-ideas')!
    expect([...enlace.querySelectorAll('.panel-ideas-cuenta')].map(e => e.textContent)).toEqual(['2 únicos', '1 faltante'])
    expect(document.querySelector('[data-row="mas"]')).toBeNull()
    expect(boton('Ver otras ideas')).toBeFalsy()
    // Always on view, so a footer for good: the rows' room never counts on it leaving with the clipped rows.
    expect(enlace.closest<HTMLElement>('[data-foot]')!.dataset.foot).toBe('')
    await pulsar(enlace)
    expect(onVerIdeas).toHaveBeenCalledTimes(1)
  })

  it('«Ver menos» gone once every row fits: its focus goes to the last row on view, not to the page', async () => {
    let poner: (alto: number) => void = () => {}
    function Ancho() {
      const [alto, setAlto] = useState(PARA_200)
      poner = setAlto
      return (
        <CarrilListo recomendaciones={{ peticiones: [1, 2, 3, 4, 5].map(rec), unicos: [], faltantes: [], mejoras: [] }} alto={alto}
          onSubir={nada} onVerPeticion={nada} onVerFicha={nada} />
      )
    }
    await montar(<Ancho />)
    await pulsar(boton('Ver todas (5)'))
    // The window grows until all five fit; then «Ver menos».
    await act(async () => { poner(1000) })
    const menos = boton('Ver menos')!
    menos.focus()
    await pulsar(menos)
    await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(boton('Ver menos')).toBeUndefined()
    expect(document.activeElement).toBe(filas()[4].querySelector('a.panel-item-titulo'))
  })

  it('mientras se selecciona enseña todas, para poder marcar cualquiera, sin «Ver todas» y con la barra del lote', async () => {
    const peticiones = [1, 2, 3, 4, 5].map(rec)
    await montar(
      <CarrilListo recomendaciones={{ peticiones, unicos: [], faltantes: [], mejoras: [] }} alto={PARA_200}
        onSubir={nada} onVerPeticion={nada} onVerFicha={nada}
        seleccion={{ activa: true, onAlternarModo: nada, tiene: () => false, alternar: nada, lleno: false, total: 0, onSubir: nada, onLimpiar: nada }} />,
    )
    expect(document.querySelectorAll('li.panel-item input[type="checkbox"]')).toHaveLength(5)
    expect(filas().some(f => f.hasAttribute('data-clipped'))).toBe(false)
    expect(boton('Ver todas (5)')).toBeUndefined()
    expect(document.querySelector('.lote-barra-carril')).not.toBeNull()
  })
})

describe('laneFloor: the room a lane asks for its first rows', () => {
  afterEach(() => { document.body.innerHTML = '' })
  // A lane of 1000 px whose body is 900, with rows of 60 px from the top; `pie`: a 30 px footer on view.
  const carril = (filas: number, { pie = true, fuera = 0, minimas = 3 } = {}) => {
    document.body.innerHTML = `<section class="panel-carril" data-min-rows="${minimas}"><div class="section-header"></div>
      <div class="panel-carril-cuerpo">${Array.from({ length: filas }, (_, i) =>
        `<div data-row="fila" data-top="${i * 60}" data-h="60"${i >= filas - fuera ? ' data-clipped' : ''}></div>`).join('')}</div>
      ${pie ? '<p data-foot></p>' : ''}</section>`
    return document.querySelector<HTMLElement>('.panel-carril')!
  }

  it('the header, its first three rows whole, the footer and a pixel for rounding', () => {
    // Header: 1000 - 900 - 30 = 70; three rows end at 180; footer 30.
    expect(laneFloor(carril(5))).toBe(70 + 180 + 30 + 1)
  })

  it('the same with rows already left out: they are put back for the measure, and left out again', () => {
    const lane = carril(5, { fuera: 3 })
    expect(laneFloor(lane)).toBe(70 + 180 + 30 + 1)
    expect([...lane.querySelectorAll('[data-row]')].map(el => el.hasAttribute('data-clipped'))).toEqual([false, false, true, true, true])
  })

  it('with fractional rows (a UI size of 150 %), the same whether the third row is on view or left out', () => {
    // Rows of 80.667 px under a header of 46.333: offsets round each one, and the third row's place depends on what is
    // on view. Measured in one unit and with the row back on view, the floor can't move with the clipping.
    const lane = (fuera: number) => {
      document.body.innerHTML = `<section class="panel-carril" data-viva data-head="46.333" data-min-rows="3"><div class="section-header"></div>
        <div class="panel-carril-cuerpo">${Array.from({ length: 6 }, (_, i) =>
          `<div data-row="fila" data-h="80.667"${i >= 6 - fuera ? ' data-clipped' : ''}></div>`).join('')}</div>
        <p data-foot></p></section>`
      return laneFloor(document.querySelector<HTMLElement>('.panel-carril')!)
    }
    const conTres = lane(3)
    expect(conTres).toBe(Math.ceil(46.333 + 3 * 80.667 + 30) + 1)
    expect(lane(4)).toBe(conTres)
    expect(lane(5)).toBe(conTres)
  })

  it('more rows than it asks for and no footer yet: room for the footer that will appear', () => {
    expect(laneFloor(carril(5, { pie: false }))).toBe(100 + 180 + 40 + 1)
  })

  it('fewer rows than it asks for: just those', () => {
    expect(laneFloor(carril(2, { pie: false }))).toBe(100 + 120 + 1)
  })

  it('a lane that asks for nothing, or has no rows, asks for nothing', () => {
    expect(laneFloor(carril(5, { minimas: 0 }))).toBeNull()
    expect(laneFloor(carril(0))).toBeNull()
  })
})

describe('«Listo para subir» while selecting', () => {
  afterEach(desmontar)
  const nada = () => {}
  const filas = () => [...document.querySelectorAll('li.panel-item')]

  // The Panel's side of the selection, enough to turn it on and off from the lane's «Seleccionar».
  function ConSeleccion({ peticiones }: { peticiones: DashboardRecommendationItem[] }) {
    const [activa, setActiva] = useState(false)
    const seleccion: SeleccionCarril = {
      activa, onAlternarModo: () => setActiva(v => !v), tiene: () => false, alternar: nada, lleno: false, total: 0, onSubir: nada, onLimpiar: nada,
    }
    return (
      <CarrilListo recomendaciones={{ peticiones, unicos: [], faltantes: [], mejoras: [] }} alto={PARA_200}
        onSubir={nada} onVerPeticion={nada} onVerFicha={nada} seleccion={seleccion} />
    )
  }

  it('«Ver todas», then «Seleccionar»: no «Ver menos» while selecting (it would do nothing and lose the focus); after it, the rows that fit again', async () => {
    await montar(<ConSeleccion peticiones={[1, 2, 3, 4, 5].map(rec)} />)
    await pulsar(boton('Ver todas (5)')!)
    expect(boton('Ver menos')).toBeDefined()

    const seleccionar = boton('Seleccionar')!
    seleccionar.focus()
    await pulsar(seleccionar)
    expect(seleccionar.getAttribute('aria-pressed')).toBe('true')
    expect(boton('Ver menos')).toBeUndefined()
    expect(document.querySelector('.panel-ver-todas')).toBeNull()
    expect(document.activeElement).toBe(seleccionar)
    expect(filas().some(f => f.hasAttribute('data-clipped'))).toBe(false)

    await pulsar(seleccionar)
    await act(async () => {})
    expect(seleccionar.getAttribute('aria-pressed')).toBe('false')
    expect(document.activeElement).toBe(seleccionar)
    expect(boton('Ver todas (5)')).toBeDefined()
    expect(filas().some(f => f.hasAttribute('data-clipped'))).toBe(true)
  })

  it('the batch bar is the one primary action: no row keeps the primary «Subir» while selecting', async () => {
    await montar(<ConSeleccion peticiones={[1, 2, 3].map(rec)} />)
    const primarios = () => [...document.querySelectorAll('li.panel-item .btn-primary')]
    expect(primarios()).toHaveLength(1)
    await pulsar(boton('Seleccionar')!)
    expect(primarios()).toHaveLength(0)
    expect(document.querySelector('.lote-barra-carril.sticky-action-bar .btn-primary')!.textContent).toBe('Subir seleccionadas (0)')
  })
})

describe('«Listo para subir» empty', () => {
  afterEach(desmontar)
  const nada = () => {}

  it('offers its one action, the requests in Peticiones, in the footer where «En curso» has its own', async () => {
    const onVerPeticiones = vi.fn()
    await montar(
      <CarrilListo recomendaciones={{ peticiones: [], unicos: [], faltantes: [], mejoras: [] }} alto={PARA_200}
        onSubir={nada} onVerPeticion={nada} onVerPeticiones={onVerPeticiones} onVerFicha={nada} />,
    )
    expect(document.querySelector('.empty-state a')).toBeNull()
    const enlace = document.querySelector<HTMLAnchorElement>('.panel-carril > .panel-pie[data-foot] a.hover-link')!
    expect(enlace.textContent).toBe('Ver peticiones')
    expect(enlace.getAttribute('href')).toBe('/requests')
    await pulsar(enlace)
    expect(onVerPeticiones).toHaveBeenCalledTimes(1)
  })
})

describe('«Listo para subir»: a row\'s title', () => {
  afterEach(desmontar)
  const nada = () => {}
  const temporada = { ...rec(1), item_type: 'season', content_name: 'Stranger Things (2016) - Temporada 2' }
  const montarla = () => montar(
    <CarrilListo recomendaciones={{ peticiones: [temporada], unicos: [], faltantes: [], mejoras: [] }} alto={null}
      onSubir={nada} onVerPeticion={nada} onVerFicha={nada} />,
  )
  const titulo = () => document.querySelector<HTMLAnchorElement>('a.panel-item-titulo')!
  // Rests the pointer on the title for as long as its tooltip waits, and reads it.
  const tip = async () => {
    vi.useFakeTimers()
    try {
      await act(async () => { titulo().dispatchEvent(new MouseEvent('mouseover', { bubbles: true, relatedTarget: document.body })) })
      await act(async () => { vi.advanceTimersByTime(1100) })
      const texto = document.querySelector('[role="tooltip"]')?.textContent
      await act(async () => { titulo().dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })) })
      return texto
    } finally { vi.useRealTimers() }
  }

  it('the name apart from «(year) - Temporada N», which is never cut; the link is named by the whole title', async () => {
    await montarla()
    expect(titulo().querySelector('.panel-titulo-nombre')!.textContent).toBe('Stranger Things')
    expect(titulo().querySelector('.panel-titulo-cola')!.textContent).toBe('(2016) - Temporada 2')
    expect(titulo().textContent).toBe('Stranger Things (2016) - Temporada 2')
  })

  it('cut short, its tip says the whole title; whole, just where it leads', async () => {
    await montarla()
    expect(await tip()).toBe('Ver ficha del contenido')
    // The name ends in «…»: wider than its box.
    const nombre = titulo().querySelector<HTMLElement>('.panel-titulo-nombre')!
    Object.defineProperty(nombre, 'scrollWidth', { configurable: true, value: 160 })
    Object.defineProperty(nombre, 'clientWidth', { configurable: true, value: 90 })
    expect(await tip()).toBe('Stranger Things (2016) - Temporada 2 · Ver ficha del contenido')
  })

  it('a tail cut short too, with no room at all, says the whole title', async () => {
    await montarla()
    const cola = titulo().querySelector<HTMLElement>('.panel-titulo-cola')!
    Object.defineProperty(cola, 'scrollWidth', { configurable: true, value: 120 })
    Object.defineProperty(cola, 'clientWidth', { configurable: true, value: 60 })
    expect(await tip()).toBe('Stranger Things (2016) - Temporada 2 · Ver ficha del contenido')
  })

  it('the tail never shrinks and is capped only by the whole link, so «Coco (2017)» and «Temporada 2» stay whole', () => {
    const css = readFileSync('src/styles/panel.css', 'utf8')
    const cola = css.match(/\.panel-titulo-cola \{([^}]*)\}/)?.[1] ?? ''
    expect(cola).toMatch(/flex: 0 0 auto/)
    expect(cola.match(/max-width: ([^;]+)/)?.[1]).toBe('100%')
  })
})

describe('Carril: a lane whose room changes', () => {
  afterEach(desmontar)
  // The room (and whether the lane is expanded) set from outside, as the page does when the window or the lane changes.
  let poner: (s: { alto: number | null; expanded?: boolean }) => void = () => {}
  // `rows`: what each row is: a box holding a button, a link that is the row itself, or a note with nothing to focus.
  function Viva({ visto, rows = ['box', 'box', 'box', 'box', 'box'] }: { visto: (c: string[]) => void; rows?: ('box' | 'link' | 'note')[] }) {
    const [s, setS] = useState<{ alto: number | null; expanded?: boolean }>({ alto: 1000 })
    poner = setS
    return (
      <Carril titulo="Lista" alto={s.alto} expanded={s.expanded} pie={c => { visto(c); return <p className="pie" data-foot>{c.length}</p> }}>
        {rows.map((kind, i) => kind === 'link'
          ? <a key={i} href={`#${i}`} data-row="fila" data-top={i * 60} data-h={60}>{`fila ${i}`}</a>
          : kind === 'note'
            ? <p key={i} data-row="nota" data-top={i * 60} data-h={60}>{`nota ${i}`}</p>
            : <div key={i} data-row="fila" data-top={i * 60} data-h={60}><button type="button">{`fila ${i}`}</button></div>)}
      </Carril>
    )
  }
  const cambiar = (s: { alto: number | null; expanded?: boolean }) => act(async () => { poner(s) })

  it('a row left out with the focus in it hands the focus to the last row on view', async () => {
    await montar(<Viva visto={() => {}} />)
    boton('fila 4')!.focus()
    await cambiar({ alto: PARA_200 })
    expect(ocultas()).toEqual([false, false, false, true, true])
    expect(document.activeElement).toBe(boton('fila 2'))
  })

  it('a row that is a link itself takes the focus too', async () => {
    await montar(<Viva visto={() => {}} rows={['link', 'link', 'link', 'link', 'link']} />)
    document.querySelector<HTMLElement>('a[href="#4"]')!.focus()
    await cambiar({ alto: PARA_200 })
    expect(document.activeElement).toBe(document.querySelector('a[href="#2"]'))
  })

  it('the last row on view holds nothing to focus: the focus goes up to the nearest one that does', async () => {
    await montar(<Viva visto={() => {}} rows={['box', 'box', 'note', 'box', 'box']} />)
    boton('fila 4')!.focus()
    await cambiar({ alto: PARA_200 })
    expect(document.activeElement).toBe(boton('fila 1'))
  })

  it('more room after rows were left out: they all come back once they fit without the «Ver todas» footer', async () => {
    let setRoom: (n: number) => void = () => {}
    function ClipFoot() {
      const [alto, setAlto] = useState(PARA_200)
      setRoom = setAlto
      return (
        <Carril titulo="Lista" alto={alto} pie={c => (c.length ? <p className="pie" data-foot="clip">{c.length}</p> : null)}>
          {[0, 1, 2, 3, 4].map(i => <div key={i} data-row="fila" data-top={i * 60} data-h={60}>{`fila ${i}`}</div>)}
        </Carril>
      )
    }
    await montar(<ClipFoot />)
    expect(ocultas()).toEqual([false, false, true, true, true])
    // The lane is 1000 with a body of 900 and the 30 px footer: 70 of header. 290 px for rows with the footer (they need
    // 300), 320 without it.
    await act(async () => { setRoom(70 + 30 + 1 + 290) })
    expect(ocultas()).toEqual([false, false, false, false, false])
  })

  it('no room to measure against any more: nothing is cut, and the footer counts nothing left out', async () => {
    let visto: string[] = []
    await montar(<Viva visto={c => { visto = c }} />)
    await cambiar({ alto: PARA_200 })
    expect(visto).toEqual(['fila', 'fila'])
    await cambiar({ alto: null })
    expect(ocultas()).toEqual([false, false, false, false, false])
    expect(visto).toEqual([])
  })

  it('expanded, the footer keeps what it said, so «Ver menos» stays where it is', async () => {
    let visto: string[] = []
    await montar(<Viva visto={c => { visto = c }} />)
    await cambiar({ alto: PARA_200 })
    await cambiar({ alto: PARA_200, expanded: true })
    expect(ocultas()).toEqual([false, false, false, false, false])
    expect(visto).toEqual(['fila', 'fila'])
  })
})

describe('«En curso»: what its footer counts', () => {
  afterEach(desmontar)
  const job = (id: number, status: string) => ({ id, status, title: `Subida ${id}`, created_at: new Date().toISOString() } as unknown as UploadJob)

  it('recent uploads that don\'t fit count as «más», and the link to Subidas stays the same element', async () => {
    let poner: (alto: number) => void = () => {}
    function Lane() {
      const [alto, setAlto] = useState(1000)
      poner = setAlto
      return <CarrilEnCurso filas={[]} recientes={[1, 2, 3, 4, 5, 6].map(i => job(i, 'completed'))} onOpen={() => {}} onVerTodas={() => {}} alto={alto} />
    }
    await montar(<Lane />)
    const enlace = document.querySelector<HTMLElement>('[data-foot] a[href="/uploads"]')!
    expect(enlace.closest('[data-foot]')!.textContent).toBe('Ver todas las subidas')
    enlace.focus()
    await act(async () => { poner(PARA_200) })
    const pie = document.querySelector('[data-foot]')!
    expect(pie.textContent).toMatch(/^\+\d+ más · Ver todas las subidas$/)
    expect(document.activeElement).toBe(enlace)
  })
})
