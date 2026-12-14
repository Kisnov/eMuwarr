/**
 * El desplegable de filtro de una columna con selección múltiple.
 */
import { describe, it, expect } from 'vitest'
import { siguienteSeleccion, siguienteExclusion, resumenFiltro, resumenFiltroCorto, opcionesQueCoinciden } from '../filtroColumna'

describe('siguienteSeleccion', () => {
  it('marcar añade y desmarcar quita, sin tocar lo demás', () => {
    expect(siguienteSeleccion(['1080p'], '720p')).toEqual(['1080p', '720p'])
    expect(siguienteSeleccion(['1080p', '720p'], '1080p')).toEqual(['720p'])
  })

  it('«Todos» lo quita todo', () => {
    expect(siguienteSeleccion(['1080p', '720p'], '')).toEqual([])
  })

  it('«Todos» sin nada marcado no es un cambio: devuelve la misma lista', () => {
    // La misma, no una igual: Biblioteca recarga cuando cambia la referencia.
    const nada: string[] = []
    expect(siguienteSeleccion(nada, '')).toBe(nada)
  })
})

describe('resumenFiltro', () => {
  const opciones = [
    { value: '', label: 'Todos' },
    { value: 'candidate', label: 'No' },
    { value: 'present', label: 'Sí' },
  ]

  it('usa los nombres de la columna, en el orden del menú y no en el de los clics', () => {
    expect(resumenFiltro(['present', 'candidate'], opciones)).toBe('No, Sí')
  })

  it('un valor sin opción se enseña tal cual', () => {
    expect(resumenFiltro(['raro'], opciones)).toBe('raro')
  })
})

describe('resumenFiltroCorto', () => {
  const opciones = ['A', 'B', 'C', 'D', 'E'].map(v => ({ value: v, label: v }))

  it('hasta cuatro nombres van enteros: «y 1 más» no ahorra nada', () => {
    expect(resumenFiltroCorto(['A', 'B', 'C', 'D'], opciones)).toEqual({ texto: 'A, B, C, D', completo: 'A, B, C, D' })
  })

  it('con más, tres nombres y cuántos quedan; la lista entera aparte', () => {
    expect(resumenFiltroCorto(['!E', '!A', '!B', '!C', '!D'], opciones)).toEqual({
      texto: 'sin A, sin B, sin C y 2 más', completo: 'sin A, sin B, sin C, sin D, sin E',
    })
  })
})

describe('opcionesQueCoinciden', () => {
  const grupos = [
    { value: '', label: 'Todos' },
    { value: 'adrià', label: 'adrià' },
    { value: 'Adrià', label: 'Adrià' },
    { value: 'Loco87', label: 'Loco87' },
  ]
  const valores = (texto: string) => opcionesQueCoinciden(grupos, texto).map(o => o.value)

  it('sin texto, están todas', () => {
    expect(opcionesQueCoinciden(grupos, '  ')).toBe(grupos)
  })

  it('no mira mayúsculas ni acentos', () => {
    expect(valores('ADRIA')).toEqual(['', 'adrià', 'Adrià'])
    expect(valores('loco')).toEqual(['', 'Loco87'])
  })

  it('«Desmarcar todo» se queda aunque no coincida nada', () => {
    expect(valores('zzz')).toEqual([''])
  })
})

describe('ocultar un valor', () => {
  it('ocultar pasa de marcado a oculto, y pulsarlo otra vez lo suelta', () => {
    expect(siguienteExclusion(['B'], 'B')).toEqual(['!B'])
    expect(siguienteExclusion(['A', '!B'], 'B')).toEqual(['A'])
  })

  it('marcar un valor oculto lo pasa a marcado', () => {
    expect(siguienteSeleccion(['!B'], 'B')).toEqual(['B'])
  })

  it('el resumen dice «sin» y usa el nombre de la columna', () => {
    const opciones = [{ value: '', label: 'Todos' }, { value: 'A', label: 'A' }, { value: 'B', label: 'Grupo B' }]
    expect(resumenFiltro(['!B', 'A'], opciones)).toBe('A, sin Grupo B')
  })
})
