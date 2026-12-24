// @vitest-environment jsdom
/**
 * Subidas con el servidor simulado: el chip «Lote · N» de las subidas de una tanda (solo con más de un elemento), el
 * filtro por lote que pone al pulsarlo (lo aplica el servidor, en la lista y en el total) y cómo se quita; el banner
 * del lote (contadores, cancelar pendientes, reintentar fallidas y borrar el lote) y el reintento de una cadena, solo
 * desde su punta.
 */
import { act, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/uploads', () => ({
  getUploads: vi.fn(), countUploads: vi.fn(), getUploadJob: vi.fn(), startUploadJob: vi.fn(),
  retryUploadJobQueued: vi.fn(), cancelUploadJob: vi.fn(), getUploadJobLogs: vi.fn(), deleteUploadJob: vi.fn(),
  getLote: vi.fn(), cancelarLote: vi.fn(), reintentarLote: vi.fn(), borrarLote: vi.fn(),
  contarSinTrailer: vi.fn(), marcarTrailerAMano: vi.fn(), fetchTrackersParaSubir: vi.fn(async () => []),
  uploadsForOtherTrackers: vi.fn(async () => false),
  getSubirTambien: vi.fn(async () => ({ trackers: [], subidas: [] })), subirTambien: vi.fn(),
  getExternalUploads: vi.fn(), alsoUploadExternal: vi.fn(),
}))
vi.mock('../../api/instances', () => ({ getInstances: vi.fn(async () => []) }))
vi.mock('../../api/seeding', () => ({ getSeeding: vi.fn(async () => null) }))
vi.mock('../../api/eventos', () => ({
  suscribirse: vi.fn(() => () => {}), canalVivo: vi.fn(() => true), observarCanal: vi.fn(() => () => {}),
}))

import { observarCanal, suscribirse } from '../../api/eventos'
import {
  alsoUploadExternal, borrarLote, cancelarLote, cancelUploadJob, contarSinTrailer, countUploads, deleteUploadJob,
  fetchTrackersParaSubir, getExternalUploads, getLote, getSubirTambien, getUploadJob, getUploads, reintentarLote, retryUploadJobQueued, subirTambien, uploadsForOtherTrackers,
} from '../../api/uploads'
import { ApiClientError } from '../../api/client'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
import type { LoteAccionResult, LoteResumen, UploadJob } from '../../types/api'
import { boton, desmontar, diferida, escribir, esperar, montar, pulsar, texto } from '../../components/__tests__/dom'
import { UploadsPage } from '../UploadsPage'

// jsdom doesn't measure text: a tooltip that opens on focus fits its width with Range.getClientRects.
if (!Range.prototype.getClientRects) Range.prototype.getClientRects = () => [] as unknown as DOMRectList

const LOTE = '0123456789ab'
const trabajo = (extra: Partial<UploadJob>) =>
  ({ id: 1, status: 'completed', media_type: 'episode', created_at: '2026-11-04T10:00:00', ...extra } as UploadJob)

const TANDA = trabajo({ id: 1, title: 'Serie - S01E01', lote_id: LOTE, lote_total: 3 })
const LOTE_DE_UNO = trabajo({ id: 2, title: 'Serie - S02E01', lote_id: 'ffffffffffff', lote_total: 1 })
const SUELTA = trabajo({ id: 3, title: 'Película suelta', media_type: 'movie', lote_id: null, lote_total: null })

async function pagina(waitForList = true) {
  await montar(
    <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
      <SeccionVisible visible><UploadsPage onNavigate={vi.fn()} /></SeccionVisible>
    </SyncContext.Provider>,
  )
  if (waitForList) await esperar(() => document.querySelectorAll('tbody tr').length > 0)
}

const chips = () => [...document.querySelectorAll<HTMLButtonElement>('button.sub-lote-chip')]
const filaDe = (titulo: string) =>
  [...document.querySelectorAll('tbody tr')].find(tr => tr.querySelector('.sub-titulo')?.textContent === titulo)!
const RESUMEN: LoteResumen = {
  lote_id: LOTE, total: 3, en_cola: 1, en_marcha: 1, completadas: 1, fallidas: 0, canceladas: 0, creado: null,
  terminado: false, puede_cancelar: true, puede_reintentar: false, parado: null, paradas: 0,
}
const accion = (extra: Partial<LoteAccionResult>): LoteAccionResult =>
  ({ canceladas: 0, intactas: 0, reintentadas: 0, saltadas: [], resumen: null, ...extra })
const banner = () => document.querySelector('.sub-lote-banner')
// Los botones del banner se apagan con aria-disabled (siguen enfocables y con su tooltip), no con disabled.
const apagado = (nombre: string) => boton(nombre)!.getAttribute('aria-disabled') === 'true'
const contadores = () => [...document.querySelectorAll('.sub-lote-contador')].map(li => li.textContent)

const ultimaPeticion = () => vi.mocked(getUploads).mock.lastCall?.[0]
const ultimoRecuento = () => vi.mocked(countUploads).mock.lastCall?.[0]

beforeEach(() => {
  vi.mocked(getUploads).mockImplementation(async q => (q?.lote_id ? [TANDA] : [TANDA, LOTE_DE_UNO, SUELTA]))
  vi.mocked(countUploads).mockImplementation(async q => (q?.lote_id ? 1 : 3))
  vi.mocked(getLote).mockResolvedValue(RESUMEN)
  vi.mocked(contarSinTrailer).mockResolvedValue(0)
})
afterEach(async () => {
  await desmontar()
  vi.clearAllMocks()
})

describe('el chip del lote', () => {
  it('solo en la subida de un lote de más de un elemento', async () => {
    await pagina()
    expect(chips().map(c => c.textContent)).toEqual(['Lote · 3'])
    expect(filaDe('Serie - S01E01').querySelector('.sub-lote-chip')).not.toBeNull()
    expect(filaDe('Serie - S02E01').querySelector('.sub-lote-chip')).toBeNull()
    expect(filaDe('Película suelta').querySelector('.sub-lote-chip')).toBeNull()
    // Sin filtro, la lista y el total no llevan lote.
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    expect(ultimoRecuento()?.lote_id).toBeUndefined()
  })

  it('al pulsarlo pide al servidor solo ese lote, sin abrir la ficha', async () => {
    await pagina()
    await pulsar(chips()[0])
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    expect(ultimoRecuento()).toEqual(expect.objectContaining({ lote_id: LOTE, hide_preparatory: true }))
    await esperar(() => document.querySelectorAll('tbody tr').length === 1)
    expect(banner()!.textContent).toContain('Lote de 3 subidas')
    expect(getLote).toHaveBeenCalledWith(LOTE)
    // Sigue en la lista: el chip no abre el detalle de la subida.
    expect(document.querySelector('.page-title')?.textContent).toBe('Subidas')
  })

  it('«Quitar filtro» vuelve a la lista entera', async () => {
    await pagina()
    await pulsar(chips()[0])
    await esperar(() => document.querySelectorAll('tbody tr').length === 1)
    await pulsar(boton('Quitar filtro'))
    await esperar(() => document.querySelectorAll('tbody tr').length === 3)
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    expect(banner()).toBeNull()
  })

  it('si la carga falla con el filtro del lote puesto, el error ofrece «Quitar filtro del lote» además de Reintentar', async () => {
    await pagina()
    vi.mocked(getUploads).mockImplementation(async q => { if (q?.lote_id) throw new Error('503'); return [TANDA, LOTE_DE_UNO, SUELTA] })
    await pulsar(chips()[0])
    await esperar(() => document.querySelector('.empty-state[role="alert"]'))
    expect(texto()).toContain('Error al cargar los trabajos de subida.')
    // Con el error, el banner no sale: el filtro solo se puede quitar desde el propio error.
    expect(banner()).toBeNull()
    expect(boton('Reintentar')).toBeDefined()
    await pulsar(boton('Quitar filtro del lote'))
    await esperar(() => document.querySelectorAll('tbody tr').length === 3)
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    expect(document.querySelector('.empty-state[role="alert"]')).toBeNull()
  })

  it('un error sin filtro de lote no ofrece quitarlo', async () => {
    vi.mocked(getUploads).mockRejectedValue(new Error('503'))
    await montar(
      <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
        <SeccionVisible visible><UploadsPage onNavigate={vi.fn()} /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => document.querySelector('.empty-state[role="alert"]'))
    expect(boton('Reintentar')).toBeDefined()
    expect(boton('Quitar filtro del lote')).toBeUndefined()
  })

  it('con el lote ya sin subidas, el estado vacío lo dice y ofrece «Quitar filtro del lote»', async () => {
    await pagina()
    vi.mocked(getUploads).mockImplementation(async q => (q?.lote_id ? [] : [TANDA, LOTE_DE_UNO, SUELTA]))
    vi.mocked(getLote).mockRejectedValue(new ApiClientError('Lote no encontrado.', 404, null))
    await pulsar(chips()[0])
    await esperar(() => texto().includes('Este lote ya no tiene subidas'))
    // El servidor ya no conoce el lote: ni «Sin resultados» ni contadores, y el banner lo dice.
    expect(texto()).not.toContain('Sin resultados')
    expect(banner()!.querySelector('.sub-lote-banner-titulo')!.textContent).toBe('Lote sin subidas')
    expect(contadores()).toEqual([])
    expect(apagado('Cancelar pendientes')).toBe(true)

    await pulsar(boton('Quitar filtro del lote'))
    await esperar(() => document.querySelectorAll('tbody tr').length === 3)
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    expect(chips()).toHaveLength(1)
  })
})

// Filtra por el lote del chip y espera a que el banner tenga el resumen.
async function filtrarPorLote() {
  await pagina()
  await pulsar(chips()[0])
  await esperar(() => contadores().length > 0)
}
const casilla = () => document.querySelector<HTMLInputElement>('.sub-lote-casilla input[type="checkbox"]')!

describe('el banner del lote', () => {
  it('enseña los contadores que no son cero y habilita solo lo que se puede hacer', async () => {
    await filtrarPorLote()
    expect(contadores()).toEqual(['1 en cola', '1 en marcha', '1 completada'])
    expect(apagado('Cancelar pendientes')).toBe(false)
    expect(apagado('Reintentar fallidas')).toBe(true)
    expect(apagado('Borrar lote')).toBe(false)
  })

  it('a button that is off says why on a touch screen too: it is marked as help, so a tap opens its reason', async () => {
    await filtrarPorLote()
    expect(boton('Reintentar fallidas')!.hasAttribute('data-ayuda')).toBe(true)
    expect(boton('Cancelar pendientes')!.hasAttribute('data-ayuda')).toBe(false)
    expect(boton('Borrar lote')!.hasAttribute('data-ayuda')).toBe(false)
  })

  it('«Cancelar pendientes» pregunta antes y, sin la casilla, cancela solo las de la cola', async () => {
    vi.mocked(cancelarLote).mockResolvedValue(accion({ canceladas: 3, intactas: 1 }))
    await filtrarPorLote()
    const peticiones = vi.mocked(getUploads).mock.calls.length
    await pulsar(boton('Cancelar pendientes'))
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    expect(cancelarLote).not.toHaveBeenCalled()
    expect(casilla().checked).toBe(false)
    await pulsar(boton('Cancelar las pendientes'))
    expect(cancelarLote).toHaveBeenCalledWith(LOTE, true)
    await esperar(() => document.querySelector('.sub-lote-aviso')?.textContent === '3 canceladas · 1 ya había empezado')
    // Y recarga la lista (y con ella el resumen).
    expect(vi.mocked(getUploads).mock.calls.length).toBeGreaterThan(peticiones)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })

  it('con la casilla marcada para también las que ya están en marcha', async () => {
    vi.mocked(cancelarLote).mockResolvedValue(accion({ canceladas: 2 }))
    await filtrarPorLote()
    await pulsar(boton('Cancelar pendientes'))
    await pulsar(casilla())
    expect(casilla().checked).toBe(true)
    await pulsar(boton('Cancelar todas'))
    expect(cancelarLote).toHaveBeenCalledWith(LOTE, false)
    await esperar(() => document.querySelector('.sub-lote-aviso')?.textContent === '2 canceladas')
  })

  it('«Dejarlas seguir» cierra sin cancelar nada', async () => {
    await filtrarPorLote()
    await pulsar(boton('Cancelar pendientes'))
    await pulsar(boton('Dejarlas seguir'))
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(cancelarLote).not.toHaveBeenCalled()
  })

  it('«Reintentar fallidas» dice cuántas y por qué se saltó cada una', async () => {
    vi.mocked(getLote).mockResolvedValue({ ...RESUMEN, en_cola: 0, en_marcha: 0, fallidas: 2, puede_cancelar: false, puede_reintentar: true })
    vi.mocked(reintentarLote).mockResolvedValue(accion({
      reintentadas: 1, saltadas: [{ job_id: 4, title: 'Serie - S01E02', errors: ['Ya hay otra subida en marcha.'] }],
    }))
    await filtrarPorLote()
    expect(contadores()).toEqual(['1 completada', '2 fallidas'])
    expect(apagado('Cancelar pendientes')).toBe(true)
    const peticiones = vi.mocked(getUploads).mock.calls.length
    await pulsar(boton('Reintentar fallidas'))
    expect(reintentarLote).toHaveBeenCalledWith(LOTE)
    const aviso = await esperar(() => document.querySelector('.sub-lote-aviso'))
    expect(aviso.textContent).toContain('1 reintentada')
    expect(aviso.querySelector('li')!.textContent).toBe('Serie - S01E02: Ya hay otra subida en marcha.')
    expect(vi.mocked(getUploads).mock.calls.length).toBeGreaterThan(peticiones)
  })

  it('si el freno paró el lote, dice por qué, cuántas paró y cómo relanzarlas', async () => {
    const parado = 'Lote parado: 5 fallos seguidos por «Forbidden (403)»'
    vi.mocked(getLote).mockResolvedValue({
      ...RESUMEN, en_cola: 0, en_marcha: 0, completadas: 0, fallidas: 5, canceladas: 3, total: 8,
      puede_cancelar: false, puede_reintentar: true, parado, paradas: 3,
    })
    await filtrarPorLote()
    expect(document.querySelector('.sub-lote-parado')!.textContent).toBe(
      `${parado}. 3 subidas no llegaron a empezar; «Reintentar fallidas» las relanza.`)
    expect(apagado('Reintentar fallidas')).toBe(false)
  })

  it('sin freno, no dice nada de él', async () => {
    await filtrarPorLote()
    expect(document.querySelector('.sub-lote-parado')).toBeNull()
  })

  it('«Borrar lote» pregunta antes, avisa de que borra la cadena entera y de las que no toca', async () => {
    vi.mocked(getLote).mockResolvedValue({ ...RESUMEN, fallidas: 2, total: 5 })
    vi.mocked(borrarLote).mockResolvedValue({ borradas: 3, intentos: 5, en_curso: 2, resumen: null })
    await filtrarPorLote()
    const peticiones = vi.mocked(getUploads).mock.calls.length
    await pulsar(boton('Borrar lote'))
    const dialogo = document.querySelector('[role="dialog"]')!
    expect(dialogo.textContent).toContain('3 subidas terminadas')
    expect(dialogo.textContent).toContain('fuera de este lote')
    expect(dialogo.textContent).toContain('Las 2 que siguen en cola o en marcha no se borran')
    expect(borrarLote).not.toHaveBeenCalled()
    await pulsar(boton('Borrar 3 subidas'))
    expect(borrarLote).toHaveBeenCalledWith(LOTE)
    await esperar(() => document.querySelector('.sub-lote-aviso')?.textContent ===
      '3 borradas (con 2 reintentos) · 2 siguen en cola o en marcha y no se han borrado')
    expect(vi.mocked(getUploads).mock.calls.length).toBeGreaterThan(peticiones)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    // El borrado suelto sigue siendo otra cosa.
    expect(deleteUploadJob).not.toHaveBeenCalled()
  })

  it('«Borrar lote» con todo terminado: la tabla dice que el lote ya no tiene subidas', async () => {
    vi.mocked(getLote).mockResolvedValue({ ...RESUMEN, en_cola: 0, en_marcha: 0, completadas: 3, puede_cancelar: false })
    vi.mocked(borrarLote).mockResolvedValue({ borradas: 3, intentos: 3, en_curso: 0, resumen: null })
    await filtrarPorLote()
    await pulsar(boton('Borrar lote'))
    // Tras borrar, el servidor ya no conoce el lote ni devuelve filas.
    vi.mocked(getUploads).mockImplementation(async q => (q?.lote_id ? [] : [LOTE_DE_UNO, SUELTA]))
    vi.mocked(getLote).mockRejectedValue(new ApiClientError('Lote no encontrado.', 404, null))
    await pulsar(boton('Borrar 3 subidas'))
    await esperar(() => texto().includes('Este lote ya no tiene subidas'))
    expect(document.querySelector('.sub-lote-aviso')!.textContent).toBe('3 borradas')
    expect(banner()!.querySelector('.sub-lote-banner-titulo')!.textContent).toBe('Lote sin subidas')
    expect(texto()).not.toContain('No hay subidas que coincidan con los filtros')

    await pulsar(boton('Quitar filtro del lote'))
    await esperar(() => document.querySelectorAll('tbody tr').length === 2)
    expect(banner()).toBeNull()
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
  })

  it('«No borrar» cierra sin borrar nada, y sin terminadas no se puede borrar', async () => {
    await filtrarPorLote()
    await pulsar(boton('Borrar lote'))
    await pulsar(boton('No borrar'))
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(borrarLote).not.toHaveBeenCalled()

    await desmontar()
    vi.mocked(getLote).mockResolvedValue({ ...RESUMEN, completadas: 0, en_cola: 2 })
    await filtrarPorLote()
    expect(apagado('Borrar lote')).toBe(true)
    // Apagado, pulsarlo no abre la confirmación; y sigue sin disabled, para que el ratón y el foco lleguen al tooltip.
    expect(boton('Borrar lote')!.disabled).toBe(false)
    await pulsar(boton('Borrar lote'))
    expect(document.querySelector('[role="dialog"]')).toBeNull()
  })

  it('con la lista filtrada por el lote, las filas no repiten su chapa', async () => {
    await filtrarPorLote()
    expect(document.querySelectorAll('tbody tr').length).toBe(1)
    expect(chips()).toEqual([])
  })

  it('un fallo de la acción se enseña, no se traga', async () => {
    vi.mocked(cancelarLote).mockRejectedValue(new Error('El servidor no responde.'))
    await filtrarPorLote()
    await pulsar(boton('Cancelar pendientes'))
    await pulsar(boton('Cancelar las pendientes'))
    await esperar(() => document.querySelector('[role="alert"]')?.textContent === 'El servidor no responde.')
  })
})

describe('una cadena de reintentos', () => {
  const ORIGINAL = trabajo({ id: 5, status: 'failed', title: 'Película', media_type: 'movie' })
  const PUNTA = trabajo({ id: 6, status: 'failed', title: 'Película', media_type: 'movie', retry_of_job_id: 5, retry_count: 1 })

  it('solo se reintenta desde el último intento: el anterior no ofrece reintentar', async () => {
    vi.mocked(getUploads).mockResolvedValue([PUNTA, ORIGINAL])
    vi.mocked(countUploads).mockResolvedValue(2)
    await pagina()
    expect(document.querySelectorAll('tbody tr')).toHaveLength(1)
    await pulsar(document.querySelector('.sub-toggle-reintentos')!)
    const filas = [...document.querySelectorAll('tbody tr')]
    expect(filas).toHaveLength(2)
    const reintentar = (tr: Element) => tr.querySelector('button[aria-label="Reintentar"]')
    expect(filas[0].classList.contains('sub-fila-antigua')).toBe(false)
    expect(reintentar(filas[0])).not.toBeNull()
    expect(filas[1].classList.contains('sub-fila-antigua')).toBe(true)
    expect(reintentar(filas[1])).toBeNull()
    // Borrar sí: borra la cadena entera.
    expect(filas[1].querySelector('button[aria-label^="Borrar"]')).not.toBeNull()
  })

  it('cada fila ofrece solo lo que se puede hacer con ella', async () => {
    const VIVA = trabajo({ id: 7, status: 'running', title: 'En marcha', media_type: 'movie' })
    const HECHA = trabajo({ id: 8, status: 'completed', title: 'Hecha', media_type: 'movie' })
    vi.mocked(getUploads).mockResolvedValue([VIVA, HECHA, ORIGINAL])
    vi.mocked(countUploads).mockResolvedValue(3)
    await pagina()
    const acciones = (titulo: string) => [...filaDe(titulo).querySelectorAll('button[aria-label]')].map(b => b.getAttribute('aria-label'))
    expect(acciones('En marcha')).toEqual(['Cancelar'])
    expect(acciones('Hecha')).toEqual(['Borrar'])
    expect(acciones('Película')).toEqual(['Reintentar', 'Borrar'])
  })

  it('una subida fallida enseña el primer renglón de su error bajo el estado', async () => {
    vi.mocked(getUploads).mockResolvedValue([trabajo({ id: 9, status: 'failed', title: 'Rota', media_type: 'movie', error_message: 'Uploadrr falló\ncon la pila entera detrás' })])
    vi.mocked(countUploads).mockResolvedValue(1)
    await pagina()
    expect(filaDe('Rota').querySelector('.sub-estado-error')?.textContent).toBe('Uploadrr falló')
  })
})

describe('las acciones de la lista que fallan', () => {
  const ROTA = trabajo({ id: 21, status: 'failed', title: 'Rota', media_type: 'movie' })
  const VIVA = trabajo({ id: 22, status: 'running', title: 'Viva', media_type: 'movie' })
  beforeEach(() => {
    vi.mocked(getUploads).mockResolvedValue([ROTA, VIVA])
    vi.mocked(countUploads).mockResolvedValue(2)
  })
  const aviso = () => document.querySelector('.sub-seccion [role="alert"]')
  // Cancelar a running upload asks first (r2): the row's button, then the dialog's «Cancelar la subida».
  const cancelarFila = async (titulo: string) => {
    await pulsar(filaDe(titulo).querySelector('button[aria-label="Cancelar"]')!)
    await pulsar(boton('Cancelar la subida'))
  }

  it('si reintentar falla, lo dice sobre la tabla y se puede cerrar', async () => {
    vi.mocked(retryUploadJobQueued).mockRejectedValue(new Error('Ya hay una subida activa para este elemento'))
    await pagina()
    expect(aviso()).toBeNull()
    await pulsar(filaDe('Rota').querySelector('button[aria-label="Reintentar"]')!)
    await esperar(() => aviso())
    expect(aviso()!.textContent).toContain('Ya hay una subida activa para este elemento')
    await pulsar(boton('Cerrar'))
    expect(aviso()).toBeNull()
  })

  it('si cancelar falla, lo dice con el título de la subida', async () => {
    vi.mocked(cancelUploadJob).mockRejectedValue(new Error('El trabajo ya terminó'))
    await pagina()
    await cancelarFila('Viva')
    await esperar(() => aviso())
    expect(aviso()!.textContent).toContain('No se pudo cancelar «Viva»: El trabajo ya terminó')
  })

  it('si fallan un reintento y luego una cancelación, enseña el fallo más reciente', async () => {
    vi.mocked(retryUploadJobQueued).mockRejectedValue(new Error('Ya hay una subida activa para este elemento'))
    vi.mocked(cancelUploadJob).mockRejectedValue(new Error('El trabajo ya terminó'))
    await pagina()
    await pulsar(filaDe('Rota').querySelector('button[aria-label="Reintentar"]')!)
    await esperar(() => aviso())
    await cancelarFila('Viva')
    await esperar(() => aviso()?.textContent?.includes('No se pudo cancelar') ?? false)
    expect(aviso()!.textContent).not.toContain('Ya hay una subida activa')
  })

  it('un reintento que falla tarde, después de una cancelación más reciente, no tapa su error', async () => {
    let rechazarReintento: (e: Error) => void = () => {}
    vi.mocked(retryUploadJobQueued).mockReturnValue(new Promise((_, rej) => { rechazarReintento = rej }) as never)
    vi.mocked(cancelUploadJob).mockRejectedValue(new Error('El trabajo ya terminó'))
    await pagina()
    await pulsar(filaDe('Rota').querySelector('button[aria-label="Reintentar"]')!)
    await cancelarFila('Viva')
    await esperar(() => aviso()?.textContent?.includes('No se pudo cancelar') ?? false)
    await act(async () => { rechazarReintento(new Error('Ya hay una subida activa para este elemento')) })
    await esperar(() => true)
    expect(aviso()!.textContent).toContain('No se pudo cancelar')
    expect(aviso()!.textContent).not.toContain('Ya hay una subida activa')
  })

  it('un reintento que acaba bien tarde, después de una cancelación fallida, no abre su ficha ni borra el aviso', async () => {
    let resolverReintento: (r: unknown) => void = () => {}
    vi.mocked(retryUploadJobQueued).mockReturnValue(new Promise(res => { resolverReintento = res }) as never)
    vi.mocked(cancelUploadJob).mockRejectedValue(new Error('El trabajo ya terminó'))
    await pagina()
    await pulsar(filaDe('Rota').querySelector('button[aria-label="Reintentar"]')!)
    await cancelarFila('Viva')
    await esperar(() => aviso()?.textContent?.includes('No se pudo cancelar') ?? false)
    await act(async () => { resolverReintento({ job: { id: 999 } }) })
    await esperar(() => true)
    expect(getUploadJob).not.toHaveBeenCalledWith(999)
    expect(aviso()!.textContent).toContain('No se pudo cancelar')
  })
})

describe('reintentar una de resultado incierto', () => {
  const INCIERTA = trabajo({ id: 31, status: 'failed', title: 'Incierta', media_type: 'movie', resultado_incierto: true,
    tracker_nombre: 'eMuwarez' })
  beforeEach(() => {
    vi.mocked(getUploads).mockResolvedValue([INCIERTA])
    vi.mocked(countUploads).mockResolvedValue(1)
    vi.mocked(retryUploadJobQueued).mockResolvedValue({ status: 'queued', job: null, errors: [] } as never)
  })
  const dialogo = () => document.querySelector('[role="dialog"]')

  it('pregunta antes y no reintenta si se dice que no', async () => {
    await pagina()
    await pulsar(filaDe('Incierta').querySelector('button[aria-label="Reintentar"]')!)
    expect(dialogo()!.textContent).toContain('se cortó mientras se enviaba a eMuwarez')
    await pulsar(boton('No reintentar'))
    expect(dialogo()).toBeNull()
    expect(retryUploadJobQueued).not.toHaveBeenCalled()
  })

  it('al confirmarlo reintenta con la confirmación', async () => {
    await pagina()
    await pulsar(filaDe('Incierta').querySelector('button[aria-label="Reintentar"]')!)
    await pulsar(boton('Ya lo he comprobado: reintentar'))
    expect(retryUploadJobQueued).toHaveBeenCalledWith(31, false, false, true)
    expect(dialogo()).toBeNull()
  })
})

describe('one whose torrent is already on the tracker', () => {
  it('offers no retry: the server refuses it, it is resent to qBittorrent instead', async () => {
    vi.mocked(getUploads).mockResolvedValue([
      trabajo({ id: 32, status: 'failed', title: 'Ya subida', media_type: 'movie', torrent_subido: true }),
      trabajo({ id: 33, status: 'cancelled', title: 'Cancelada tras subir', media_type: 'movie', torrent_subido: true }),
      trabajo({ id: 34, status: 'failed', title: 'Sin subir', media_type: 'movie' }),
    ])
    vi.mocked(countUploads).mockResolvedValue(3)
    await pagina()
    expect(filaDe('Ya subida').querySelector('button[aria-label="Reintentar"]')).toBeNull()
    expect(filaDe('Cancelada tras subir').querySelector('button[aria-label="Reintentar"]')).toBeNull()
    expect(filaDe('Sin subir').querySelector('button[aria-label="Reintentar"]')).not.toBeNull()
  })
})

describe('el aviso de progreso', () => {
  const avisar = async (tipo: string) => {
    vi.useFakeTimers()
    try {
      await act(async () => {
        for (const [t, cb] of vi.mocked(suscribirse).mock.calls) if (t === tipo) (cb as (a: unknown) => void)({ tipo })
        await vi.advanceTimersByTimeAsync(500)
      })
    } finally { vi.useRealTimers() }
  }

  it('pide solo las vivas y las funde en la tabla, sin la lista entera ni el recuento', async () => {
    let titulo = 'Viva al 10 %'
    const viva = () => trabajo({ id: 4, status: 'running', title: titulo, media_type: 'movie' })
    vi.mocked(getUploads).mockImplementation(async q => (q?.status ? [viva()] : [viva(), SUELTA]))
    await pagina()
    await esperar(() => filaDe('Viva al 10 %'))
    vi.mocked(getUploads).mockClear()
    vi.mocked(countUploads).mockClear()

    titulo = 'Viva al 60 %'
    await avisar('subida-progreso')
    expect(vi.mocked(getUploads).mock.calls.map(([q]) => q?.status)).toEqual(['queued,staging,preparing,running'])
    expect(countUploads).not.toHaveBeenCalled()
    await esperar(() => filaDe('Viva al 60 %'))
    expect(filaDe('Película suelta')).toBeTruthy()
  })

  it('sin ninguna viva en la tabla no pide nada', async () => {
    await pagina()
    vi.mocked(getUploads).mockClear()
    await avisar('subida-progreso')
    expect(getUploads).not.toHaveBeenCalled()
  })
})

describe('las columnas', () => {
  it('la miniatura de 28×42 pide w92 de TMDb (basta con DPR 2) y se decodifica aparte', async () => {
    vi.mocked(getUploads).mockResolvedValue([trabajo({ id: 5, title: 'Con póster', poster_url: 'https://image.tmdb.org/t/p/original/a.jpg' })])
    await pagina()
    const img = filaDe('Con póster').querySelector('img')!
    expect(img.getAttribute('src')).toBe('https://image.tmdb.org/t/p/w92/a.jpg')
    expect(img.getAttribute('decoding')).toBe('async')
  })

  it('una sola columna Fecha, relativa, con las dos fechas exactas aparte', async () => {
    await pagina()
    const cab = [...document.querySelectorAll('thead th')].map(th => th.textContent?.trim())
    expect(cab).toContain('Fecha')
    expect(cab).not.toContain('Creado')
    expect(cab).not.toContain('Finalizado')
    expect(filaDe('Película suelta').querySelector('td.sub-fecha')!.textContent).toMatch(/^hace /)
  })

  it('sin ninguna subida, el vacío lleva a Biblioteca', async () => {
    vi.mocked(getUploads).mockResolvedValue([])
    vi.mocked(countUploads).mockResolvedValue(0)
    const navegar = vi.fn()
    await montar(
      <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
        <SeccionVisible visible><UploadsPage onNavigate={navegar} /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => boton('Ir a Biblioteca'))
    expect(texto()).not.toContain('preflight')
    await pulsar(boton('Ir a Biblioteca'))
    expect(navegar).toHaveBeenCalledWith('library')
  })
})

describe('lista virtualizada pasadas las 50', () => {
  const muchas = (n: number) => Array.from({ length: n }, (_, i) =>
    trabajo({ id: 1000 + i, title: `Subida ${i}`, media_type: 'movie', created_at: `2026-11-04T10:${String(i % 60).padStart(2, '0')}:00` }))
  const pintadas = () => document.querySelectorAll('tbody tr.sub-tarjeta').length

  it('con 50 o menos se pinta entera', async () => {
    vi.mocked(getUploads).mockResolvedValue(muchas(50))
    vi.mocked(countUploads).mockResolvedValue(50)
    await pagina()
    expect(pintadas()).toBe(50)
    expect(document.querySelector('tr.fila-hueco')).toBeNull()
  })

  it('con más de 50 solo pinta lo que se ve, y cada subida con sus intentos anteriores en su bloque', async () => {
    const lista = muchas(80)
    lista[0] = trabajo({ ...lista[0], status: 'failed', retry_of_job_id: 999, retry_count: 1, created_at: '2026-11-05T10:00:00' })
    lista.push(trabajo({ id: 999, status: 'failed', title: 'Subida 0', media_type: 'movie', created_at: '2026-11-01T10:00:00' }))
    vi.mocked(getUploads).mockResolvedValue(lista)
    vi.mocked(countUploads).mockResolvedValue(81)
    await pagina()
    expect(pintadas()).toBeGreaterThan(0)
    expect(pintadas()).toBeLessThan(30)
    expect(document.querySelector('tr.fila-hueco')).not.toBeNull()
    await pulsar(document.querySelector('.sub-toggle-reintentos')!)
    const bloque = document.querySelector('tr.sub-fila-antigua')!.closest('tbody')!
    expect([...bloque.querySelectorAll('tr')].map(tr => tr.classList.contains('sub-fila-antigua'))).toEqual([false, true])
  })
})

describe('cancelar desde el detalle de una subida', () => {
  it('si falla, lo dice en el detalle y al volver a la lista no queda un aviso viejo', async () => {
    const VIVA = trabajo({ id: 22, status: 'running', title: 'Viva', media_type: 'movie' })
    vi.mocked(getUploads).mockResolvedValue([VIVA])
    vi.mocked(countUploads).mockResolvedValue(1)
    vi.mocked(getUploadJob).mockResolvedValue({ ...VIVA, display_title: 'Viva' })
    vi.mocked(cancelUploadJob).mockRejectedValue(new Error('El trabajo ya terminó'))
    await pagina()
    await pulsar(filaDe('Viva').querySelector('.sub-titulo')!)
    await esperar(() => document.querySelector('.dsub-resultado, .dsub-cabecera, [class*="dsub"]') !== null)
    const cancelar = [...document.querySelectorAll<HTMLButtonElement>('button')].find(b => b.textContent?.trim() === 'Cancelar')!
    await pulsar(cancelar)
    const confirmar = [...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find(b => /Cancelar subida|Sí, cancelar|Cancelar la subida/.test(b.textContent ?? ''))
    if (confirmar) await pulsar(confirmar)
    await esperar(() => texto().includes('No se pudo cancelar'))
    await pulsar(boton('Volver') ?? [...document.querySelectorAll<HTMLButtonElement>('button')].find(b => /Volver|Subidas/.test(b.getAttribute('aria-label') ?? b.textContent ?? ''))!)
    await esperar(() => document.querySelectorAll('tbody tr').length > 0)
    expect(document.querySelector('.sub-seccion [role="alert"]')).toBeNull()
  })
})

describe('«Ver el lote» desde el detalle de una subida', () => {
  it('cierra el detalle y filtra la tabla por su lote', async () => {
    vi.mocked(getUploadJob).mockResolvedValue({ ...TANDA, display_title: 'Serie (2024) - S01E01' })
    await pagina()
    await pulsar(filaDe('Serie - S01E01').querySelector('.sub-titulo')!)
    await esperar(() => texto().includes('Parte de un lote de 3'))
    await pulsar(boton('Ver el lote'))
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    await esperar(() => banner())
    expect(document.querySelector('.page-title')?.textContent).toBe('Subidas')
  })
})

describe('las capturas caídas en el detalle abierto desde la lista', () => {
  // Opening a detail puts its id in the address; the next test starts from the list again.
  afterEach(() => { window.history.replaceState(null, '', '/') })

  it('trae sus recuentos del detalle y los pide otra vez cuando la comprobación cambia esa subida', async () => {
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta', capturas_caidas: 2, capturas_total: 6 })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('.sub-titulo')!)
    await esperar(() => document.querySelector('.dsub-capturas-caidas')?.textContent?.startsWith('2 de 6') ?? false)
    const llamadas = vi.mocked(suscribirse).mock.calls.filter(([tipo]) => tipo === 'capturas-comprobadas')
    const oyente = llamadas[llamadas.length - 1][1]
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta', capturas_caidas: 0, capturas_total: 6 })
    const antes = vi.mocked(getUploadJob).mock.calls.length
    await act(async () => { oyente({ tipo: 'capturas-comprobadas', job_ids: [99] }) })
    // Past the hook's grouping delay: a reload the event had scheduled would have happened by now.
    await act(async () => { await new Promise(r => setTimeout(r, 500)) })
    expect(vi.mocked(getUploadJob).mock.calls.length).toBe(antes)
    await act(async () => { oyente({ tipo: 'capturas-comprobadas', job_ids: [SUELTA.id] }) })
    await esperar(() => document.querySelector('.dsub-capturas-caidas') === null)
  })

  it('los pide otra vez cuando vuelve el canal de avisos, por si se perdió uno', async () => {
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta', capturas_caidas: 2, capturas_total: 6 })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('.sub-titulo')!)
    await esperar(() => document.querySelector('.dsub-capturas-caidas') !== null)
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta', capturas_caidas: 0, capturas_total: 6 })
    const canal = vi.mocked(observarCanal).mock.calls.map(([cb]) => cb)
    await act(async () => { canal.forEach(cb => cb(false, false)) })
    await act(async () => { canal.forEach(cb => cb(true, false)) })
    await esperar(() => document.querySelector('.dsub-capturas-caidas') === null)
  })
})

describe('el lote recién encolado desde Biblioteca', () => {
  afterEach(() => { sessionStorage.clear() })

  it('al entrar, la tabla sale filtrada por él y la marca se gasta', async () => {
    sessionStorage.setItem('emuwarez_open_lote', LOTE)
    await pagina()
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    await esperar(() => banner()?.textContent?.includes('Lote de 3 subidas'))
    expect(sessionStorage.getItem('emuwarez_open_lote')).toBeNull()
  })

  it('con Subidas ya abierta, el aviso de la campana también la filtra por el lote', async () => {
    await pagina()
    await esperar(() => ultimaPeticion() !== undefined)
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    sessionStorage.setItem('emuwarez_open_lote', LOTE)
    await act(async () => { window.dispatchEvent(new CustomEvent('emuwarez:open-lote', { detail: LOTE })) })
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    await esperar(() => banner()?.textContent?.includes('Lote de 3 subidas'))
    expect(sessionStorage.getItem('emuwarez_open_lote')).toBeNull()
  })

  it('un lote_id que no tiene la forma de uno no filtra nada', async () => {
    sessionStorage.setItem('emuwarez_open_lote', 'no-es-un-lote')
    await pagina()
    expect(ultimaPeticion()?.lote_id).toBeUndefined()
    expect(sessionStorage.getItem('emuwarez_open_lote')).toBeNull()
  })
})

describe('el aviso «Sin trailer»', () => {
  const SIN = trabajo({
    id: 11, title: 'Platos Sucios - Temporada 6', media_type: 'season', trailer_estado: 'falta',
    result_url: 'https://emu-warez.com/torrents/4821',
  })
  const CON = trabajo({ id: 12, title: 'Con tráiler', media_type: 'movie', trailer_estado: 'incluido' })
  const sinTrailerBanner = () => document.querySelector('.sub-trailer-banner')

  it('sin ninguna pendiente no hay banner ni chapa', async () => {
    vi.mocked(getUploads).mockResolvedValue([CON])
    await pagina()
    expect(sinTrailerBanner()).toBeNull()
    expect(document.querySelector('.sub-trailer-chip')).toBeNull()
  })

  it('el banner dice cuántas hay y la fila lleva la chapa que abre la edición en eMuwarez', async () => {
    vi.mocked(getUploads).mockResolvedValue([SIN, CON])
    vi.mocked(contarSinTrailer).mockResolvedValue(1)
    await pagina()
    expect(sinTrailerBanner()?.textContent).toContain('1 subida sin trailer')
    const chapa = filaDe('Platos Sucios - Temporada 6').querySelector<HTMLAnchorElement>('a.sub-trailer-chip')
    expect(chapa?.textContent).toContain('Sin trailer')
    expect(chapa?.href).toBe('https://emu-warez.com/torrents/4821/edit')
    expect(filaDe('Con tráiler').querySelector('.sub-trailer-chip')).toBeNull()
  })

  it('«Ver solo estas» pide al servidor solo las que no tienen tráiler, y «Ver todas» lo quita', async () => {
    vi.mocked(getUploads).mockImplementation(async q => (q?.sin_trailer ? [SIN] : [SIN, CON]))
    vi.mocked(contarSinTrailer).mockResolvedValue(3)
    await pagina()
    expect(sinTrailerBanner()?.textContent).toContain('3 subidas sin trailer')
    await pulsar(boton('Ver solo estas')!)
    await esperar(() => ultimaPeticion()?.sin_trailer === true)
    expect(ultimoRecuento()?.sin_trailer).toBe(true)
    await esperar(() => document.querySelectorAll('tbody tr').length === 1)
    await pulsar(boton('Ver todas')!)
    await esperar(() => !ultimaPeticion()?.sin_trailer)
  })

  it('«Ver el lote» con «Ver solo estas» puesto enseña el lote entero, sin ese filtro', async () => {
    const SIN_EN_LOTE = { ...SIN, lote_id: LOTE, lote_total: 3 }
    vi.mocked(getUploads).mockImplementation(async q => (q?.lote_id ? [SIN_EN_LOTE, TANDA] : q?.sin_trailer ? [SIN_EN_LOTE] : [SIN_EN_LOTE, CON]))
    vi.mocked(contarSinTrailer).mockResolvedValue(3)
    vi.mocked(getUploadJob).mockResolvedValue({ ...SIN_EN_LOTE, display_title: 'Platos Sucios (2024) - Temporada 6' })
    await pagina()
    await pulsar(boton('Ver solo estas')!)
    await esperar(() => ultimaPeticion()?.sin_trailer === true)
    await pulsar(filaDe('Platos Sucios - Temporada 6').querySelector('.sub-titulo')!)
    await esperar(() => boton('Ver el lote'))
    await pulsar(boton('Ver el lote')!)
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    expect(ultimaPeticion()?.sin_trailer).toBeFalsy()
    expect(ultimoRecuento()?.sin_trailer).toBeFalsy()
  })
})

describe('«Subir también a…»', () => {
  const NOBS = { id: 'nobs', nombre: 'N.O.B.S' }
  afterEach(() => {
    vi.mocked(fetchTrackersParaSubir).mockImplementation(async () => [])
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [], subidas: [] })
    // Abrir la ficha deja /uploads/<id> en la URL, y la página siguiente la abriría al montarse.
    window.history.replaceState(null, '', '/')
  })

  it('al abrir desde la lista una subida completada, la ficha ofrece los trackers que trae el GET de esa subida', async () => {
    // La fila de la lista no lleva `subir_tambien_a`: solo el GET de una.
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)', subir_tambien_a: [NOBS] })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('.sub-titulo')!)
    await esperar(() => boton('Subir también a N.O.B.S'))
  })

  it('la ficha abierta desde la lista enseña también los avisos que trae el GET de esa subida', async () => {
    const aviso = 'Milnueve ya tiene uno igual o mejor.'
    vi.mocked(getUploadJob).mockResolvedValue({
      ...SUELTA, display_title: 'Película suelta (2024)', subir_tambien_a: [NOBS], subir_tambien_avisos: [aviso],
    })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('.sub-titulo')!)
    await esperar(() => texto().includes(aviso))
  })

  it('el botón de la lista aparece al volver a Subidas tras poner la clave en Configuración, sin recargar', async () => {
    let fijarVisible: (v: boolean) => void = () => {}
    function Seccion() {
      const [visible, setVisible] = useState(true)
      fijarVisible = setVisible
      return <SeccionVisible visible={visible}><UploadsPage onNavigate={vi.fn()} /></SeccionVisible>
    }
    await montar(
      <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
        <Seccion />
      </SyncContext.Provider>,
    )
    await esperar(() => document.querySelectorAll('tbody tr').length > 0)
    expect(boton('Subir también a otros trackers')).toBeUndefined()
    // A Configuración (la sección se queda montada y oculta), se pone la clave de N.O.B.S y se vuelve.
    await act(async () => { fijarVisible(false) })
    vi.mocked(fetchTrackersParaSubir).mockImplementation(async () => [{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    await act(async () => { fijarVisible(true) })
    await esperar(() => boton('Subir también a otros trackers'))
    expect(fetchTrackersParaSubir).toHaveBeenCalledTimes(2)
  })

  it('with only eMuwarez to upload to, the buttons show when you have uploads on a tracker that is closed or paused', async () => {
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }])
    await pagina()
    await esperar(() => vi.mocked(uploadsForOtherTrackers).mock.calls.length > 0)
    expect(boton('Subidas hechas fuera')).toBeUndefined()
    await desmontar()
    vi.mocked(uploadsForOtherTrackers).mockResolvedValueOnce(true)
    await pagina()
    await esperar(() => boton('Subidas hechas fuera') && boton('Subir también a otros trackers'))
  })

  it('opens the native view from the cached list and refreshes it without a dialog', async () => {
    window.history.replaceState(null, '', '/uploads?status=completed')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    const report = { trackers: [NOBS], subidas: [
      { job_id: SUELTA.id!, title: 'Cached copy', nombre: 'P.mkv', result_url: null, finished_at: null,
        poster_url: 'https://image.tmdb.org/t/p/original/poster.jpg', origen: { id: 'emu', nombre: 'eMuwarez' }, trackers: [NOBS] },
    ] }
    vi.mocked(getSubirTambien).mockResolvedValue(report)
    await pagina()
    const badge = await esperar(() => document.querySelector('.st-contador'))
    const pending = diferida<typeof report>()
    vi.mocked(getSubirTambien).mockReturnValue(pending.promesa)
    await pulsar(badge.closest('button')!)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(document.activeElement?.textContent).toBe('Subir también a otros trackers')
    expect(texto()).toContain('Cached copy')
    expect(document.querySelector('.st-refresh-status[role="status"]')?.textContent).toBe('Actualizando…')
    expect(document.querySelector('.st-poster img')?.getAttribute('src')).toContain('/w92/poster.jpg')

    await act(async () => { pending.resolver({ trackers: [NOBS], subidas: [] }) })
    expect(document.querySelector('.st-empty')?.textContent).toBe('No hay subidas completadas que falten en otro tracker.')
    expect(texto()).not.toContain('Cached copy')
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => boton('Subir también a otros trackers'))
    expect(window.location.search).toBe('?status=completed')
    expect(document.activeElement).toBe(boton('Subir también a otros trackers'))
    window.history.forward()
    await esperar(() => document.querySelector('#st-view-title'))
    expect(new URLSearchParams(window.location.search).get('crosspost')).toBe('all')
  })

  it('opening the queued batch returns to the list history entry, not a duplicate', async () => {
    window.history.replaceState(null, '', '/library')
    window.history.pushState(null, '', '/uploads?status=completed')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    const report = { trackers: [NOBS], subidas: [
      { job_id: SUELTA.id!, title: 'Source copy', nombre: 'P.mkv', result_url: null, finished_at: null,
        origen: { id: 'emu', nombre: 'eMuwarez' }, trackers: [NOBS] },
    ] }
    let posted = false
    vi.mocked(getSubirTambien).mockImplementation(async () => posted ? { ...report, subidas: [] } : report)
    vi.mocked(subirTambien).mockImplementation(async () => {
      posted = true
      return { lote_id: LOTE, encolados: 1, saltados: 0,
        resultados: [{ job_id: SUELTA.id!, tracker: 'nobs', status: 'queued', nuevo_job_id: 50, motivo: null }] }
    })
    await pagina()
    const badge = await esperar(() => document.querySelector('.st-contador'))
    await pulsar(badge.closest('button')!)
    await pulsar(await esperar(() => document.querySelector('input[aria-label="Subir también «Source copy»"]')))
    await esperar(() => boton('Subir 1 subida')?.getAttribute('aria-disabled') === 'false')
    await pulsar(boton('Subir 1 subida'))
    await pulsar(await esperar(() => boton('Ver el lote')))
    await esperar(() => vi.mocked(getUploads).mock.calls.some(([query]) => query?.lote_id === LOTE))
    expect(window.location.pathname + window.location.search).toBe('/uploads')

    window.history.back()
    await esperar(() => window.location.pathname === '/library')
  })

  const report = (n = 1) => ({ trackers: [NOBS], subidas: Array.from({ length: n }, (_, i) => ({
    job_id: 100 + i, title: `Copy ${i}`, nombre: `C${i}.mkv`, result_url: null, finished_at: null,
    origen: { id: 'emu', nombre: 'eMuwarez' }, trackers: [NOBS] })) })
  const openView = async () => {
    const badge = await esperar(() => document.querySelector('.st-contador'))
    await pulsar(badge.closest('button')!)
  }

  it('sends only once the list has been read again since the view opened', async () => {
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockResolvedValue(report())
    await pagina()
    await esperar(() => document.querySelector('.st-contador'))
    const pending = diferida<ReturnType<typeof report>>()
    vi.mocked(getSubirTambien).mockReturnValue(pending.promesa)
    await openView()
    await pulsar(document.querySelector('input[aria-label="Subir también «Copy 0»"]')!)
    expect(boton('Subir 1 subida')?.getAttribute('aria-disabled')).toBe('true')
    await act(async () => { pending.resolver(report()) })
    expect(boton('Subir 1 subida')?.getAttribute('aria-disabled')).toBe('false')
  })

  it('leaving the view while it sends keeps sending and says over the list what failed', async () => {
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockResolvedValue(report(60))
    const first = diferida<Awaited<ReturnType<typeof subirTambien>>>()
    const second = diferida<Awaited<ReturnType<typeof subirTambien>>>()
    vi.mocked(subirTambien).mockReset()
    vi.mocked(subirTambien).mockReturnValueOnce(first.promesa).mockReturnValueOnce(second.promesa)
    await pagina()
    await openView()
    await esperar(() => document.querySelector('.st-refresh-status') == null)
    await pulsar(document.querySelector('input[aria-label="Marcar todas las que se ven"]')!)
    await pulsar(boton('Subir 60 subidas'))
    await act(async () => { window.history.back() })
    const notice = await esperar(() => document.querySelector('[data-testid="also-upload-notice"]'))
    expect(notice.textContent).toContain('Encolando… 0 de 60')

    await act(async () => { first.resolver({ lote_id: LOTE, encolados: 50, saltados: 0, resultados: [] }) })
    expect(notice.textContent).toContain('Encolando… 50 de 60')
    expect(vi.mocked(subirTambien).mock.calls[1][2]).toBe(LOTE)
    await act(async () => { second.rechazar(new Error('Sin conexión')) })
    expect(notice.textContent).toContain('✗ Sin conexión')
    expect(notice.textContent).toContain('50 en cola')

    await pulsar(boton('Ver el resultado'))
    expect(document.querySelector('.st-view')?.textContent).toContain('✗ Sin conexión')
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.querySelector('table .sub-titulo'))
    expect(document.querySelector('[data-testid="also-upload-notice"]')).toBeNull()
  })

  it('a send that ends after the filter changed reloads the list with that filter', async () => {
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockResolvedValue(report())
    const posted = diferida<Awaited<ReturnType<typeof subirTambien>>>()
    vi.mocked(subirTambien).mockReset()
    vi.mocked(subirTambien).mockReturnValue(posted.promesa)
    await pagina()
    await openView()
    await esperar(() => document.querySelector('.st-refresh-status') == null)
    await pulsar(document.querySelector('input[aria-label="Subir también «Copy 0»"]')!)
    await pulsar(boton('Subir 1 subida'))
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.querySelector('[data-testid="also-upload-notice"]'))
    await act(async () => {  // Back/Forward to the list with another filter
      window.history.pushState(null, '', '/uploads?status=failed')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => vi.mocked(getUploads).mock.lastCall?.[0]?.status === 'failed')
    const before = vi.mocked(getUploads).mock.calls.length
    await act(async () => { posted.resolver({ lote_id: null, encolados: 1, saltados: 0, resultados: [] }) })
    await esperar(() => vi.mocked(getUploads).mock.calls.length > before)
    expect(vi.mocked(getUploads).mock.calls.slice(before).some(([q]) => q?.status === 'failed')).toBe(true)
  })

  it('the bell opens a batch from the view without bringing back the filter of the list', async () => {
    window.history.replaceState(null, '', '/uploads?status=completed')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockResolvedValue(report())
    await pagina()
    await openView()
    await act(async () => {  // what NotificationBell does
      window.dispatchEvent(new CustomEvent('emuwarez:open-lote', { detail: LOTE }))
      window.history.pushState({}, '', '/uploads')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await act(async () => { await new Promise(r => setTimeout(r, 30)) })
    expect(document.querySelector('.st-view')).toBeNull()
    expect(window.location.pathname + window.location.search).toBe('/uploads')
    expect(vi.mocked(getUploads).mock.lastCall?.[0]).toMatchObject({ lote_id: LOTE })
  })

  const EXTERNAL: Awaited<ReturnType<typeof getExternalUploads>> = {
    qbit_available: true, message: null, sources: [], targets: [NOBS], ready_by_target: { nobs: 1 }, notices: [],
    rows: [{ source: 'emu', torrent_id: 7, name: 'Fuera 2020', size: 1, url: 'https://emu/torrents/7', state: 'ready', reason: null,
      hash: null, path: null, item_id: 3, item_title: 'Fuera', item_type: 'movie', match: 'm1',
      destinations: [{ tracker: 'nobs', state: 'possible', text: null }] }],
  }

  it('«Subidas hechas fuera» is a view with its own address: Back returns to its button and nothing is read with the list', async () => {
    window.history.replaceState(null, '', '/uploads?status=completed')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getExternalUploads).mockResolvedValue(EXTERNAL)
    await pagina()
    await pulsar(await esperar(() => boton('Subidas hechas fuera')))
    await esperar(() => texto().includes('Fuera 2020'))
    expect(vi.mocked(getExternalUploads)).toHaveBeenCalledTimes(1)
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(new URLSearchParams(window.location.search).get('crosspost')).toBe('external')
    await act(async () => { window.history.back() })
    await esperar(() => document.activeElement === boton('Subidas hechas fuera'))
    expect(window.location.search).toBe('?status=completed')

    // Again, with the last list on screen while it is read: nothing goes until that reading arrives.
    const pending = diferida<typeof EXTERNAL>()
    vi.mocked(getExternalUploads).mockReturnValue(pending.promesa)
    await act(async () => { window.history.forward() })
    await pulsar(await esperar(() => document.querySelector('input[aria-label="Subir también «Fuera 2020»"]')))
    expect(boton('Hacer 1 subida')?.getAttribute('aria-disabled')).toBe('true')
    await act(async () => { pending.resolver(EXTERNAL) })
    expect(boton('Hacer 1 subida')?.getAttribute('aria-disabled')).toBe('false')
  })

  it('reads the list again when the server finds out more about its seasons, only while it is open', async () => {
    window.history.replaceState(null, '', '/uploads?status=completed')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getExternalUploads).mockResolvedValue(EXTERNAL)
    await pagina()
    // The hook subscribes once and always calls the latest callback.
    const subscriptions = vi.mocked(suscribirse).mock.calls.filter(([type]) => type === 'subidas-externas')
    const listener = subscriptions[subscriptions.length - 1][1]
    const push = async () => {
      await act(async () => { listener({ tipo: 'subidas-externas' }) })
      await act(async () => { await new Promise(r => setTimeout(r, 500)) })  // past the hook's grouping delay
    }
    await push()
    expect(vi.mocked(getExternalUploads)).not.toHaveBeenCalled()
    await pulsar(await esperar(() => boton('Subidas hechas fuera')))
    await esperar(() => texto().includes('Fuera 2020'))
    await push()
    expect(vi.mocked(getExternalUploads)).toHaveBeenCalledTimes(2)
    // The channel connects for the first time with the view open: the event may have gone before.
    const channel = vi.mocked(observarCanal).mock.calls.map(([cb]) => cb)
    await act(async () => { channel.forEach(cb => cb(true, true)) })
    expect(vi.mocked(getExternalUploads)).toHaveBeenCalledTimes(3)
  })

  it('opened from a link, and left while it sends, says over the list how it ended', async () => {
    window.history.replaceState(null, '', '/uploads?crosspost=external')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getExternalUploads).mockResolvedValue(EXTERNAL)
    const posted = diferida<Awaited<ReturnType<typeof alsoUploadExternal>>>()
    vi.mocked(alsoUploadExternal).mockReturnValue(posted.promesa)
    await pagina(false)
    await pulsar(await esperar(() => document.querySelector('input[aria-label="Subir también «Fuera 2020»"]')))
    await pulsar(boton('Hacer 1 subida'))
    await pulsar(boton('Volver a Subidas'))
    const notice = await esperar(() => document.querySelector('[data-testid="also-upload-notice"]'))
    expect(notice.textContent).toContain('Subidas hechas fuera')
    expect(notice.textContent).toContain('Encolando… 0 de 1')
    const before = vi.mocked(getUploads).mock.calls.length
    await act(async () => { posted.resolver({ lote_id: null, encolados: 1, saltados: 0,
      resultados: [{ source: 'emu', torrent_id: 7, tracker: 'nobs', status: 'queued', job_id: 8, nuevo_job_id: 9, motivo: null }] }) })
    await esperar(() => vi.mocked(getUploads).mock.calls.length > before)
    expect(notice.textContent).toContain('1 en cola')
    // The view is closed: its list waits for the next opening.
    expect(vi.mocked(getExternalUploads)).toHaveBeenCalledTimes(1)
  })

  it('an outcome that arrives with the other cross-post view open is still said after closing that one', async () => {
    window.history.replaceState(null, '', '/uploads?crosspost=external')
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getExternalUploads).mockResolvedValue(EXTERNAL)
    vi.mocked(getSubirTambien).mockResolvedValue(report())
    const posted = diferida<Awaited<ReturnType<typeof alsoUploadExternal>>>()
    vi.mocked(alsoUploadExternal).mockReturnValue(posted.promesa)
    await pagina(false)
    await pulsar(await esperar(() => document.querySelector('input[aria-label="Subir también «Fuera 2020»"]')))
    await pulsar(boton('Hacer 1 subida'))
    await pulsar(boton('Volver a Subidas'))
    await openView()
    await act(async () => { posted.resolver({ lote_id: null, encolados: 0, saltados: 1,
      resultados: [{ source: 'emu', torrent_id: 7, tracker: 'nobs', status: 'blocked', job_id: null, nuevo_job_id: null, motivo: 'No' }] }) })
    await pulsar(boton('Volver a Subidas'))
    const notice = await esperar(() => document.querySelector('[data-testid="also-upload-notice"]'))
    expect(notice.textContent).toContain('Subidas hechas fuera')
  })

  it('loads a direct cross-post link without a cache, then shows an error and retry', async () => {
    window.history.replaceState(null, '', '/uploads?crosspost=all')
    const pending = diferida<Awaited<ReturnType<typeof getSubirTambien>>>()
    vi.mocked(fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockReturnValue(pending.promesa)
    await pagina(false)
    expect(texto()).toContain('Cargando…')
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    await act(async () => { pending.rechazar(new Error('Sin conexión')) })
    expect(document.querySelector('[role="alert"]')?.textContent).toBe('Sin conexión')

    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [NOBS], subidas: [] })
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('No hay subidas completadas que falten en otro tracker.'))

    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.activeElement === boton('Subir también a otros trackers'))
  })

  it('la fila que se puede subir a otro tracker lleva un botón que abre la vista con ella marcada', async () => {
    vi.mocked(fetchTrackersParaSubir).mockImplementation(async () => [{ id: 'emu', nombre: 'eMuwarez' }, NOBS])
    vi.mocked(getSubirTambien).mockResolvedValue({ trackers: [NOBS], subidas: [
      { job_id: SUELTA.id!, title: 'Película suelta', nombre: 'P.mkv', result_url: null, finished_at: null,
        origen: { id: 'emu', nombre: 'eMuwarez' }, trackers: [NOBS] },
    ] })
    await pagina()
    const enFila = (titulo: string) => filaDe(titulo).querySelector('[aria-label="Subir también a otro tracker"]')
    await esperar(() => enFila('Película suelta'))
    expect(enFila('Serie - S01E01')).toBeNull()

    await pulsar(enFila('Película suelta') as HTMLElement)

    await esperar(() => boton('Subir 1 subida'))

    // Back to the row it was opened from, not to the top of the page.
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.activeElement?.getAttribute('href') === `/uploads/${SUELTA.id}`)
  })
})

describe('las subidas de una serie', () => {
  const T1 = trabajo({ id: 11, title: 'Serie - Temporada 1', media_type: 'season', serie_id: 7, serie_titulo: 'Serie' })
  const T2 = trabajo({ id: 12, title: 'Serie - Temporada 2', media_type: 'season', status: 'queued', serie_id: 7, serie_titulo: 'Serie' })

  it('van plegadas bajo la fila de la serie, que dice cuántas hay en cada estado, y se despliegan al pulsarla', async () => {
    vi.mocked(getUploads).mockResolvedValue([T1, T2, SUELTA])
    await pagina()
    const fila = document.querySelector('tr.sub-fila-serie')!
    expect(fila.textContent).toContain('Serie')
    expect(fila.textContent).toContain('2 subidas')
    expect(filaDe('Serie - Temporada 1')).toBeUndefined()
    expect(filaDe('Película suelta')).toBeDefined()

    await pulsar(fila.querySelector('button') ?? undefined)
    expect(filaDe('Serie - Temporada 1').className).toContain('sub-de-serie')
    expect(filaDe('Serie - Temporada 2')).toBeDefined()
    expect(fila.querySelector('button')!.getAttribute('aria-expanded')).toBe('true')
  })

  it('una sola subida de una serie no se pliega', async () => {
    vi.mocked(getUploads).mockResolvedValue([T1, SUELTA])
    await pagina()
    expect(document.querySelector('tr.sub-fila-serie')).toBeNull()
    expect(filaDe('Serie - Temporada 1')).toBeDefined()
  })
})

describe('the whole row opens what it stands for', () => {
  afterEach(() => { window.history.replaceState(null, '', '/') })

  it('a click anywhere on an upload\'s row opens its detail; one on its actions or chips does not', async () => {
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)' })
    await pagina()
    // A row action does its own thing (Borrar asks first) and doesn't open the detail under the dialog.
    await pulsar(filaDe('Película suelta').querySelector<HTMLElement>('button[aria-label="Borrar"]')!)
    expect(document.querySelector('[role="dialog"]')).not.toBeNull()
    expect(document.querySelector('.dsub-resultado')).toBeNull()
    await pulsar(boton('Cancelar'))
    // The batch chip filters the list instead.
    await pulsar(filaDe('Serie - S01E01').querySelector<HTMLElement>('.sub-lote-chip')!)
    await esperar(() => ultimaPeticion()?.lote_id === LOTE)
    expect(document.querySelector('.dsub-resultado')).toBeNull()
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    await pulsar(boton('Quitar filtro'))
    await esperar(() => filaDe('Película suelta'))
    // The date cell is plain text: the row takes the click.
    await pulsar(filaDe('Película suelta').querySelector<HTMLElement>('td.sub-fecha')!)
    await esperar(() => document.querySelector('.dsub-resultado'))
    expect(window.location.pathname).toBe('/uploads/3')
  })

  it('only the row\'s main action shows its name; Borrar is an icon with its name in aria-label', async () => {
    vi.mocked(getUploads).mockResolvedValue([
      trabajo({ id: 9, status: 'failed', title: 'Rota', media_type: 'movie' }),
      trabajo({ id: 10, status: 'running', title: 'Viva', media_type: 'movie' }),
    ])
    await pagina()
    const visibleLabels = (title: string) => [...filaDe(title).querySelectorAll('.sub-accion .sub-action-label')].map(s => s.textContent)
    expect(visibleLabels('Rota')).toEqual(['Reintentar'])
    expect(visibleLabels('Viva')).toEqual(['Cancelar'])
    const deleteButton = filaDe('Rota').querySelector('button[aria-label="Borrar"]')!
    expect(deleteButton.textContent).toBe('')
    expect(deleteButton.querySelector('svg')).not.toBeNull()
  })

  it('a click on a folded series\' row unfolds it, like its count chip', async () => {
    const T1 = trabajo({ id: 11, title: 'Serie - Temporada 1', media_type: 'season', serie_id: 7, serie_titulo: 'Serie' })
    const T2 = trabajo({ id: 12, title: 'Serie - Temporada 2', media_type: 'season', status: 'queued', serie_id: 7, serie_titulo: 'Serie' })
    vi.mocked(getUploads).mockResolvedValue([T1, T2, SUELTA])
    await pagina()
    const fila = document.querySelector('tr.sub-fila-serie')!
    await pulsar(fila.querySelector<HTMLElement>('td.sub-celda-estado')!)
    expect(fila.querySelector('button')!.getAttribute('aria-expanded')).toBe('true')
    expect(filaDe('Serie - Temporada 1')).toBeDefined()
    await pulsar(fila.querySelector<HTMLElement>('.sub-titulo')!)
    expect(fila.querySelector('button')!.getAttribute('aria-expanded')).toBe('false')
  })
})

describe('the state filter as chips, with a summary above the list', () => {
  const RUNNING = trabajo({ id: 41, status: 'running', title: 'Viva', media_type: 'movie' })
  const QUEUED = trabajo({ id: 42, status: 'queued', title: 'Esperando', media_type: 'movie' })
  const FAILED = trabajo({ id: 43, status: 'failed', title: 'Rota', media_type: 'movie' })
  const stateChips = () => [...document.querySelectorAll<HTMLButtonElement>('[role="radiogroup"] [role="radio"]')]
  const checkedChip = () => stateChips().find(c => c.getAttribute('aria-checked') === 'true')!
  beforeEach(() => {
    vi.mocked(getUploads).mockImplementation(async q => (q?.status === 'failed' ? [FAILED] : [RUNNING, QUEUED, FAILED, SUELTA]))
  })
  afterEach(() => { window.history.replaceState(null, '', '/') })

  it('one group, one Tab stop, the chosen chip with a tick; a chip asks the server and «Todos» clears it', async () => {
    window.history.replaceState(null, '', '/uploads')
    await pagina()
    const group = document.querySelector('[role="radiogroup"]')!
    expect(group.getAttribute('aria-label')).toBe('Estado')
    expect(checkedChip().textContent).toBe('Todos')
    expect(stateChips().filter(c => c.tabIndex === 0)).toEqual([checkedChip()])
    expect(stateChips().filter(c => c.querySelector('svg'))).toEqual([checkedChip()])
    // No filter left in the column head.
    expect(document.querySelector('thead .hf-trigger')).toBeNull()

    await pulsar(stateChips().find(c => c.textContent === 'Fallido'))
    await esperar(() => ultimaPeticion()?.status === 'failed')
    expect(checkedChip().textContent).toBe('Fallido')
    expect(checkedChip().querySelector('svg')).not.toBeNull()
    expect(window.location.search).toBe('?status=failed')

    await pulsar(stateChips().find(c => c.textContent === 'Todos'))
    await esperar(() => ultimaPeticion()?.status === undefined)
    expect(window.location.search).toBe('')
  })

  it('the arrow keys move along the chips and choose, keeping a single Tab stop', async () => {
    await pagina()
    const all = checkedChip()
    all.focus()
    await act(async () => { all.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })) })
    // From the first one, Left wraps round to the last (Cancelado).
    expect(checkedChip().textContent).toBe('Cancelado')
    expect(document.activeElement).toBe(checkedChip())
    await esperar(() => ultimaPeticion()?.status === 'cancelled')
    await act(async () => { checkedChip().dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true })) })
    expect(checkedChip().textContent).toBe('Todos')
    expect(stateChips().filter(c => c.tabIndex === 0)).toHaveLength(1)
  })

  it('the summary counts what needs an eye and each part sets the filter; the other parts stay', async () => {
    await pagina()
    const summary = () => document.querySelector('.sub-state-summary')?.textContent
    expect(summary()).toBe('1 subiendo, 1 en cola, 1 fallida')
    await pulsar(boton('1 fallida'))
    await esperar(() => ultimaPeticion()?.status === 'failed')
    expect(checkedChip().textContent).toBe('Fallido')
    await esperar(() => filaDe('Viva') === undefined)
    expect(summary()).toBe('1 subiendo, 1 en cola, 1 fallida')
  })

  it('a state in the URL is the filter it opens with', async () => {
    window.history.replaceState(null, '', '/uploads?status=failed')
    await pagina()
    expect(checkedChip().textContent).toBe('Fallido')
    expect(vi.mocked(getUploads).mock.calls.some(([q]) => q?.status === 'failed')).toBe(true)
  })

  it('opened on ?status=failed, the summary still counts everything (one unfiltered request), marks its part and follows the search', async () => {
    window.history.replaceState(null, '', '/uploads?status=failed')
    await pagina()
    const summary = () => document.querySelector('.sub-state-summary')?.textContent
    await esperar(() => summary())
    expect(summary()).toBe('1 subiendo, 1 en cola, 1 fallida')
    // The list itself is asked filtered; the counts come from one request without the state.
    expect(vi.mocked(getUploads).mock.calls.some(([q]) => q?.status === 'failed')).toBe(true)
    expect(vi.mocked(getUploads).mock.calls.filter(([q]) => !q?.status)).toHaveLength(1)
    expect(boton('1 fallida')!.getAttribute('aria-pressed')).toBe('true')
    expect(boton('1 en cola')!.getAttribute('aria-pressed')).toBe('false')
    // Pressing the active part clears the filter, and the new count is said politely.
    await pulsar(boton('1 fallida'))
    await esperar(() => ultimaPeticion()?.status === undefined)
    expect(checkedChip().textContent).toBe('Todos')
    await esperar(() => document.querySelector('[role="status"]')?.textContent === '4 subidas')
    // Within a search the summary counts only what the search leaves, so no part promises rows its click hides.
    await escribir(document.querySelector<HTMLInputElement>('input[aria-label="Buscar subidas por título"]')!, 'Rota')
    expect(summary()).toBe('1 fallida')
    await esperar(() => document.querySelector('[role="status"]')?.textContent === '1 subida')
  })

  it('Tipo says its value, like Orden', async () => {
    window.history.replaceState(null, '', '/uploads?type=movie')
    await pagina()
    const type = document.querySelector<HTMLSelectElement>('select[aria-label="Tipo"]')!
    expect(type.selectedOptions[0].textContent).toBe('Tipo: Película')
  })

  it('with nothing uploaded there are no filters, only the empty state', async () => {
    vi.mocked(getUploads).mockResolvedValue([])
    vi.mocked(countUploads).mockResolvedValue(0)
    await montar(
      <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
        <SeccionVisible visible><UploadsPage onNavigate={vi.fn()} /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => boton('Ir a Biblioteca'))
    expect(document.querySelector('[role="radiogroup"]')).toBeNull()
    expect(document.querySelector('input[aria-label="Buscar subidas por título"]')).toBeNull()
  })
})

describe('back from a detail, the focus returns to its row', () => {
  afterEach(() => { window.history.replaceState(null, '', '/') })

  it('«Volver a Subidas» puts the focus on the title link of the row it was opened from', async () => {
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)' })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('a.sub-titulo')!)
    await esperar(() => boton('Volver a Subidas'))
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.activeElement?.matches('a.sub-titulo[href="/uploads/3"]'))
  })

  it('so does the browser\'s Back', async () => {
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)' })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('td.sub-fecha')!)
    await esperar(() => boton('Volver a Subidas'))
    window.history.replaceState(null, '', '/uploads')
    await act(async () => { window.dispatchEvent(new PopStateEvent('popstate')) })
    await esperar(() => document.activeElement?.matches('a.sub-titulo[href="/uploads/3"]'))
  })

  it('the bell opens an upload with Subidas already mounted: by its address', async () => {
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)' })
    await pagina()
    await act(async () => {
      window.history.pushState(null, '', '/uploads/3')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => boton('Volver a Subidas'))
    expect(window.location.pathname).toBe('/uploads/3')
    await pulsar(boton('Volver a Subidas'))
    await esperar(() => document.activeElement?.matches('a.sub-titulo[href="/uploads/3"]'))
  })
})

describe('a series\' count chip', () => {
  it('is named after the series as well as the count', async () => {
    const T1 = trabajo({ id: 11, title: 'Serie - Temporada 1', media_type: 'season', serie_id: 7, serie_titulo: 'Juego de tronos' })
    const T2 = trabajo({ id: 12, title: 'Serie - Temporada 2', media_type: 'season', status: 'queued', serie_id: 7, serie_titulo: 'Juego de tronos' })
    vi.mocked(getUploads).mockResolvedValue([T1, T2, SUELTA])
    await pagina()
    const toggle = document.querySelector('tr.sub-fila-serie button.sub-serie-boton')!
    const name = toggle.getAttribute('aria-labelledby')!.split(' ').map(id => document.getElementById(id)?.textContent).join(' ')
    expect(name).toBe('Juego de tronos 2 subidas')
  })
})

describe('under a state filter, a row that leaves it stays where it is', () => {
  const avisar = async (tipo: string) => {
    vi.useFakeTimers()
    try {
      await act(async () => {
        for (const [t, cb] of vi.mocked(suscribirse).mock.calls) if (t === tipo) (cb as (a: unknown) => void)({ tipo })
        await vi.advanceTimersByTimeAsync(500)
      })
    } finally { vi.useRealTimers() }
  }
  const QUEUED = trabajo({ id: 51, status: 'queued', title: 'Esperando', media_type: 'movie' })
  const OTHER = trabajo({ id: 52, status: 'queued', title: 'Otra', media_type: 'movie' })
  const GONE = trabajo({ id: 53, status: 'queued', title: 'Borrada', media_type: 'movie' })
  afterEach(() => { window.history.replaceState(null, '', '/') })

  it('with its new state and a note, the focus still on it; one that was deleted goes; another filter drops it', async () => {
    window.history.replaceState(null, '', '/uploads?status=queued')
    let started = false
    vi.mocked(getUploads).mockImplementation(async q =>
      (q?.status === 'queued' ? (started ? [OTHER] : [QUEUED, OTHER, GONE]) : q?.status ? [] : [QUEUED, OTHER, GONE]))
    vi.mocked(getUploadJob).mockImplementation(async id => {
      if (id === 53) throw new ApiClientError('No existe.', 404, null)
      return (id === 51 ? { ...QUEUED, status: 'running' } : undefined) as never
    })
    await pagina()
    const link = filaDe('Esperando').querySelector<HTMLElement>('a.sub-titulo')!
    await act(async () => { link.focus() })
    started = true
    await avisar('subida-estado')
    await esperar(() => filaDe('Esperando')?.querySelector('.sub-outside-filter'))
    expect(filaDe('Esperando').querySelector('.badge')?.textContent).toBe('Subiendo')
    expect(filaDe('Esperando').querySelector('.sub-outside-filter')!.textContent).toBe('ya no coincide con el filtro')
    expect(document.activeElement?.matches('a.sub-titulo[href="/uploads/51"]')).toBe(true)
    expect(filaDe('Borrada')).toBeUndefined()
    expect(filaDe('Otra').querySelector('.sub-outside-filter')).toBeNull()

    await pulsar([...document.querySelectorAll<HTMLButtonElement>('[role="radio"]')].find(c => c.textContent === 'Fallido'))
    await esperar(() => filaDe('Esperando') === undefined)
    expect(document.querySelector('.sub-outside-filter')).toBeNull()
  })

  it('one the list stops returning that still matches the filter (pushed out by newer ones) goes, with no note', async () => {
    window.history.replaceState(null, '', '/uploads?status=queued')
    let pushed = false
    vi.mocked(getUploads).mockImplementation(async q =>
      (q?.status === 'queued' ? (pushed ? [OTHER] : [QUEUED, OTHER]) : q?.status ? [] : [QUEUED, OTHER]))
    vi.mocked(getUploadJob).mockImplementation(async id => (id === 51 ? QUEUED : undefined) as never)
    await pagina()
    pushed = true
    await avisar('subida-estado')
    await esperar(() => filaDe('Esperando') === undefined)
    expect(document.querySelector('.sub-outside-filter')).toBeNull()
    expect(vi.mocked(getUploadJob)).toHaveBeenCalledWith(51)
  })

  it('the summary follows uploads outside the filter: a running one that ends leaves it', async () => {
    window.history.replaceState(null, '', '/uploads?status=queued')
    const RUNNING = trabajo({ id: 54, status: 'running', title: 'Viva', media_type: 'movie' })
    let done = false
    vi.mocked(getUploads).mockImplementation(async q =>
      (q?.status === 'queued' ? [QUEUED] : q?.status ? [] : [QUEUED, done ? { ...RUNNING, status: 'completed' } : RUNNING]))
    await pagina()
    const summary = () => document.querySelector('.sub-state-summary')?.textContent
    await esperar(() => summary() === '1 subiendo, 1 en cola')
    done = true
    await avisar('subida-estado')
    await esperar(() => summary() === '1 en cola')
  })

  it('Cancelar asks first for a queued upload, and «Dejarla seguir» leaves it', async () => {
    vi.mocked(getUploads).mockResolvedValue([QUEUED])
    vi.mocked(cancelUploadJob).mockResolvedValue({} as never)
    await pagina()
    await pulsar(filaDe('Esperando').querySelector('button[aria-label="Cancelar"]')!)
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('sale de la cola sin subirse')
    await pulsar(boton('Dejarla seguir'))
    expect(cancelUploadJob).not.toHaveBeenCalled()
    await pulsar(filaDe('Esperando').querySelector('button[aria-label="Cancelar"]')!)
    await pulsar(boton('Cancelar la subida'))
    expect(cancelUploadJob).toHaveBeenCalledWith(51)
  })

  it('the cancel dialog follows the live row: a queued upload that starts while it is open says so', async () => {
    let started = false
    vi.mocked(getUploads).mockImplementation(async () => [started ? { ...QUEUED, status: 'running' } : QUEUED])
    await pagina()
    await pulsar(filaDe('Esperando').querySelector('button[aria-label="Cancelar"]')!)
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('Cancelar una subida en cola')
    started = true
    await avisar('subida-estado')
    await esperar(() => document.querySelector('[role="dialog"]')?.textContent?.includes('Cancelar una subida en curso'))
  })

  it('a row whose re-read fails (not a 404) stays as it was instead of vanishing', async () => {
    window.history.replaceState(null, '', '/uploads?status=queued')
    let gone = false
    vi.mocked(getUploads).mockImplementation(async q =>
      (q?.status === 'queued' ? (gone ? [OTHER] : [QUEUED, OTHER]) : q?.status ? [] : [QUEUED, OTHER]))
    vi.mocked(getUploadJob).mockImplementation(async id => {
      if (id === 51) throw new ApiClientError('Servidor ocupado.', 503, null)
      return undefined as never
    })
    await pagina()
    gone = true
    await avisar('subida-estado')
    await esperar(() => vi.mocked(getUploadJob).mock.calls.some(([id]) => id === 51))
    await esperar(() => filaDe('Otra'))
    expect(filaDe('Esperando')).toBeDefined()
    expect(filaDe('Esperando').querySelector('.badge')?.textContent).toBe('En cola')
  })

  it('the browser\'s Back to an earlier filter in the list brings that filter back', async () => {
    window.history.replaceState(null, '', '/uploads?status=queued')
    vi.mocked(getUploads).mockResolvedValue([QUEUED])
    await pagina()
    const chosen = () => document.querySelector('[role="radio"][aria-checked="true"]')?.textContent
    await esperar(() => chosen() === 'En cola')
    window.history.replaceState(null, '', '/uploads?status=failed')
    await act(async () => { window.dispatchEvent(new PopStateEvent('popstate')) })
    await esperar(() => chosen() === 'Fallido')
    await esperar(() => ultimaPeticion()?.status === 'failed')
  })
})

describe('opening a detail', () => {
  afterEach(() => { window.history.replaceState(null, '', '/'); document.title = '' })

  it('puts the focus on its title and names the browser tab after it, until it closes', async () => {
    vi.mocked(getUploads).mockResolvedValue([TANDA, SUELTA])
    vi.mocked(getUploadJob).mockResolvedValue({ ...SUELTA, display_title: 'Película suelta (2024)' })
    await pagina()
    await pulsar(filaDe('Película suelta').querySelector('td.sub-fecha')!)
    await esperar(() => document.activeElement?.matches('h1.dsub-h1'))
    await esperar(() => document.title === 'Película suelta (2024) · Subidas · eMuwarr')
    await pulsar(boton('Volver a Subidas'))
    expect(document.title).not.toContain('Película suelta')
  })
})

describe('reads that cross', () => {
  afterEach(() => { window.history.replaceState({}, '', '/') })
  const otroFiltro = () => act(async () => {
    window.history.pushState({}, '', '/uploads?status=failed')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })

  it('an older read that fails late lays no error over the newer list', async () => {
    window.history.replaceState({}, '', '/uploads')
    const vieja = diferida<UploadJob[]>()
    vi.mocked(getUploads).mockImplementationOnce(() => vieja.promesa)
    await pagina(false)
    await otroFiltro()
    await esperar(() => document.querySelectorAll('tbody tr').length > 0)
    await act(async () => { vieja.rechazar(new Error('503')) })
    expect(texto()).not.toContain('Error al cargar los trabajos de subida.')
    expect(document.querySelectorAll('tbody tr').length).toBeGreaterThan(0)
  })

  it('an older read that ends first does not take the spinner off the newer one still on its way', async () => {
    window.history.replaceState({}, '', '/uploads?status=failed')
    const vieja = diferida<UploadJob[]>()
    const nueva = diferida<UploadJob[]>()
    vi.mocked(getUploads)
      // The filtered read asks for the unfiltered summary first, then its list.
      .mockImplementationOnce(async () => [TANDA, LOTE_DE_UNO, SUELTA])
      .mockImplementationOnce(() => vieja.promesa)
      .mockImplementationOnce(() => nueva.promesa)
    await pagina(false)
    // Back to the list without filters: a new read while the filtered one is still out.
    await act(async () => {
      window.history.pushState({}, '', '/uploads')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(texto()).toContain('Cargando Subidas…')
    await act(async () => { vieja.rechazar(new Error('503')) })
    expect(texto()).toContain('Cargando Subidas…')
    expect(texto()).not.toContain('Error al cargar los trabajos de subida.')
    await act(async () => { nueva.resolver([SUELTA]) })
    await esperar(() => document.querySelectorAll('tbody tr').length > 0)
    expect(texto()).not.toContain('Cargando Subidas…')
  })

  // A silent refresh (a push notice or the safety tick) that starts while the visible read is out.
  const refrescoSilencioso = async () => {
    vi.useFakeTimers()
    try {
      await act(async () => {
        for (const [t, cb] of vi.mocked(suscribirse).mock.calls) {
          if (t === 'subida-estado') (cb as (a: unknown) => void)({ tipo: t })
        }
        await vi.advanceTimersByTimeAsync(500)
      })
    } finally { vi.useRealTimers() }
  }

  it('a silent refresh that overtakes the visible read does not leave the spinner on an empty list', async () => {
    window.history.replaceState({}, '', '/uploads')
    const visible = diferida<UploadJob[]>()
    vi.mocked(getUploads)
      .mockImplementationOnce(() => visible.promesa)
      .mockImplementationOnce(async () => [])
    await pagina(false)
    expect(texto()).toContain('Cargando Subidas…')
    await refrescoSilencioso()
    await act(async () => { visible.resolver([]) })
    await esperar(() => !texto().includes('Cargando Subidas…'))
    expect(texto()).not.toContain('Cargando Subidas…')
  })

  it('when the visible read and a silent refresh that overtook it both fail, the error shows', async () => {
    window.history.replaceState({}, '', '/uploads')
    const visible = diferida<UploadJob[]>()
    vi.mocked(getUploads)
      .mockImplementationOnce(() => visible.promesa)
      .mockImplementationOnce(async () => { throw new Error('503') })
    await pagina(false)
    await refrescoSilencioso()
    await act(async () => { visible.rechazar(new Error('503')) })
    await esperar(() => texto().includes('Error al cargar los trabajos de subida.'))
    expect(texto()).not.toContain('Cargando Subidas…')
  })

  it('a silent refresh that overtook a visible read which then answered, and failed afterwards, shows the error', async () => {
    window.history.replaceState({}, '', '/uploads')
    const visible = diferida<UploadJob[]>()
    const silencioso = diferida<UploadJob[]>()
    vi.mocked(getUploads)
      .mockImplementationOnce(() => visible.promesa)
      .mockImplementationOnce(() => silencioso.promesa)
    await pagina(false)
    await refrescoSilencioso()
    // The visible read answers after the silent one started: its list gives way to the newer read.
    await act(async () => { visible.resolver([SUELTA]) })
    expect(texto()).not.toContain('Error al cargar los trabajos de subida.')
    await act(async () => { silencioso.rechazar(new Error('503')) })
    await esperar(() => texto().includes('Error al cargar los trabajos de subida.'))
    expect(texto()).not.toContain('Cargando Subidas…')
  })

  it('a silent refresh that fails after a visible read put its list on screen stays quiet', async () => {
    window.history.replaceState({}, '', '/uploads')
    const silencioso = diferida<UploadJob[]>()
    vi.mocked(getUploads)
      .mockImplementationOnce(async () => [SUELTA])
      .mockImplementationOnce(() => silencioso.promesa)
    await pagina(false)
    await esperar(() => document.querySelectorAll('tbody tr').length > 0)
    await refrescoSilencioso()
    await act(async () => { silencioso.rechazar(new Error('503')) })
    expect(texto()).not.toContain('Error al cargar los trabajos de subida.')
    expect(document.querySelectorAll('tbody tr').length).toBeGreaterThan(0)
  })
})
