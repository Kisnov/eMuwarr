import { describe, expect, it } from 'vitest'
import type { UploadCheck } from '../../../api/uploads'
import { arregloDe, type Contexto } from '../arreglos'

const CONTEXTO: Contexto = { pack: true, tanda: false, capitulos: false, seleccion: true }
const fallo = (id: string, message: string, fix?: UploadCheck['fix']): UploadCheck =>
  ({ id, label: 'x', status: 'fail', message, ...(fix ? { fix } : {}) })

// The backend writes `message` in the interface language: the «Ir a …» button follows `fix`, not that text.
describe('arregloDe', () => {
  it('lleva a Subida en Configuración cuando las pistas están en Ninguno, con el mensaje en inglés', () => {
    const c = fallo('idioma_audio', 'Audio track 2 has no language (und).', 'tracks_mode_none')
    expect(arregloDe(c, CONTEXTO)).toMatchObject({ nombre: 'Subida en Configuración', ajustes: 'subida' })
  })

  it('lleva al Proveedor y a Contenido según el código, no según el texto', () => {
    expect(arregloDe(fallo('season_pack', 'The episodes come from different providers.', 'provider'), CONTEXTO))
      .toMatchObject({ paso: 1, pestana: 'nomenclatura' })
    expect(arregloDe(fallo('season_pack', 'Incomplete season: 2 episodes missing.', 'incomplete'), CONTEXTO))
      .toMatchObject({ paso: 0 })
    expect(arregloDe(fallo('season_pack', 'Incomplete season.', 'incomplete'), { ...CONTEXTO, seleccion: false })).toBeNull()
    expect(arregloDe(fallo('season_pack', 'Season not found.'), CONTEXTO)).toBeNull()
  })

  it('lleva a eMuwarez en Configuración solo con la clave', () => {
    expect(arregloDe(fallo('emuwarez', 'eMuwarez does not accept the API key', 'api_key'), CONTEXTO))
      .toMatchObject({ ajustes: 'emuwarez' })
    expect(arregloDe(fallo('emuwarez', 'Timeout connecting to eMuwarez'), CONTEXTO)).toBeNull()
  })
})
