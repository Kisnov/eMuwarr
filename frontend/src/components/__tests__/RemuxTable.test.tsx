// @vitest-environment jsdom
// «Ver pistas»: the language column shows the tag the file will have, also the one written from the track's name.
import { afterEach, expect, it } from 'vitest'
import type { TrackRemuxPreview } from '../../api/nomenclature'
import { RemuxTable } from '../asistente/RemuxTable'
import { desmontar, montar } from './dom'

afterEach(desmontar)

it('shows the language that will be written over an und track named «Castellano»', async () => {
  const plan = {
    status: 'ready', errors: [], warnings: [], tracks: [],
    ordered_tracks: [
      { id: 1, type: 'audio', language: 'und', language_after: 'spa', sin_idioma: false, current_name: 'Castellano', new_name: 'x', default_after: true },
      { id: 2, type: 'audio', language: 'cat', language_ietf: 'ca-valencia', current_name: '', new_name: 'y', default_after: false },
    ],
  } as unknown as TrackRemuxPreview
  await montar(<RemuxTable plan={plan} editable={false} />)
  const languages = [...document.querySelectorAll('tbody tr')].map(row => row.children[1].textContent)
  expect(languages).toEqual(['spa', 'ca-valencia'])
})
