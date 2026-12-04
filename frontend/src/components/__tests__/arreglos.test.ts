/**
 * «Ir a …» de la comprobación de eMuwarez: la clave se arregla en Configuración, y el motivo llega del backend en el
 * idioma de la interfaz.
 */
import { describe, expect, it } from 'vitest'

import type { UploadCheck } from '../../api/uploads'
import { arregloDe } from '../asistente/arreglos'

const contexto = { pack: false, tanda: false, capitulos: false, seleccion: false }
const fallo = (message: string): UploadCheck => ({ id: 'emuwarez', label: 'eMuwarez no disponible', status: 'fail', message })

describe('arregloDe de la comprobación de eMuwarez', () => {
  it.each([
    'API key de eMuwarez no configurada',
    'eMuwarez no acepta la API key: no es válida o ha caducado',
    'eMuwarez API key not configured',
    'eMuwarez does not accept the API key: it is invalid or has expired',
  ])('lleva a Configuración con «%s»', mensaje => {
    expect(arregloDe(fallo(mensaje), contexto)).toMatchObject({ ajustes: 'emuwarez' })
  })

  it.each([
    'Timeout al conectar con eMuwarez',
    'Timeout connecting to eMuwarez',
    'eMuwarez has rate-limited the requests; try again in a few minutes',
  ])('no lo arregla en la app si es «%s»', mensaje => {
    expect(arregloDe(fallo(mensaje), contexto)).toBeNull()
  })
})
