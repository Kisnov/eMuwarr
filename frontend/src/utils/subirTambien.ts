// La ventana de «Subir también a…»: qué se ve, qué se marca de una vez y cómo se manda.
import type { SubirTambienCandidata, SubirTambienRespuesta } from '../api/uploads'
import { t } from '../i18n'

// A alguno de los trackers marcados le falta.
export const leFaltaEn = (s: SubirTambienCandidata, trackers: ReadonlySet<string>) => s.trackers.some(x => trackers.has(x.id))

// Alguno de los trackers marcados ya tiene algo que esta no mejora con claridad: no se marca con «Marcar todas».
export const hayQueRevisar = (s: SubirTambienCandidata, trackers: ReadonlySet<string>) =>
  (s.notas ?? []).some(n => n.tipo === 'revisar' && trackers.has(n.tracker))

export function filtrar(subidas: readonly SubirTambienCandidata[], texto: string, faltaEn: string): SubirTambienCandidata[] {
  const busca = texto.trim().toLowerCase()
  return subidas.filter(s =>
    (!faltaEn || s.trackers.some(x => x.id === faltaEn))
    && (!busca || [s.title, s.nombre, s.serie_titulo].some(v => v?.toLowerCase().includes(busca))))
}

export interface GrupoSubirTambien {
  // La serie, si lleva dos o más; una suelta va sin ella.
  serie: { id: number; titulo: string } | null
  subidas: SubirTambienCandidata[]
}

/** Las de una misma serie, juntas donde sale la primera; el resto, en su sitio. */
export function agrupar(subidas: readonly SubirTambienCandidata[]): GrupoSubirTambien[] {
  const porSerie = new Map<number, SubirTambienCandidata[]>()
  for (const s of subidas) if (s.serie_id != null) porSerie.set(s.serie_id, [...(porSerie.get(s.serie_id) ?? []), s])
  const hechas = new Set<number>()
  return subidas.flatMap((s): GrupoSubirTambien[] => {
    const deSerie = s.serie_id != null ? porSerie.get(s.serie_id)! : []
    if (deSerie.length < 2) return [{ serie: null, subidas: [s] }]
    if (hechas.has(s.serie_id!)) return []
    hechas.add(s.serie_id!)
    return [{ serie: { id: s.serie_id!, titulo: s.serie_titulo || t('Serie') }, subidas: deSerie }]
  })
}

export function enTandas<T>(lista: readonly T[], tamano: number): T[][] {
  return Array.from({ length: Math.ceil(lista.length / tamano) }, (_, i) => lista.slice(i * tamano, (i + 1) * tamano))
}

export const sumar = (a: SubirTambienRespuesta | null, b: SubirTambienRespuesta): SubirTambienRespuesta => (a ? {
  lote_id: a.lote_id ?? b.lote_id, encolados: a.encolados + b.encolados, saltados: a.saltados + b.saltados,
  resultados: [...a.resultados, ...b.resultados],
} : b)

/** Las saltadas, por motivo: [motivo, a qué subidas de origen]. */
export function saltadasPorMotivo(r: SubirTambienRespuesta): [string, number[]][] {
  const porMotivo = new Map<string, number[]>()
  for (const x of r.resultados) {
    if (x.status === 'queued') continue
    const motivo = x.motivo ?? t('No se pudo encolar.')
    porMotivo.set(motivo, [...(porMotivo.get(motivo) ?? []), x.job_id])
  }
  return [...porMotivo.entries()]
}
