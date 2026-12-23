// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/uploads', () => ({ getSubirTambien: vi.fn(), subirTambien: vi.fn() }))

import { getSubirTambien, subirTambien, type SubirTambienCandidata } from '../../api/uploads'
import type { UploadJob } from '../../types/api'
import { MAX_ELEMENTOS_LOTE } from '../../utils/lote'
import { SubirTambienBloque, SubirTambienView, useAlsoUploadCandidates, useAlsoUploadSend } from '../SubirTambien'
import { boton, desmontar, diferida, escribir, esperar, montar, pulsar, repintar, texto } from './dom'

const EMU = { id: 'emu', nombre: 'eMuwarez' }
const NOBS = { id: 'nobs', nombre: 'N.O.B.S' }
const MNV = { id: 'mnv', nombre: 'Milnueve' }
const job = (extra: Partial<UploadJob>) => ({ id: 7, status: 'completed', ...extra } as UploadJob)
const casilla = (nombre: string) => [...document.querySelectorAll('label')]
  .find(l => l.textContent?.includes(nombre))?.querySelector('input') ?? undefined

beforeEach(() => vi.clearAllMocks())
afterEach(desmontar)

describe('SubirTambienBloque', () => {
  it('sin trackers que la acepten no sale', async () => {
    await montar(<SubirTambienBloque job={job({ subir_tambien_a: [] })} />)
    expect(document.querySelector('[data-testid="subir-tambien"]')).toBeNull()
  })

  it('un botón por tracker que encola esa subida y dice el resultado', async () => {
    vi.mocked(subirTambien).mockResolvedValue({
      lote_id: null, encolados: 1, saltados: 0,
      resultados: [{ job_id: 7, tracker: 'nobs', status: 'queued', nuevo_job_id: 9, motivo: null }],
    })
    const encolado = vi.fn()
    await montar(<SubirTambienBloque job={job({ subir_tambien_a: [NOBS, MNV] })} onEncolado={encolado} />)
    expect(boton('Subir también a Milnueve')).toBeTruthy()

    await pulsar(boton('Subir también a N.O.B.S'))

    expect(subirTambien).toHaveBeenCalledWith([7], ['nobs'])
    await esperar(() => texto().includes('Subida #9 a N.O.B.S en cola.'))
    expect(encolado).toHaveBeenCalled()
  })

  it('dice por qué no ofrece el que ya lo tiene y avisa del que no tiene catálogo', async () => {
    const avisos = ['Ya hay uno igual o mejor en N.O.B.S (catálogo local).', 'Sin catálogo local de Milnueve: no se ha mirado si ya lo tiene.']
    await montar(<SubirTambienBloque job={job({ subir_tambien_a: [MNV], subir_tambien_avisos: avisos })} />)
    expect(boton('Subir también a N.O.B.S')).toBeUndefined()
    for (const aviso of avisos) expect(texto()).toContain(aviso)
  })

  it('aunque todos lo tengan, sale para decir por qué', async () => {
    await montar(<SubirTambienBloque job={job({ subir_tambien_a: [], subir_tambien_avisos: ['Ya hay uno igual o mejor en N.O.B.S (catálogo local).'] })} />)
    expect(texto()).toContain('Ya hay uno igual o mejor en N.O.B.S')
  })

  it('de otro tracker a eMuwarez: la ayuda nombra el tracker de origen', async () => {
    await montar(<SubirTambienBloque job={job({ tracker: 'nobs', tracker_nombre: 'N.O.B.S', subir_tambien_a: [EMU] })} />)
    expect(texto()).toContain('las mismas piezas que en N.O.B.S')
    expect(boton('Subir también a eMuwarez')).toBeTruthy()
  })

  it('el motivo por el que no se encoló (qBittorrent) se enseña', async () => {
    vi.mocked(subirTambien).mockResolvedValue({
      lote_id: null, encolados: 0, saltados: 1,
      resultados: [{ job_id: 7, tracker: 'nobs', status: 'blocked', nuevo_job_id: null,
        motivo: 'El torrent de «Peli.mkv» no está entero en qBittorrent (incompleto, 40 %).' }],
    })
    const encolado = vi.fn()
    await montar(<SubirTambienBloque job={job({ subir_tambien_a: [NOBS] })} onEncolado={encolado} />)
    await pulsar(boton('Subir también a N.O.B.S'))
    await esperar(() => texto().includes('no está entero en qBittorrent'))
    expect(encolado).not.toHaveBeenCalled()
  })
})

const subida = (job_id: number, title: string, extra: Partial<SubirTambienCandidata> = {}): SubirTambienCandidata => ({
  job_id, title, nombre: `${title}.mkv`, result_url: null, finished_at: null, origen: EMU, trackers: [NOBS], ...extra,
})
const casillaDe = (titulo: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Subir también «${titulo}»"]`)!
const marcarTodas = () => document.querySelector<HTMLInputElement>('input[aria-label="Marcar todas las que se ven"]')!
const encoladas = (n: number, lote: string | null = '0123456789ab') => ({ lote_id: lote, encolados: n, saltados: 0, resultados: [] })

function LoadedView({ version, visible = true, onEncolado, ...props }: Omit<Parameters<typeof SubirTambienView>[0], 'candidates' | 'send'>
  & { version?: string; visible?: boolean; onEncolado: () => void }) {
  const candidates = useAlsoUploadCandidates(visible, version)
  return <SubirTambienView {...props} candidates={candidates} send={useAlsoUploadSend(candidates, onEncolado)} />
}

describe('LoadedView', () => {
  it('cada subida dice qué tracker ya lo tiene o no lo admite, y arriba, cuál no tiene catálogo', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({
      trackers: [EMU, NOBS, MNV], avisos: ['Sin catálogo local de Milnueve: no se ha mirado si ya lo tiene.'],
      subidas: [subida(1, 'Peli A', { trackers: [MNV], calidad: '1080p BluRay', notas: [
        { tracker: 'nobs', tipo: 'ya_lo_tiene', texto: 'Ya hay uno igual o mejor en N.O.B.S (catálogo local).' },
        { tracker: 'emu', tipo: 'no_admite', texto: 'No va a eMuwarez: sin castellano.' }] })],
    })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli A'))
    for (const dato of ['1080p BluRay', 'Sin catálogo local de Milnueve']) expect(texto()).toContain(dato)
    // With several reasons, one line that unfolds.
    const reasons = ['Ya hay uno igual o mejor en N.O.B.S', 'No va a eMuwarez: sin castellano.']
    for (const reason of reasons) expect(texto()).not.toContain(reason)
    await pulsar(boton('No se ofrece en N.O.B.S, eMuwarez'))
    for (const reason of reasons) expect(texto()).toContain(reason)
    expect(boton('No se ofrece en N.O.B.S, eMuwarez')?.getAttribute('aria-expanded')).toBe('true')
  })

  it('un solo motivo se dice sin desplegar, y lo que revisar siempre se ve', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({
      trackers: [EMU, NOBS, MNV],
      subidas: [subida(1, 'Peli A', { trackers: [MNV], notas: [
        { tracker: 'nobs', tipo: 'ya_lo_tiene', texto: 'Ya hay uno igual en N.O.B.S.' },
        { tracker: 'mnv', tipo: 'revisar', texto: 'En Milnueve: no es un trump claro.' }] })],
    })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli A'))
    expect(texto()).toContain('Ya hay uno igual en N.O.B.S.')
    expect(texto()).toContain('En Milnueve: no es un trump claro.')
    expect(texto()).not.toContain('No se ofrece en')
  })

  it('solo lo elegido a mano: una petición con las subidas y los trackers marcados', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({
      trackers: [EMU, NOBS, MNV],
      subidas: [subida(1, 'Peli A', { trackers: [NOBS, MNV] }), subida(2, 'Peli B', { origen: NOBS, trackers: [EMU, MNV] }), subida(3, 'Peli C')],
    })
    vi.mocked(subirTambien).mockResolvedValue({ lote_id: '0123456789ab', encolados: 3, saltados: 1, resultados: [
      { job_id: 2, tracker: 'mnv', status: 'blocked', nuevo_job_id: null, motivo: 'No está entero en qBittorrent.' }] })
    const encolado = vi.fn()
    await montar(<LoadedView onClose={() => {}} onEncolado={encolado} />)
    await esperar(() => texto().includes('Peli B'))
    expect(boton('Subir')?.getAttribute('aria-disabled')).toBe('true')

    await pulsar(casillaDe('Peli A'))
    await pulsar(casillaDe('Peli B'))
    // Two uploads, each to two trackers.
    await pulsar(boton('Subir 2 subidas · 4 copias'))

    expect(subirTambien).toHaveBeenCalledWith([1, 2], ['emu', 'nobs', 'mnv'])
    await esperar(() => encolado.mock.calls.length > 0)
    expect(encolado).toHaveBeenCalledTimes(1)
    // El resumen: totales y las saltadas con su motivo y su título.
    await esperar(() => texto().includes('3 en cola · 1 saltada'))
    expect(texto()).toContain('No está entero en qBittorrent. (Peli B)')
  })

  it('abierto desde una fila: esa subida marcada y solo los trackers donde le falta', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({
      trackers: [EMU, NOBS, MNV], subidas: [subida(1, 'Peli A', { trackers: [MNV] }), subida(2, 'Peli B', { trackers: [NOBS, MNV] })],
    })
    vi.mocked(subirTambien).mockResolvedValue(encoladas(1, null))
    await montar(<LoadedView inicial={1} onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli A'))
    expect(casillaDe('Peli A').checked).toBe(true)
    expect(casillaDe('Peli B').checked).toBe(false)

    await pulsar(boton('Subir 1 subida'))

    expect(subirTambien).toHaveBeenCalledWith([1], ['mnv'])
  })

  it('«Marcar todas» y más de un lote: se manda en tandas seguidas, todas al mismo lote', async () => {
    const total = MAX_ELEMENTOS_LOTE * 2 + 5
    vi.mocked(getSubirTambien).mockResolvedValue({
      trackers: [EMU, NOBS], subidas: Array.from({ length: total }, (_, i) => subida(i + 1, `Peli ${i + 1}.`)),
    })
    vi.mocked(subirTambien).mockImplementation(async ids => encoladas(ids.length))
    const encolado = vi.fn()
    await montar(<LoadedView onClose={() => {}} onEncolado={encolado} />)
    await esperar(() => texto().includes('Peli 1.'))

    await pulsar(marcarTodas())
    expect(texto()).toContain(`se encolan de ${MAX_ELEMENTOS_LOTE} en ${MAX_ELEMENTOS_LOTE}`)
    await pulsar(boton(`Subir ${total} subidas`))

    await esperar(() => texto().includes(`${total} en cola`))
    const llamadas = vi.mocked(subirTambien).mock.calls
    expect(llamadas.map(c => c[0].length)).toEqual([MAX_ELEMENTOS_LOTE, MAX_ELEMENTOS_LOTE, 5])
    expect(llamadas.map(c => c[2])).toEqual([undefined, '0123456789ab', '0123456789ab'])
    expect(encolado).toHaveBeenCalledTimes(1)
  })

  it('la que hay que revisar no entra con «Marcar todas»: se marca a mano', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS], subidas: [
      subida(1, 'Peli A'),
      subida(2, 'Peli B', { notas: [{ tracker: 'nobs', tipo: 'revisar', texto: 'En N.O.B.S: no es un trump claro.' }] }),
    ] })
    vi.mocked(subirTambien).mockImplementation(async ids => encoladas(ids.length))
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli B'))
    expect(texto()).toContain('1 por revisar')

    await pulsar(marcarTodas())
    expect([casillaDe('Peli A').checked, casillaDe('Peli B').checked]).toEqual([true, false])
    await pulsar(casillaDe('Peli B'))
    await pulsar(boton('Subir 2 subidas'))

    expect(subirTambien).toHaveBeenCalledWith([1, 2], ['emu', 'nobs'])
  })

  it('marcar un tracker desmarca las que con él pasan a ser de revisar', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS, MNV], subidas: [
      subida(1, 'Peli A', { trackers: [NOBS, MNV] }),
      subida(2, 'Peli B', { trackers: [NOBS, MNV], notas: [{ tracker: 'mnv', tipo: 'revisar', texto: 'En Milnueve: no es un trump claro.' }] }),
    ] })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli B'))
    await pulsar(casilla('Milnueve'))
    await pulsar(marcarTodas())
    expect([casillaDe('Peli A').checked, casillaDe('Peli B').checked]).toEqual([true, true])

    await pulsar(casilla('Milnueve'))

    expect([casillaDe('Peli A').checked, casillaDe('Peli B').checked]).toEqual([true, false])
  })

  it('tras una tanda fallida, la que quedó marcada y ahora es de revisar se desmarca', async () => {
    const total = MAX_ELEMENTOS_LOTE + 2
    const subidas = Array.from({ length: total }, (_, i) => subida(i + 1, `Peli ${i + 1}.`))
    const quedan = subidas.slice(MAX_ELEMENTOS_LOTE)
    vi.mocked(getSubirTambien).mockResolvedValueOnce({ trackers: [EMU, NOBS], subidas }).mockResolvedValue({
      trackers: [EMU, NOBS],
      subidas: [quedan[0], { ...quedan[1], notas: [{ tracker: 'nobs', tipo: 'revisar', texto: 'En N.O.B.S: no es un trump claro.' }] }],
    })
    vi.mocked(subirTambien).mockImplementationOnce(async ids => encoladas(ids.length)).mockRejectedValue(new Error('sin red'))
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli 1.'))
    await pulsar(marcarTodas())

    await pulsar(boton(`Subir ${total} subidas`))

    await esperar(() => texto().includes('1 por revisar'))
    expect(quedan.map(s => casillaDe(s.title ?? '').checked)).toEqual([true, false])
  })

  it('las temporadas de una serie van juntas, con una casilla para todas; buscar deja solo lo que coincide', async () => {
    const deSerie = { item_type: 'season', serie_id: 7, serie_titulo: 'La Serie' }
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS], subidas: [
      subida(1, 'La Serie - Temporada 1', deSerie), subida(2, 'Peli suelta'), subida(3, 'La Serie - Temporada 2', deSerie),
    ] })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli suelta'))
    expect(texto()).toContain('0 de 2 marcadas')

    await pulsar(document.querySelector<HTMLInputElement>('input[aria-label="Marcar las de «La Serie»"]')!)
    expect([1, 3].map(n => casillaDe(`La Serie - Temporada ${n === 1 ? 1 : 2}`).checked)).toEqual([true, true])
    expect(casillaDe('Peli suelta').checked).toBe(false)

    await escribir(document.querySelector<HTMLInputElement>('input[aria-label="Buscar por título"]')!, 'suelta')
    expect(texto()).not.toContain('Temporada 1')
    expect(texto()).toContain('1 a la vista')
  })

  it('desmarcar un tracker apaga las que solo faltan en él y no las manda', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS, MNV], subidas: [
      subida(1, 'Peli A', { trackers: [NOBS] }), subida(2, 'Peli B', { trackers: [MNV] }),
    ] })
    vi.mocked(subirTambien).mockImplementation(async ids => encoladas(ids.length, null))
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Peli B'))
    await pulsar(marcarTodas())
    await pulsar(casilla('Milnueve'))
    expect(casillaDe('Peli B').disabled).toBe(true)

    await pulsar(boton('Subir 1 subida'))

    expect(subirTambien).toHaveBeenCalledWith([1], ['emu', 'nobs'])
  })

  it('ignores a refresh started before the queue response and requires review when its replacement changes a destination', async () => {
    const report = { trackers: [EMU, NOBS], subidas: [subida(1, 'Queued copy'), subida(2, 'Review copy')] }
    const beforeQueue = diferida<typeof report>()
    const afterQueue = diferida<typeof report>()
    const posted = diferida<Awaited<ReturnType<typeof subirTambien>>>()
    vi.mocked(getSubirTambien).mockResolvedValueOnce(report)
      .mockReturnValueOnce(beforeQueue.promesa).mockReturnValueOnce(afterQueue.promesa)
    vi.mocked(subirTambien).mockReturnValue(posted.promesa)
    await montar(<LoadedView version="initial" onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => casillaDe('Queued copy'))
    await pulsar(casillaDe('Queued copy'))
    await pulsar(boton('Subir 1 subida'))
    await repintar(<LoadedView version="background" onClose={() => {}} onEncolado={() => {}} />)
    expect(document.querySelector('.st-refresh-status[role="status"]')?.textContent).toBe('Actualizando…')

    await act(async () => { posted.resolver({
      ...encoladas(1), resultados: [{ job_id: 1, tracker: 'nobs', status: 'queued', nuevo_job_id: 4, motivo: null }],
    }) })
    await esperar(() => texto().includes('1 en cola'))
    expect(casillaDe('Queued copy')).toBeNull()
    await pulsar(casillaDe('Review copy'))
    await act(async () => { beforeQueue.resolver(report) })
    expect(casillaDe('Queued copy')).toBeNull()
    expect(casillaDe('Review copy').checked).toBe(true)

    await act(async () => { afterQueue.resolver({ trackers: [EMU, NOBS], subidas: [
      subida(2, 'Review copy', { notas: [{ tracker: 'nobs', tipo: 'revisar', texto: 'Needs review.' }] }),
    ] }) })
    expect(casillaDe('Review copy').checked).toBe(false)
    expect(texto()).toContain('Needs review.')
    await pulsar(marcarTodas())
    expect(casillaDe('Review copy').checked).toBe(false)
  })

  it('a later refresh does not hold sending back, a failed one does until «Reintentar» works', async () => {
    const report = { trackers: [EMU, NOBS], subidas: [subida(1, 'Listed copy')] }
    const pending = diferida<typeof report>()
    vi.mocked(getSubirTambien).mockResolvedValueOnce(report).mockReturnValueOnce(pending.promesa)
    vi.mocked(subirTambien).mockResolvedValue(encoladas(1, null))
    await montar(<LoadedView version="initial" onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => casillaDe('Listed copy'))
    await repintar(<LoadedView version="refreshing" onClose={() => {}} onEncolado={() => {}} />)
    await pulsar(casillaDe('Listed copy'))
    const send = () => boton('Subir 1 subida')
    expect(send()?.getAttribute('aria-disabled')).toBe('false')

    await act(async () => { pending.rechazar(new Error('Offline')) })
    expect(casillaDe('Listed copy').checked).toBe(true)
    expect(document.querySelector('[role="alert"]')?.textContent)
      .toBe('No se pudo actualizar la lista. Puede no estar al día: Offline')
    await pulsar(send())
    expect(subirTambien).not.toHaveBeenCalled()

    const retry = diferida<typeof report>()
    vi.mocked(getSubirTambien).mockReturnValue(retry.promesa)
    await pulsar(boton('Reintentar'))
    // Still there while it asks (it has the focus), and it asks once.
    const asking = boton('Actualizando…')
    expect(asking?.getAttribute('aria-disabled')).toBe('true')
    await pulsar(asking)
    expect(getSubirTambien).toHaveBeenCalledTimes(3)
    await act(async () => { retry.resolver(report) })
    expect(document.activeElement?.id).toBe('st-view-title')
    await pulsar(send())
    expect(subirTambien).toHaveBeenCalledTimes(1)
  })

  it('a read from before Subidas was hidden does not count as the current list', async () => {
    const before = diferida<Awaited<ReturnType<typeof getSubirTambien>>>()
    const current = diferida<Awaited<ReturnType<typeof getSubirTambien>>>()
    vi.mocked(getSubirTambien).mockReturnValueOnce(before.promesa).mockReturnValueOnce(current.promesa)
    const view = (visible: boolean) => <LoadedView visible={visible} onClose={() => {}} onEncolado={() => {}} />
    await montar(view(true))
    await repintar(view(false))
    await repintar(view(true))
    await act(async () => { before.resolver({ trackers: [EMU, NOBS], subidas: [subida(2, 'Old copy')] }) })
    expect(casillaDe('Old copy')).toBeNull()
    await act(async () => { current.resolver({ trackers: [EMU, NOBS], subidas: [subida(1, 'Current copy')] }) })
    expect(casillaDe('Current copy')).toBeTruthy()
    expect(getSubirTambien).toHaveBeenCalledTimes(2)
  })

  it('one skipped only for a tracker it never offered is done: ticking another tracker later does not bring it back', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS, MNV], subidas: [
      subida(1, 'Sent copy', { trackers: [NOBS, MNV] })] })
    vi.mocked(subirTambien).mockResolvedValue({ lote_id: null, encolados: 1, saltados: 1, resultados: [
      { job_id: 1, tracker: 'nobs', status: 'queued', nuevo_job_id: 4, motivo: null },
      { job_id: 1, tracker: 'emu', status: 'blocked', nuevo_job_id: null, motivo: 'Ya hay una subida.' }] })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => casillaDe('Sent copy'))
    await pulsar(casilla('Milnueve'))
    await pulsar(casillaDe('Sent copy'))
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => texto().includes('1 en cola'))
    await pulsar(casilla('Milnueve'))
    expect(casillaDe('Sent copy').checked).toBe(false)
  })

  it('what was all skipped stays ticked to try again', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [EMU, NOBS], subidas: [subida(1, 'Skipped copy')] })
    vi.mocked(subirTambien).mockResolvedValue({ lote_id: null, encolados: 0, saltados: 1, resultados: [
      { job_id: 1, tracker: 'nobs', status: 'blocked', nuevo_job_id: null, motivo: 'qBittorrent no responde.' }] })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => casillaDe('Skipped copy'))
    await pulsar(casillaDe('Skipped copy'))
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => texto().includes('qBittorrent no responde.'))
    expect(casillaDe('Skipped copy').checked).toBe(true)
  })

  it('changes while a read is on its way ask for one more, not one each', async () => {
    const report = { trackers: [EMU, NOBS], subidas: [subida(1, 'Listed copy')] }
    const first = diferida<typeof report>()
    vi.mocked(getSubirTambien).mockReturnValueOnce(first.promesa).mockResolvedValue(report)
    for (const version of ['a', 'b', 'c', 'd'])
      await (version === 'a' ? montar : repintar)(<LoadedView version={version} onClose={() => {}} onEncolado={() => {}} />)
    expect(getSubirTambien).toHaveBeenCalledTimes(1)
    await act(async () => { first.resolver(report) })
    await esperar(() => document.querySelector('.st-refresh-status') == null && casillaDe('Listed copy'))
    expect(getSubirTambien).toHaveBeenCalledTimes(2)
  })

  it('removes review notes for a queued destination while keeping the other destinations', async () => {
    const report = { trackers: [EMU, NOBS, MNV], subidas: [subida(1, 'Partial copy', {
      trackers: [NOBS, MNV], notas: [{ tracker: 'nobs', tipo: 'revisar', texto: 'Old review note.' }],
    })] }
    const pending = diferida<typeof report>()
    vi.mocked(getSubirTambien).mockResolvedValueOnce(report).mockReturnValueOnce(pending.promesa)
    vi.mocked(subirTambien).mockResolvedValue({
      ...encoladas(1, null), resultados: [
        { job_id: 1, tracker: 'nobs', status: 'queued', nuevo_job_id: 4, motivo: null },
        { job_id: 1, tracker: 'mnv', status: 'blocked', nuevo_job_id: null, motivo: 'Blocked.' },
      ],
    })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => casillaDe('Partial copy'))
    expect(texto()).toContain('Old review note.')
    await pulsar(casillaDe('Partial copy'))
    await pulsar(boton('Subir 1 subida · 2 copias'))
    await esperar(() => texto().includes('1 en cola'))
    const row = casillaDe('Partial copy').closest('tr')
    expect(row?.textContent).not.toContain('Old review note.')
    expect(row?.textContent).not.toContain('N.O.B.S')
    expect(row?.textContent).toContain('Milnueve')
    expect(casillaDe('Partial copy').checked).toBe(true)  // still to go to Milnueve
  })

  it('sin la clave de otro tracker lo dice', async () => {
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [], subidas: [] })
    await montar(<LoadedView onClose={() => {}} onEncolado={() => {}} />)
    await esperar(() => texto().includes('Pon la clave de otro tracker'))
    expect(subirTambien).not.toHaveBeenCalled()
  })
})
