// @vitest-environment jsdom
/**
 * Estadísticas con el servidor simulado: lo que pide al entrar y al cambiar de rango, y lo que enseña con datos,
 * sin datos, con un solo día y cuando falla.
 */
import { act, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/estadisticas', () => ({
  getEstadisticasCuenta: vi.fn(),
  // Los objetivos (ObjetivosCuenta) tienen su propia prueba: aquí, ninguno.
  getStatsTrackers: vi.fn(),
  getObjetivos: vi.fn(() => Promise.resolve({ fecha_alta: null, objetivos: [] })),
  guardarObjetivos: vi.fn(),
  // Tus subidas en eMuwarez (MisSubidasEmu) tienen su propia prueba: aquí, sin leer todavía.
  getMisSubidas: vi.fn(() => Promise.resolve({
    leido_at: null, url: 'https://emu-warez.com', torrents: [],
    totales: { subidas: 0, seeders: 0, leechers: 0, completados: 0, completados_semana: null, sin_seeders: 0 },
  })),
}))
vi.mock('../../api/dashboard', () => ({ getDashboardSummary: vi.fn() }))

import { getDashboardSummary } from '../../api/dashboard'
import { getEstadisticasCuenta, getStatsTrackers, getMisSubidas, getObjetivos } from '../../api/estadisticas'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
import type { DashboardSummaryResponse, EstadisticasCuenta, PuntoCuenta, RitmosCuenta } from '../../types/api'
import { boton, desmontar, esperar, montar, pulsar, texto } from '../../components/__tests__/dom'
import { TOUR_STEPS } from '../../tour/steps'
import { EstadisticasPage } from '../EstadisticasPage'

const pedir = vi.mocked(getEstadisticasCuenta)
const pedirResumen = vi.mocked(getDashboardSummary)
const pedirTrackers = vi.mocked(getStatsTrackers)

const resumen = (extra: Partial<DashboardSummaryResponse> = {}): DashboardSummaryResponse => ({
  library_total: 51372, available: 15861, missing: 57, uploading: 0, completed: 0, unique_content: 283,
  unique_movies: 141, unique_seasons: 142, unique_episodes: 900, uploads_completed: 14, radarr_items: 220,
  sonarr_items: 51152, last_sync_at: null, next_sync_at: null, requests_total: 322, requests_compatible: 15,
  requests_partial: 2, requests_reclaimed: 4, requests_mine: 1, ...extra,
})

const punto = (dia: string, extra: Partial<PuntoCuenta> = {}): PuntoCuenta => ({
  dia, ratio: 4.1, subido_bytes: 1024 ** 4, bajado_bytes: 300 * 1024 ** 3, bonus: 12345.5,
  buffer_bytes: 700 * 1024 ** 3, seeding: 120, leeching: 1, hit_and_runs: 0, grupo: 'Uploader', ...extra,
})

// Las diez tarjetas que tenía el Panel (biblioteca y peticiones), sin las de ritmo de la cuenta que van debajo.
const DEL_PANEL = ['biblioteca', 'peticiones'].map(g => `[aria-labelledby="est-grupo-${g}"] .stat-card`).join(', ')

const SIN_RITMOS: RitmosCuenta = { dias: 7, subido_dia: null, bajado_dia: null, bonus_hora: null }

beforeEach(() => {
  pedir.mockReset()
  pedirResumen.mockReset()
  pedirResumen.mockResolvedValue(resumen())
  pedirTrackers.mockReset()
  pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }])
})
afterEach(desmontar)

// The page inside a section that can be left and come back to without unmounting it.
async function mountSection() {
  let show: (visible: boolean) => void = () => {}
  const Section = () => {
    const [visible, setVisible] = useState(true)
    show = setVisible
    return (
      <SyncContext.Provider value={{ lastInvalidatedAt: 0 } as never}>
        <SeccionVisible visible={visible}><EstadisticasPage /></SeccionVisible>
      </SyncContext.Provider>
    )
  }
  await montar(<Section />)
  return (visible: boolean) => show(visible)
}

describe('EstadisticasPage', () => {
  it('con otro tracker con clave, se elige de cuál es la evolución y hay unas «Tus subidas» por tracker', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { hit_and_runs: 1 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('[aria-label="Tracker de la evolución"]'))
    await esperar(() => document.querySelectorAll('#est-grupo-mis-subidas, #est-grupo-mis-subidas-nobs').length === 2)
    expect(vi.mocked(getMisSubidas).mock.calls.map(c => c[0])).toEqual(expect.arrayContaining(['emu', 'nobs']))
    await pulsar(boton('N.O.B.S'))
    await esperar(() => pedir.mock.calls.some(c => c[1] === 'nobs'))
    await esperar(() => texto().includes('H&R en N.O.B.S'))
    expect(boton('N.O.B.S')!.getAttribute('aria-pressed')).toBe('true')
  })

  it('without the eMuwarez key, shows the first tracker that has one', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { hit_and_runs: 1 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('H&R en N.O.B.S'))
    expect(document.querySelector('#est-grupo-mis-subidas-nobs')).not.toBeNull()
    expect(document.querySelector('#est-grupo-mis-subidas')).toBeNull()
  })

  it('a closed eMuwarez can still be looked at, but the page opens on the tracker in use', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S', status: 'active' }, { id: 'emu', nombre: 'eMuwarez', status: 'closed' }])
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { hit_and_runs: 1 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('H&R en N.O.B.S'))
    await pulsar(boton('eMuwarez (cerrado)'))
    await esperar(() => texto().includes('Ya no se lee: la última instantánea es del'))
    expect(texto()).not.toContain('H&R en')
    expect(texto()).toContain('No se llegaron a leer antes de que eMuwarez cerrara.')
    expect(boton('eMuwarez (cerrado)')!.getAttribute('aria-pressed')).toBe('true')
  })

  it('a tracker resumed in Configuración is no longer said to be unread when coming back', async () => {
    pedirTrackers.mockResolvedValueOnce([{ id: 'emu', nombre: 'eMuwarez', status: 'paused' }])
      .mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }])
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { hit_and_runs: 1 })] })
    const show = await mountSection()
    await esperar(() => texto().includes('Ya no se lee: la última instantánea es del'))
    await act(async () => { show(false) })
    await act(async () => { show(true) })
    await esperar(() => !texto().includes('Ya no se lee: la última instantánea es del'))
    expect(texto()).toContain('H&R en eMuwarez')
  })

  it('while the next tracker loads, the figures keep the name of the one whose key was removed', async () => {
    pedirTrackers.mockResolvedValueOnce([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
      .mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    pedir.mockImplementation((_dias, id) => id === 'nobs' ? new Promise(() => {})
      : Promise.resolve({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { hit_and_runs: 1 })] }))
    const show = await mountSection()
    await esperar(() => texto().includes('H&R en eMuwarez'))
    await act(async () => { show(false) })
    await act(async () => { show(true) })
    await esperar(() => pedir.mock.calls.some(c => c[1] === 'nobs'))
    expect(texto()).toContain('H&R en eMuwarez')
    expect(texto()).not.toContain('H&R en N.O.B.S')
  })

  it('lleva el objetivo del paso «Estadísticas» del tour', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    await montar(<EstadisticasPage />)
    const paso = TOUR_STEPS.find(p => p.id === 'stats')!
    expect(paso.tab).toBe('stats')
    expect(document.querySelectorAll(paso.selector)).toHaveLength(1)
  })

  it('con datos pinta los cinco gráficos accesibles y la tabla con cifras es-ES', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02', { ratio: 4.25 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))

    expect(pedir).toHaveBeenCalledWith(90, 'emu')
    expect(document.querySelector('[aria-label="Tracker de la evolución"]')).toBeNull()  // solo eMuwarez: sin selector
    const graficos = [...document.querySelectorAll('svg[role="img"]')]
    expect(graficos.map(g => g.querySelector('title')!.textContent)).toEqual(
      ['Subido y bajado', 'Ratio', 'Bonus', 'Buffer', 'Seeding y leeching'])
    expect(document.body.textContent).not.toContain('H&R en eMuwarez')  // sin H&R, ni gráfico ni aviso
    // «Subido y bajado» va primero (ocupa toda la fila), luego Ratio y Bonus.
    expect(graficos[0].getAttribute('aria-label')).toContain('Subido: de 1,0 TB')
    expect(graficos[1].getAttribute('aria-label')).toContain('Ratio: de 4,10 el 01/10/2026 a 4,25 el 02/10/2026')
    expect(graficos.every(g => g.querySelector('title'))).toBe(true)

    const filas = [...document.querySelectorAll('details table tbody tr')]
    expect(filas).toHaveLength(2)
    expect(filas[0].textContent).toContain('02/10/2026')   // la más reciente primero
    expect(filas[0].textContent).toContain('4,25')
    expect(filas[0].textContent).toContain('12.346')       // miles con punto
    expect(filas[0].textContent).toContain('700,0\u00A0GB')  // buffer
    expect(filas[0].textContent).toContain('Uploader')
    // Los dos gráficos de dos series: «Subido y bajado» y «Seeding y leeching».
    expect(document.querySelectorAll('.est-leyenda li')).toHaveLength(4)
  })

  it('con H&R avisa del último número en vez de dibujar un gráfico', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02', { hit_and_runs: 2 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.body.textContent?.includes('H&R en eMuwarez'))
    expect(document.body.textContent).toContain('Tienes 2 H&R en eMuwarez')
    expect([...document.querySelectorAll('svg[role="img"] title')].map(t => t.textContent)).not.toContain('H&R')
  })

  it('cada gráfico lee su último valor y lo que cambió; con las flechas se lee el de cada día y Escape lo suelta', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02', { ratio: 4.25 }), punto('2026-10-03', { ratio: 5.1 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('.est-plot'))
    const ratioFig = [...document.querySelectorAll('figure.est-grafico')].find(f => f.textContent?.startsWith('Ratio'))!
    expect(ratioFig.querySelector('.est-lectura-valor')!.textContent).toBe('5,10')
    expect(ratioFig.querySelector('.est-lectura-delta')!.textContent).toBe('+1,00 (+24,4 %)')
    expect(ratioFig.querySelector('.est-grafico-fecha')!.textContent).toBe('Último dato: 03/10/2026')

    const plot = ratioFig.querySelector('.est-plot')!
    const tecla = async (key: string) => { await act(async () => { plot.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true })) }) }
    await tecla('ArrowLeft')
    expect(ratioFig.querySelector('.est-lectura-valor')!.textContent).toBe('4,25')
    expect(ratioFig.querySelector('.est-grafico-fecha')!.textContent).toBe('02/10/2026')
    expect(ratioFig.querySelector('[aria-live]')!.textContent).toBe('02/10/2026: Ratio 4,25.')
    expect(ratioFig.querySelectorAll('.est-punto-activo')).toHaveLength(1)
    await tecla('Home')
    expect(ratioFig.querySelector('.est-lectura-valor')!.textContent).toBe('4,10')
    await tecla('Escape')
    expect(ratioFig.querySelector('.est-lectura-valor')!.textContent).toBe('5,10')
    expect(ratioFig.querySelector('.est-guia')).toBeNull()
  })

  it('un día sin cifra de una serie lo dice al recorrerlo', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02', { bajado_bytes: null }), punto('2026-10-03')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('.est-plot'))
    const plot = document.querySelector('.est-plot')!
    await act(async () => { plot.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })) })
    expect(plot.querySelector('[aria-live]')!.textContent).toBe('02/10/2026: Subido 1,0 TB, Bajado sin dato.')
  })

  it('arriba lleva las diez tarjetas que tenía el Panel, con las mismas cifras y los nombres de la franja', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('.stat-card'))

    const tarjetas = new Map([...document.querySelectorAll(DEL_PANEL)].map(t => [
      t.querySelector('.stat-card-label')!.textContent, t.querySelector('.stat-card-value')!.textContent]))
    expect(tarjetas.size).toBe(10)
    expect(tarjetas.get('En biblioteca')).toBe('51.372')
    expect(tarjetas.get('En disco')).toBe('15.861')
    expect(tarjetas.get('Faltantes')).toBe('57')
    expect(tarjetas.get('Únicos sin subir')).toBe('283')
    expect(tarjetas.get('Tus subidas')).toBe('14')
    expect(tarjetas.get('Peticiones abiertas')).toBe('322')
    expect(tarjetas.get('Peticiones compatibles')).toBe('15')
    expect(tarjetas.get('Peticiones parciales')).toBe('2')
    expect(tarjetas.get('Peticiones reclamadas')).toBe('4')
    expect(tarjetas.get('Mis peticiones')).toBe('1')
    expect(texto()).toContain('141 películas')
  })

  it('sin ninguna instantánea, los objetivos se pueden poner igual', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('Todavía no hay datos'))
    await pulsar(await esperar(() => boton('Añadir objetivos')))
    expect(document.querySelector('input[type="date"]')).toBeTruthy()
    expect(boton('Guardar')).toBeTruthy()
  })

  it('las tarjetas salen aunque aún no haya ninguna instantánea de la cuenta', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('Todavía no hay datos'))
    expect(document.querySelectorAll('.stat-card')).toHaveLength(10)
  })

  it('si fallan las cifras, la evolución de la cuenta sale igual', async () => {
    pedirResumen.mockRejectedValue(new Error('503'))
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    // Las tarjetas se quedan con «—»: el mismo hueco que mientras cargaban.
    const cifras = [...document.querySelectorAll(DEL_PANEL)].map(c => c.querySelector('.stat-card-value')!.textContent)
    expect(cifras).toHaveLength(10)
    expect(cifras.every(c => c === '—')).toBe(true)
    // Y una nota lo dice, con Reintentar; al llegar las cifras, la nota se va.
    expect(document.querySelector('.est-aviso')!.textContent).toContain('No se pudieron cargar las cifras de la biblioteca y las peticiones')
    pedirResumen.mockResolvedValue(resumen())
    await pulsar(boton('Reintentar'))
    await esperar(() => document.querySelector('.est-aviso') === null)
    // The account's strip now comes first: the library's first figure is looked up in its own group.
    expect(document.querySelector(DEL_PANEL)!.querySelector('.stat-card-value')!.textContent).toBe('51.372')
  })

  it('sin fallo en las cifras no sale ninguna nota', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(document.querySelector('.est-aviso')).toBeNull()
  })

  it('al cambiar de rango se conservan los gráficos (atenuados) hasta que llegan los nuevos, sin pasar por «Cargando»', async () => {
    pedir.mockResolvedValueOnce({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(document.querySelector('.est-cargando')).toBeNull()

    let entregar: (r: EstadisticasCuenta) => void = () => {}
    pedir.mockReturnValueOnce(new Promise(r => { entregar = r }))
    await pulsar(boton('365 días'))
    expect(document.querySelectorAll('svg[role="img"]')).toHaveLength(5)
    expect(document.querySelector('.est-cargando')!.getAttribute('aria-busy')).toBe('true')
    expect(texto()).not.toContain('Cargando estadísticas')
    expect(texto()).toContain('de los últimos 90 días')

    await act(async () => { entregar({ dias: 365, ritmos: SIN_RITMOS, puntos: [punto('2026-09-01'), punto('2026-09-02'), punto('2026-09-03')] }) })
    expect(document.querySelector('.est-cargando')).toBeNull()
    expect(texto()).toContain('3 de los últimos 365 días')
  })

  it('si el rango nuevo falla, enseña el error (no los gráficos del rango anterior)', async () => {
    pedir.mockResolvedValueOnce({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    pedir.mockRejectedValueOnce(new Error('503'))
    await pulsar(boton('30 días'))
    await esperar(() => texto().includes('No se pudo cargar la evolución'))
    expect(document.querySelector('svg[role="img"]')).toBeNull()
  })

  it('un día sin cifra sale como raya en la tabla y no rompe la línea del resto', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02', { ratio: null }), punto('2026-10-03')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(document.querySelectorAll('details table tbody tr')[1].textContent).toContain('—')
  })

  it('cambiar de rango vuelve a pedir con ese número de días', async () => {
    pedir.mockResolvedValue({ dias: 30, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))

    await pulsar(boton('365 días'))
    await esperar(() => pedir.mock.calls.length === 2)
    expect(pedir).toHaveBeenLastCalledWith(365, 'emu')
    expect(boton('365 días')!.getAttribute('aria-pressed')).toBe('true')
    expect(boton('90 días')!.getAttribute('aria-pressed')).toBe('false')
  })

  it('con un solo día avisa de que la línea llega mañana', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(texto()).toContain('Solo hay un día guardado')
    expect(document.querySelectorAll('circle').length).toBeGreaterThan(0)
  })

  it('una serie sin ningún valor dice que no hay datos en vez de dibujar un eje vacío', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { bonus: null }), punto('2026-10-02', { bonus: null })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(document.querySelectorAll('svg[role="img"]')).toHaveLength(4)
    expect(texto()).toContain('Sin datos de esto en este rango')
  })

  it('las tarjetas de ritmo enseñan grupo, subido y bajado al día, bonus por hora y el ratio a 30 días', async () => {
    pedir.mockResolvedValue({
      dias: 90,
      ritmos: { dias: 7, subido_dia: 20 * 1024 ** 3, bajado_dia: 1024 ** 3, bonus_hora: 12.5 },
      puntos: [punto('2026-10-01'), punto('2026-10-02', { subido_bytes: 1000 * 1024 ** 3, bajado_bytes: 100 * 1024 ** 3, grupo: 'Leyenda' })],
    })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('#est-grupo-ritmo'))
    const tarjetas = [...document.querySelectorAll('[aria-labelledby="est-grupo-ritmo"] .stat-card')]
      .map(t => [t.querySelector('.stat-card-label')!.textContent, t.querySelector('.stat-card-value')!.textContent])
    expect(tarjetas).toEqual([
      ['Grupo', 'Leyenda'],
      ['Subido al día', '20,0\u00A0GB'],
      ['Bajado al día', '1,0\u00A0GB'],
      ['Bonus por hora', '12,5'],
      // (1000 + 30·20) / (100 + 30·1) GB: distinto del ratio de ahora (10)
      ['Ratio en 30 días', '12,31'],
    ])
  })

  it('sin ritmos todavía, las tarjetas dicen que no hay dato', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('#est-grupo-ritmo'))
    const valores = [...document.querySelectorAll('[aria-labelledby="est-grupo-ritmo"] .stat-card-value')].map(v => v.textContent)
    expect(valores).toEqual(['Uploader', '—', '—', '—', '—'])
  })

  it('un buffer negativo se lee con su signo', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01', { buffer_bytes: -2 * 1024 ** 3 })] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('details table'))
    expect(document.querySelector('details table tbody tr')!.textContent).toContain('−2,0\u00A0GB')
  })

  it('sin ninguna instantánea dice que se empieza a guardar hoy', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('Todavía no hay datos'))
    expect(texto()).toContain('Se empieza a guardar hoy')
    // La tarea «Leer tu cuenta» se cambia en Tareas: el aviso no da un plazo fijo.
    expect(texto()).toContain('la tarea «Leer tu cuenta»')
    expect(texto()).not.toContain('como mucho en una hora')
    expect(document.querySelector('svg[role="img"]')).toBeNull()
  })

  it('mientras carga enseña el cargando', async () => {
    pedir.mockReturnValue(new Promise(() => {}))
    await montar(<EstadisticasPage />)
    expect(texto()).toContain('Cargando estadísticas')
  })

  it('si falla enseña el error y Reintentar vuelve a pedir', async () => {
    pedir.mockRejectedValueOnce(new Error('503'))
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('No se pudo cargar'))

    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await pulsar(boton('Reintentar'))
    await esperar(() => document.querySelector('svg[role="img"]'))
    expect(pedir).toHaveBeenCalledTimes(2)
  })

  it('oculta no pide nada, y al pasar a verse pide una vez', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    function Seccion() {
      const [visible, setVisible] = useState(false)
      return (
        <SyncContext.Provider value={{ lastInvalidatedAt: 0 } as never}>
          <button onClick={() => setVisible(v => !v)}>ver</button>
          <SeccionVisible visible={visible}><EstadisticasPage /></SeccionVisible>
        </SyncContext.Provider>
      )
    }
    await montar(<Seccion />)
    expect(pedir).not.toHaveBeenCalled()
    expect(pedirResumen).not.toHaveBeenCalled()

    await pulsar(boton('ver'))
    await esperar(() => pedir.mock.calls.length === 1)
    await pulsar(boton('ver'))   // se oculta: no repide
    expect(pedir).toHaveBeenCalledTimes(1)
    expect(pedirResumen).toHaveBeenCalledTimes(1)
  })

  it('las diez tarjetas están desde el principio, con «—» hasta que llegan las cifras (la página no salta)', async () => {
    let entregar: (r: DashboardSummaryResponse) => void = () => {}
    pedirResumen.mockReturnValue(new Promise(r => { entregar = r }))
    pedir.mockReturnValue(new Promise(() => {}))
    await montar(<EstadisticasPage />)
    const cifras = () => [...document.querySelectorAll('.stat-card-value')].map(c => c.textContent)
    expect(cifras()).toHaveLength(10)
    expect(cifras().every(c => c === '—')).toBe(true)
    await act(async () => { entregar(resumen()) })
    expect(cifras()[0]).toBe('51.372')
    // El desglose de «Únicos sin subir»: cada cifra con su palabra.
    expect([...document.querySelectorAll('.stat-card-sub-cifra')].map(c => c.textContent))
      .toEqual(['142 temporadas,', '900 capítulos'])
  })

  it('the account comes in one order: its heading, its pace, the goals, then its history; the library figures after it', async () => {
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('svg[role="img"]') && document.querySelector('#est-grupo-objetivos'))
    const evolucion = [...document.querySelectorAll('h3')].find(h => h.textContent === 'Evolución')!
    const orden = [
      document.querySelector('#est-account-heading')!,
      document.querySelector('[aria-labelledby="est-grupo-ritmo"]')!,
      document.querySelector('#est-grupo-objetivos')!,
      evolucion,
      document.querySelector('svg[role="img"]')!,
      document.querySelector('details.est-tabla')!,
      document.querySelector('#est-figures-group')!,
    ]
    for (let i = 1; i < orden.length; i++) {
      expect(orden[i - 1].compareDocumentPosition(orden[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
    expect(document.querySelector('#est-account-heading')!.textContent).toBe('Tu cuenta en eMuwarez')
    // The snapshot note shares the history's heading line.
    expect(evolucion.parentElement!.textContent).toContain('de los últimos 90 días tienen instantánea')
    // The account is a named section: its heading is h2, the pace, goals and history under it are h3.
    expect(document.querySelector('#est-account-heading')!.tagName).toBe('H2')
    expect(['#est-grupo-ritmo', '#est-grupo-objetivos'].map(id => document.querySelector(id)!.tagName)).toEqual(['H3', 'H3'])
  })

  it('the heading names the tracker and the toolbar stays while loading, with no snapshots and after an error', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    const cabecera = () => document.querySelector('#est-account-heading')?.textContent
    const barra = () => document.querySelector('[aria-label="Tracker de la evolución"]') && document.querySelector('[aria-label="Rango de días"]')

    pedir.mockReturnValue(new Promise(() => {}))
    await montar(<EstadisticasPage />)
    await esperar(barra)
    expect(texto()).toContain('Cargando estadísticas')
    expect(cabecera()).toBe('Tu cuenta en eMuwarez')
    await desmontar()

    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [] })
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('Todavía no hay datos'))
    await esperar(barra)
    await pulsar(boton('N.O.B.S'))
    await esperar(() => texto().includes('tu perfil de N.O.B.S'))
    expect(cabecera()).toBe('Tu cuenta en N.O.B.S')
    await desmontar()

    pedir.mockRejectedValue(new Error('503'))
    await montar(<EstadisticasPage />)
    await esperar(() => texto().includes('No se pudo cargar la evolución'))
    await esperar(barra)
    expect(cabecera()).toBe('Tu cuenta en eMuwarez')
  })

  it('the tracker and the range are the shared segmented control, one option pressed in each', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01')] })
    await montar(<EstadisticasPage />)
    await esperar(() => document.querySelector('[aria-label="Tracker de la evolución"]'))
    for (const grupo of ['Tracker de la evolución', 'Rango de días']) {
      const el = document.querySelector(`[aria-label="${grupo}"]`)!
      expect(el.classList.contains('segmented')).toBe(true)
      const opciones = [...el.querySelectorAll('button')]
      expect(opciones.every(b => b.classList.contains('segmented-option'))).toBe(true)
      expect(opciones.filter(b => b.getAttribute('aria-pressed') === 'true')).toHaveLength(1)
    }
  })

  it('en una pantalla táctil la nota dice que se toca el gráfico, no que se pasa el ratón', async () => {
    const antes = window.matchMedia
    window.matchMedia = vi.fn((q: string) => ({
      matches: q.includes('hover: none'), addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })) as unknown as typeof window.matchMedia
    try {
      pedir.mockResolvedValue({ dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] })
      await montar(<EstadisticasPage />)
      await esperar(() => document.querySelector('.est-nota'))
      expect(texto()).toContain('Toca o desliza el dedo por un gráfico')
      expect(texto()).not.toContain('Pasa el ratón')
    } finally {
      window.matchMedia = antes
    }
  })
  it.each(['with history', 'with no snapshots', 'that fails'] as const)('goals being edited keep their draft while another tracker %s is shown', async other => {
    pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    const history = { dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] }
    pedir.mockImplementation(async (_dias: number, id?: string) => {
      if (id !== 'nobs' || other === 'with history') return history
      if (other === 'with no snapshots') return { dias: 90, ritmos: SIN_RITMOS, puntos: [] }
      throw new Error('down')
    })
    await montar(<EstadisticasPage />)
    await esperar(() => boton('Añadir objetivos') && boton('N.O.B.S'))
    await pulsar(boton('Añadir objetivos'))
    const fecha = () => document.querySelector<HTMLInputElement>('.est-objetivos-form input[type="date"]')
    await esperar(() => fecha())
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(fecha()!, '2025-03-01')
      fecha()!.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await pulsar(boton('N.O.B.S'))
    await esperar(() => texto().includes('Los objetivos son de tu cuenta de eMuwarez.'))
    if (other === 'that fails') expect(texto()).toContain('No se pudo cargar la evolución de tu cuenta.')
    if (other === 'with no snapshots') expect(texto()).toContain('Todavía no hay datos')
    await pulsar(boton('eMuwarez'))
    await esperar(() => document.querySelector<HTMLElement>('.est-goals-slot')?.dataset.goals === 'emu')
    expect(fecha()!.value).toBe('2025-03-01')
  })

  it('switching tracker keeps the goals\' slot (a note as tall as the goals on another tracker), and the goals come back with eMuwarez\'s figures', async () => {
    pedirTrackers.mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', status: 'active' }, { id: 'nobs', nombre: 'N.O.B.S', status: 'active' }])
    const datos = { dias: 90, ritmos: SIN_RITMOS, puntos: [punto('2026-10-01'), punto('2026-10-02')] }
    pedir.mockResolvedValue(datos)
    // jsdom lays nothing out: the goals' slot measures 125 px here.
    const antes = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'offsetHeight')!
    Object.defineProperty(HTMLElement.prototype, 'offsetHeight', {
      configurable: true, get(this: HTMLElement) { return this.classList.contains('est-goals-slot') ? 125 : 0 },
    })
    try {
      await montar(<EstadisticasPage />)
      await esperar(() => boton('Añadir objetivos') && boton('N.O.B.S'))
      const reads = vi.mocked(getObjetivos).mock.calls.length

      await pulsar(boton('N.O.B.S'))
      await esperar(() => texto().includes('Los objetivos son de tu cuenta de eMuwarez.'))
      const slot = document.querySelector<HTMLElement>('.est-goals-slot')!
      expect(slot.style.minHeight).toBe('125px')
      // Still where the goals were: between the pace and «Evolución».
      const evolucion = [...document.querySelectorAll('h3')].find(h => h.textContent === 'Evolución')!
      expect(document.querySelector('[aria-labelledby="est-grupo-ritmo"]')!.compareDocumentPosition(slot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      expect(slot.compareDocumentPosition(evolucion) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

      // Back to eMuwarez: its figures arrive with the goals already in place, without asking for them again.
      let entregar: (r: EstadisticasCuenta) => void = () => {}
      pedir.mockReturnValueOnce(new Promise(r => { entregar = r }))
      await pulsar(boton('eMuwarez'))
      expect(texto()).toContain('Los objetivos son de tu cuenta de eMuwarez.')   // N.O.B.S's, dimmed, until then
      await act(async () => { entregar(datos) })
      expect(document.querySelector('#est-account-heading')!.textContent).toBe('Tu cuenta en eMuwarez')
      expect(boton('Añadir objetivos')).toBeTruthy()
      expect(document.querySelector<HTMLElement>('.est-goals-slot')!.dataset.goals).toBe('emu')
      expect(texto()).not.toContain('Los objetivos son de tu cuenta de eMuwarez.')
      expect(vi.mocked(getObjetivos).mock.calls.length).toBe(reads)
    } finally {
      Object.defineProperty(HTMLElement.prototype, 'offsetHeight', antes)
    }
  })
})
