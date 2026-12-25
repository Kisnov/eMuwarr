/**
 * «Ir a …» de la comprobación de eMuwarez: solo la clave se arregla en Configuración, y el backend lo marca con
 * `fix: 'api_key'` en cualquier idioma de la interfaz.
 */
import { describe, expect, it } from 'vitest'

import type { UploadCheck } from '../../api/uploads'
import { arregloDe } from '../asistente/arreglos'

const contexto = { pack: false, tanda: false, capitulos: false, seleccion: false }
const fallo = (message: string, fix?: UploadCheck['fix']): UploadCheck =>
  ({ id: 'emuwarez', label: 'eMuwarez no disponible', status: 'fail', message, fix })

describe('arregloDe de la comprobación de eMuwarez', () => {
  it.each([
    'API key de eMuwarez no configurada',
    'eMuwarez does not accept the API key: it is invalid or has expired',
  ])('lleva a Configuración con «%s»', mensaje => {
    expect(arregloDe(fallo(mensaje, 'api_key'), contexto)).toMatchObject({ ajustes: 'tracker-emu' })
  })

  it.each([
    'Timeout al conectar con eMuwarez',
    'eMuwarez has rate-limited the requests; try again in a few minutes',
  ])('no lo arregla en la app si es «%s»', mensaje => {
    expect(arregloDe(fallo(mensaje), contexto)).toBeNull()
  })
})
