import { describe, expect, it } from 'vitest'
import {
  admiten, destinosDeEntrada, destinosDeEntradaDeVarios, destinosQueAdmiten, resumenDeCapitulos, resumenPorTracker, soloA,
} from '../elegibilidad'

const r = (tracker: string, nombre: string, permitido: boolean, variante: string | null = null) =>
  ({ tracker, nombre, permitido, motivo: '', variante })

const EMU_NO = r('emu', 'eMuwarez', false)
const NOBS_NO = r('nobs', 'N.O.B.S', false)
const MNV_SI = r('mnv', 'Milnueve', true, 'anime_catalan')

describe('elegibilidad por tracker', () => {
  it('un anime solo en catalán: solo Milnueve, primero y con su categoría', () => {
    expect(admiten([EMU_NO, NOBS_NO, MNV_SI])).toEqual(['Milnueve'])
    expect(resumenPorTracker([EMU_NO, NOBS_NO, MNV_SI]))
      .toBe('Milnueve ✓ (Anime en Catalan) · eMuwarez ✗ sin castellano · N.O.B.S ✗')
    expect(destinosDeEntrada([EMU_NO, NOBS_NO, MNV_SI])).toEqual(['mnv'])
  })

  it('si eMuwarez lo admite, de entrada solo eMuwarez, como siempre; si no lo admite nadie, también', () => {
    expect(destinosDeEntrada([r('emu', 'eMuwarez', true), r('nobs', 'N.O.B.S', true)])).toEqual(['emu'])
    expect(destinosDeEntrada([EMU_NO, NOBS_NO])).toEqual(['emu'])
  })

  it('without eMuwarez in the list (no key), only the first tracker that takes it, never all of them', () => {
    const NOBS_SI = r('nobs', 'N.O.B.S', true)
    const TTR_SI = r('ttr', 'TTR', true)
    expect(destinosDeEntrada([NOBS_SI, MNV_SI, TTR_SI])).toEqual(['nobs'])
    expect(destinosDeEntrada([NOBS_NO, MNV_SI, TTR_SI])).toEqual(['mnv'])
    expect(destinosDeEntradaDeVarios([[NOBS_SI, MNV_SI], [NOBS_NO, MNV_SI, TTR_SI]], 'nobs')).toEqual(['nobs', 'mnv'])
    // eMuwarez offered but refusing it: every one that takes it, as always.
    expect(destinosDeEntrada([EMU_NO, NOBS_SI, MNV_SI])).toEqual(['nobs', 'mnv'])
  })

  it('con otro principal, el primero de la lista: ese si lo admite, y si no el primero que sí', () => {
    const NOBS_SI = r('nobs', 'N.O.B.S', true)
    const EMU_SI = r('emu', 'eMuwarez', true)
    expect(destinosDeEntrada([MNV_SI, EMU_SI, NOBS_SI])).toEqual(['mnv'])
    expect(destinosDeEntrada([r('mnv', 'Milnueve', false), EMU_SI, NOBS_SI])).toEqual(['emu'])
    expect(destinosDeEntrada([r('mnv', 'Milnueve', false), EMU_NO, NOBS_NO])).toEqual(['mnv'])
    // Sin saber qué admite, el principal; una petición sigue yendo a su tracker.
    expect(destinosDeEntradaDeVarios([undefined], 'mnv')).toEqual(['mnv'])
    expect(destinosDeEntradaDeVarios([undefined, [MNV_SI, EMU_SI]], 'mnv', 'emu')).toEqual(['emu'])
    expect(destinosDeEntradaDeVarios([[MNV_SI, EMU_NO]], 'mnv', 'emu')).toEqual(['mnv'])
  })

  it('desde una petición de otro tracker, el destino de entrada es ese tracker si lo admite', () => {
    const los_dos = [r('emu', 'eMuwarez', true), r('nobs', 'N.O.B.S', true)]
    expect(destinosDeEntradaDeVarios([los_dos], 'emu', 'nobs')).toEqual(['nobs'])
    expect(destinosDeEntradaDeVarios([los_dos], 'emu', 'emu')).toEqual(['emu'])
    expect(destinosDeEntradaDeVarios([los_dos], 'emu')).toEqual(['emu'])
    // Si no lo admite (o no se sabe), lo de siempre.
    expect(destinosDeEntradaDeVarios([[r('emu', 'eMuwarez', true), NOBS_NO]], 'emu', 'nobs')).toEqual(['emu'])
    // Sin saber aún qué admite, el de la petición; y lo que él no admite va a los suyos de siempre.
    expect(destinosDeEntradaDeVarios([undefined], 'emu', 'nobs')).toEqual(['nobs'])
    expect(destinosDeEntradaDeVarios([undefined], 'emu')).toEqual(['emu'])
    expect(destinosDeEntradaDeVarios([los_dos, [EMU_NO, NOBS_NO, MNV_SI]], 'emu', 'nobs')).toEqual(['nobs', 'mnv'])
    expect(destinosDeEntradaDeVarios([[r('emu', 'eMuwarez', true), MNV_SI], [EMU_NO, MNV_SI]], 'emu', 'emu')).toEqual(['emu', 'mnv'])
  })

  it('los capítulos: cuántos admite cada tracker', () => {
    expect(resumenDeCapitulos([[EMU_NO, MNV_SI], [EMU_NO, r('mnv', 'Milnueve', false)]]))
      .toBe('Milnueve ✓ 1 de 2 · eMuwarez ✗ sin castellano')
  })
})

describe('varios elementos (un lote, una tanda)', () => {
  const EMU_SI = r('emu', 'eMuwarez', true)
  const DESTINOS = [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'mnv', nombre: 'Milnueve' }]

  it('de entrada, eMuwarez y los que admiten lo que eMuwarez no; sin saber de uno, eMuwarez', () => {
    expect(destinosDeEntradaDeVarios([[EMU_SI, MNV_SI], [EMU_NO, MNV_SI]], 'emu')).toEqual(['emu', 'mnv'])
    expect(destinosDeEntradaDeVarios([[EMU_NO, MNV_SI]], 'emu')).toEqual(['mnv'])
    expect(destinosDeEntradaDeVarios([undefined], 'emu')).toEqual(['emu'])
  })

  it('va solo a los elegidos que lo admiten, y lo dice si no son todos', () => {
    expect(destinosQueAdmiten(DESTINOS, [EMU_NO, MNV_SI])).toEqual([DESTINOS[1]])
    expect(destinosQueAdmiten(DESTINOS, undefined)).toEqual(DESTINOS)
    expect(soloA(DESTINOS, [EMU_NO, MNV_SI])).toBe('Milnueve')
    expect(soloA(DESTINOS, [EMU_SI, MNV_SI])).toBeNull()
    // Si no lo admite ninguno, no va a ninguno: lo dicen sus comprobaciones.
    expect(soloA(DESTINOS, [EMU_NO, r('mnv', 'Milnueve', false)])).toBeNull()
  })
})
