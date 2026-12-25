import { describe, expect, it } from 'vitest'
import type { UploadCheck } from '../../../api/uploads'
import { arregloDe, type Contexto } from '../arreglos'

const CONTEXTO: Contexto = { pack: true, tanda: false, capitulos: false, seleccion: true }
const fallo = (id: string, message: string, fix?: UploadCheck['fix']): UploadCheck =>
  ({ id, label: 'x', status: 'fail', message, ...(fix ? { fix } : {}) })

// The backend writes `message` in the interface language: the «Ir a …» button follows `fix`, not that text.
describe('arregloDe', () => {
  it('leads to Subida in Configuración when the tracks are on Ninguno, with the message in English', () => {
    const c = fallo('idioma_audio', 'Audio track 2 has no language (und).', 'tracks_mode_none')
    expect(arregloDe(c, CONTEXTO)).toMatchObject({ nombre: 'Subida en Configuración', ajustes: 'subida' })
  })

  it('does not offer to choose a language that could not be written in the file', () => {
    const c = (fix: UploadCheck['fix']) => fallo('idioma_audio', 'Audio track 2 has no language (und) and…', fix)
    for (const x of [CONTEXTO, { ...CONTEXTO, pack: false }]) {
      expect(arregloDe(c('file_not_editable'), x)).toBeNull()
      expect(arregloDe(c('reflink_setting'), x)).toMatchObject({ ajustes: 'subida' })
    }
  })

  it('lleva al Proveedor y a Contenido según el código, no según el texto', () => {
    expect(arregloDe(fallo('season_pack', 'The episodes come from different providers.', 'provider'), CONTEXTO))
      .toMatchObject({ paso: 1, pestana: 'nomenclatura' })
    expect(arregloDe(fallo('season_pack', 'Incomplete season: 2 episodes missing.', 'incomplete'), CONTEXTO))
      .toMatchObject({ paso: 0 })
    expect(arregloDe(fallo('season_pack', 'Incomplete season.', 'incomplete'), { ...CONTEXTO, seleccion: false })).toBeNull()
    expect(arregloDe(fallo('season_pack', 'Season not found.'), CONTEXTO)).toBeNull()
  })

  it('lleva a la fila de eMuwarez en Configuración solo con la clave', () => {
    expect(arregloDe(fallo('emuwarez', 'eMuwarez does not accept the API key', 'api_key'), CONTEXTO))
      .toMatchObject({ nombre: 'Trackers en Configuración', ajustes: 'tracker-emu' })
    expect(arregloDe(fallo('emuwarez', 'Timeout connecting to eMuwarez'), CONTEXTO)).toBeNull()
  })

  it("leads to that tracker's row for another destination's key, and not when it is only down", () => {
    expect(arregloDe(fallo('tracker_nobs', 'N.O.B.S does not accept the API key', 'api_key'), CONTEXTO))
      .toMatchObject({ nombre: 'Trackers en Configuración', ajustes: 'tracker-nobs' })
    expect(arregloDe(fallo('tracker_nobs', 'Timeout connecting to N.O.B.S'), CONTEXTO)).toBeNull()
  })

  it('a warning with a fix offers it (Source), one without does not', () => {
    const aviso = (id: string, fix?: UploadCheck['fix']): UploadCheck =>
      ({ id, label: 'Check the Source', status: 'skip', message: '…x264…', ...(fix ? { fix } : {}) })
    expect(arregloDe(aviso('source', 'source'), CONTEXTO)).toMatchObject({ nombre: 'Source', paso: 1, pestana: 'nomenclatura' })
    expect(arregloDe(aviso('emuwarez'), CONTEXTO)).toBeNull()
    expect(arregloDe({ ...aviso('source', 'source'), status: 'ok' }, CONTEXTO)).toBeNull()
  })
})
