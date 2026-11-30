import { describe, expect, it } from 'vitest'
import type { SubirTambienCandidata } from '../../api/uploads'
import { agrupar, enTandas, filtrar, hayQueRevisar, saltadasPorMotivo, sumar } from '../subirTambien'

const NOBS = { id: 'nobs', nombre: 'N.O.B.S' }
const MNV = { id: 'mnv', nombre: 'Milnueve' }
const subida = (job_id: number, extra: Partial<SubirTambienCandidata> = {}): SubirTambienCandidata => ({
  job_id, title: `Peli ${job_id}`, nombre: `${job_id}.mkv`, result_url: null, finished_at: null,
  origen: { id: 'emu', nombre: 'eMuwarez' }, trackers: [NOBS], ...extra,
})

describe('la ventana de «Subir también»', () => {
  it('agrupa las de una serie donde sale la primera; una sola de su serie va suelta', () => {
    const grupos = agrupar([
      subida(1, { serie_id: 7, serie_titulo: 'A' }), subida(2), subida(3, { serie_id: 7, serie_titulo: 'A' }), subida(4, { serie_id: 9 }),
    ])
    expect(grupos.map(g => [g.serie?.titulo ?? null, g.subidas.map(s => s.job_id)])).toEqual([['A', [1, 3]], [null, [2]], [null, [4]]])
  })

  it('filtra por texto (título, fichero o serie) y por el tracker donde falta', () => {
    const lista = [subida(1, { serie_titulo: 'Dark' }), subida(2, { trackers: [MNV] }), subida(3, { nombre: 'dark.mkv' })]
    expect(filtrar(lista, ' DARK ', '').map(s => s.job_id)).toEqual([1, 3])
    expect(filtrar(lista, '', 'mnv').map(s => s.job_id)).toEqual([2])
  })

  it('solo hay que revisar si la duda es de un tracker marcado', () => {
    const s = subida(1, { trackers: [NOBS, MNV], notas: [{ tracker: 'mnv', tipo: 'revisar', texto: 'x' }] })
    expect([hayQueRevisar(s, new Set(['nobs'])), hayQueRevisar(s, new Set(['nobs', 'mnv']))]).toEqual([false, true])
  })

  it('parte en tandas y suma sus respuestas, con el lote de la primera', () => {
    expect(enTandas([1, 2, 3, 4, 5], 2)).toEqual([[1, 2], [3, 4], [5]])
    const saltada = { job_id: 2, tracker: 'nobs', status: 'blocked' as const, nuevo_job_id: null, motivo: 'm' }
    const suma = sumar({ lote_id: 'a', encolados: 1, saltados: 0, resultados: [] },
      { lote_id: 'b', encolados: 2, saltados: 1, resultados: [saltada] })
    expect([suma.lote_id, suma.encolados, suma.saltados]).toEqual(['a', 3, 1])
    expect(saltadasPorMotivo(suma)).toEqual([['m', [2]]])
  })
})
