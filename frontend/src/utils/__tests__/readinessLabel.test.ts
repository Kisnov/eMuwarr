// La preparación de una petición nombra su tracker: la de N.O.B.S no «ya existe en eMuwarez».
import { describe, expect, it } from 'vitest'
import { getReadinessActionLabel, getReadinessLabel } from '../status'

describe('getReadinessLabel', () => {
  it('sin tracker, eMuwarez como siempre', () => {
    expect(getReadinessLabel('already_exists')).toBe('Ya existe en eMuwarez')
  })

  it('con el tracker de la petición', () => {
    expect(getReadinessLabel('already_exists', 'N.O.B.S')).toBe('Ya existe en N.O.B.S')
    expect(getReadinessLabel('filled', 'Milnueve')).toBe('Ya llena en Milnueve')
    expect(getReadinessLabel('no_castellano', 'Milnueve')).toBe('Idioma no admitido')
    expect(getReadinessLabel('no_castellano')).toBe('Sin castellano')
  })

  it('a code an older version stored is never shown raw', () => {
    for (const old of ['downloading', 'pending_import', 'import_error']) expect(getReadinessLabel(old)).toBe('Parcialmente disponible')
    expect(getReadinessLabel('file_missing')).toBe('Sin copia en la biblioteca')
    for (const old of ['wait_download', 'verify_file']) expect(getReadinessActionLabel(old)).toBe('Revisar en Radarr/Sonarr')
  })
})
