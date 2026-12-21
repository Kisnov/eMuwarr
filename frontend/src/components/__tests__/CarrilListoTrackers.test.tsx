// @vitest-environment jsdom
/** «Listo para subir» with the same content asked for on two trackers: each row says whose request it is. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DashboardRecommendationItem } from '../../api/dashboard'
import { CarrilListo } from '../hoy/CarrilListo'
import { desmontar, montar } from './dom'

afterEach(desmontar)

const request = (id: number, tracker: string, name: string) => ({
  id: 7, rec_group: 1, item_type: 'movie', title: 'Dune', content_name: 'Dune (2021)', resolution: '1080p', source: 'WEB-DL',
  rec_request_id: id, rec_request_tracker: tracker, rec_request_tracker_name: name, rec_points: 100, rec_aportes: [],
}) as unknown as DashboardRecommendationItem

const lane = (peticiones: DashboardRecommendationItem[]) => (
  <CarrilListo recomendaciones={{ peticiones, unicos: [], faltantes: [], mejoras: [] }}
    onSubir={vi.fn()} onVerPeticion={vi.fn()} onVerFicha={vi.fn()} />
)
const specs = () => [...document.querySelectorAll('.panel-item-spec')].map(el => el.textContent)

describe('CarrilListo', () => {
  it('says each row\'s tracker when the requests come from several', async () => {
    await montar(lane([request(1, 'emu', 'eMuwarez'), request(2, 'nobs', 'N.O.B.S')]))
    expect(specs().map(s => s?.split(' · ')[0])).toEqual(['eMuwarez', 'N.O.B.S'])
  })

  it('leaves it out when they are all from the same one', async () => {
    await montar(lane([request(1, 'emu', 'eMuwarez'), request(2, 'emu', 'eMuwarez')]))
    expect(specs().join(' ')).not.toContain('eMuwarez')
  })
})
