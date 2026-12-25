import type { ReglasConNombre, TrackerParaSubir } from '../api/uploads'
import { t } from '../i18n'

// Lo que el asistente hace con /upload/elegibilidad (services/reglas_tracker.py::elegibilidad): qué trackers con clave
// admiten un pack o un capítulo por sus normas de idioma, y cómo decirlo en una línea.

// La categoría que le toca allí (`--variante`), como la llaman los trackers. Sin variante, la de siempre.
const CATEGORIA: Record<string, string> = { anime: 'Anime', latino: 'Latino', anime_catalan: 'Anime en Catalan' }

// Los nombres de los trackers que lo admiten, en el orden de la lista.
export function admiten(reglas: readonly ReglasConNombre[]): string[] {
  return reglas.filter(r => r.permitido).map(r => r.nombre)
}

// El principal de una lista del servidor (trackers, normas): el que va primero. Sin lista, eMuwarez.
export const principalDe = (ids: readonly string[]): string => ids[0] ?? 'emu'

// Los destinos marcados de entrada en el Resumen: el principal si lo admite, o si no lo admite ninguno (sus
// comprobaciones dirán por qué). If it doesn't, the first that does, never all of them, as an upload is public; only
// what eMuwarez itself refuses starts with every tracker that takes it, as always.
export function destinosDeEntrada(reglas: readonly ReglasConNombre[]): string[] {
  const principal = principalDe(reglas.map(r => r.tracker))
  const si = reglas.filter(r => r.permitido).map(r => r.tracker)
  if (si.length === 0 || si.includes(principal)) return [principal]
  return principal === 'emu' ? si : [si[0]]
}

// Los de entrada de varios (una tanda, un lote): los de cada uno, juntos. Sin saber de uno, el `principal`.
// `dePeticion`: el tracker de la petición desde la que se abrió. Lo que se pide allí se sube allí: es el destino de
// cada uno que admite (o del que aún no se sabe); los demás, con los suyos de siempre.
export function destinosDeEntradaDeVarios(
  reglas: readonly (readonly ReglasConNombre[] | undefined)[], principal: string, dePeticion?: string | null,
): string[] {
  return [...new Set(reglas.flatMap(r => {
    if (!r) return [dePeticion ?? principal]
    return dePeticion && r.some(x => x.tracker === dePeticion && x.permitido) ? [dePeticion] : destinosDeEntrada(r)
  }))]
}

// «DARK, Lat-Team»: the chosen ones that don't take eMuwarez's name (Uploadrr names it by their rules); null if none.
export function withOwnName(destinos: readonly TrackerParaSubir[]): string | null {
  const suyos = destinos.filter(d => d.nombre_propio).map(d => d.nombre)
  return suyos.length ? suyos.join(', ') : null
}

// De los destinos elegidos, los que lo admiten. Sin sus normas (un solo tracker, o sin respuesta), todos.
export function destinosQueAdmiten<T extends TrackerParaSubir>(
  destinos: readonly T[], reglas: readonly ReglasConNombre[] | undefined,
): T[] {
  return reglas ? destinos.filter(d => reglas.some(r => r.tracker === d.id && r.permitido)) : [...destinos]
}

// «Milnueve, N.O.B.S»: a cuáles de los elegidos va, si alguno no lo admite y otro sí; si no, null.
export function soloA(destinos: readonly TrackerParaSubir[], reglas: readonly ReglasConNombre[] | undefined): string | null {
  const van = destinosQueAdmiten(destinos, reglas)
  return van.length && van.length < destinos.length ? van.map(d => d.nombre).join(', ') : null
}

// «Milnueve ✓ (Anime en Catalan) · eMuwarez ✗ sin castellano · N.O.B.S ✗»: primero los que lo admiten. El «sin
// castellano» es la regla de eMuwarez y solo va con eMuwarez.
export function resumenPorTracker(reglas: readonly ReglasConNombre[]): string {
  const ordenadas = [...reglas.filter(r => r.permitido), ...reglas.filter(r => !r.permitido)]
  return ordenadas.map(r => {
    if (r.permitido) return `${r.nombre} ✓${r.variante && CATEGORIA[r.variante] ? ` (${CATEGORIA[r.variante]})` : ''}`
    return `${r.nombre} ✗${r.tracker === 'emu' ? ` ${t('sin castellano')}` : ''}`
  }).join(' · ')
}

// Lo mismo para una selección de capítulos: cuántos admite cada tracker. «Milnueve ✓ 12 de 12 · eMuwarez ✗».
export function resumenDeCapitulos(porCapitulo: readonly (readonly ReglasConNombre[])[]): string {
  const total = porCapitulo.length
  const trackers = porCapitulo[0] ?? []
  const cuenta = trackers.map(x => ({
    x, n: porCapitulo.filter(c => c.some(r => r.tracker === x.tracker && r.permitido)).length,
  }))
  const ordenadas = [...cuenta.filter(c => c.n > 0), ...cuenta.filter(c => c.n === 0)]
  return ordenadas.map(({ x, n }) => n > 0
    ? `${x.nombre} ✓ ${t('{n} de {total}', { n, total })}`
    : `${x.nombre} ✗${x.tracker === 'emu' ? ` ${t('sin castellano')}` : ''}`).join(' · ')
}
