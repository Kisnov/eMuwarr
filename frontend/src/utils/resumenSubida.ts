// Los textos del paso Resumen del asistente de subida: lo que se va a mandar a eMuwarez, dicho con las
// mismas palabras en una película, un pack y una tanda. Funciones puras: el estado y las peticiones están en
// components/asistente/useResumen.ts.
import type { ConclusionDuplicados, EmuComparaciones } from '../api/library'
import type { UploadCheck } from '../api/uploads'
import { t } from '../i18n'
import { formatBytes, formatNumero } from './format'
import { MODOS_PISTAS, normalizarModo, tocaElFichero, type ModoPistas } from './modoPistas'

export type Veredicto = 'mejor' | 'igual' | 'peor'

export interface FilaYaHay { clave: string; nombre: string; calidad: string; veredicto: Veredicto | null }

// Lo que el catálogo local sabe de lo que se sube. `sinNada`: cuántos de los `total` elementos no están;
// `sincronizado`: cuándo acabó la última lectura de ese catálogo; `conclusion`, la del servidor.
export type YaHay =
  | { estado: 'cargando' }
  | { estado: 'error' }
  | { estado: 'sin-catalogo' }
  | {
    estado: 'listo'; filas: FilaYaHay[]; sinNada: number; total: number; sincronizado: string | null
    conclusion: ConclusionDuplicados | null
  }

const num = (n: number) => ({ n: formatNumero(n) })

const unidos = (partes: (string | null | undefined | false)[]) => partes.filter(Boolean).join(' · ')

export function textoFicheros(c: { capitulosEnPack?: number | null; esPack?: boolean; elementos?: number; capitulos?: boolean; bytes: number | null }): string {
  const tamano = c.bytes ? formatBytes(c.bytes) : null
  if (c.esPack) {
    const n = c.capitulosEnPack
    return unidos([n ? (n === 1 ? t('{n} capítulo en una carpeta', num(n)) : t('{n} capítulos en una carpeta', num(n))) : t('Pack de temporada en una carpeta'), tamano])
  }
  if (c.elementos && c.elementos > 1) {
    return unidos([c.capitulos ? t('{n} capítulos', num(c.elementos)) : t('{n} temporadas', num(c.elementos)), tamano])
  }
  return unidos([t('1 fichero'), tamano])
}

export function textoCategoria(esSerie: boolean, source?: string | null, resolucion?: string | null): string {
  return unidos([esSerie ? t('Serie') : t('Película'), source, resolucion])
}

// `cambian`: pistas con algún cambio (los del servidor más lo editado a mano); `aMano`: las editadas a mano.
export function textoPistas(modo: string | null | undefined, cambian: number | null, aMano: number): string {
  const m: ModoPistas = normalizarModo(modo)
  if (!tocaElFichero(m)) return t('Sin cambios (Ninguno) · el original no se toca')
  const etiqueta = MODOS_PISTAS.find(x => x.value === m)?.label ?? m
  return unidos([
    etiqueta,
    cambian == null ? null : cambian === 0 ? t('ya están como se piden')
      : cambian === 1 ? t('{n} pista cambia', num(cambian)) : t('{n} pistas cambian', num(cambian)),
    aMano > 0 && (aMano === 1 ? t('{n} editada a mano', num(aMano)) : t('{n} editadas a mano', num(aMano))),
  ])
}

// El tipo de enlace que dijo la comprobación «Se puede preparar la carpeta de subida» («…/uploads (enlace duro)»); el
// simbólico sale como aviso.
export function tipoDeEnlace(checks: UploadCheck[] | undefined): 'duro' | 'simbólico' | null {
  const mensaje = checks?.find(c => c.id === 'carpeta_subida' && c.status !== 'fail')?.message
  const m = /\(enlace (duro|simbólico)\)/.exec(mensaje ?? '')
  return m ? (m[1] as 'duro' | 'simbólico') : null
}

export function textoCopia(enlace: 'duro' | 'simbólico' | null, modo: string | null | undefined): { texto: string; nota: string | null } {
  const texto = enlace
    ? enlace === 'duro' ? t('Enlace duro en la carpeta de subidas · sin espacio extra') : t('Enlace simbólico en la carpeta de subidas · sin espacio extra')
    : t('Se decide al preparar los ficheros')
  const nota = tocaElFichero(normalizarModo(modo))
    ? t('Si un original lo comparte otro torrent, sus ediciones van a una copia reflink: solo ocupa lo que cambia.')
    : null
  return { texto, nota }
}

export interface PeticionResumen { texto: string; aviso: boolean }

export function textoPeticion(c: {
  enlazada: { titulo: string; puntos: number | null } | null
  // La que la ficha dice tener abierta cuando la subida no la enlaza.
  sinEnlazar: string | null
  // Una tanda: a cuántos de sus elementos alcanza la enlazada.
  cubre?: { cuantos: number; de: number }
  alcance: string
}): PeticionResumen {
  if (c.enlazada) {
    const pts = c.enlazada.puntos != null ? ` · ${t('{n} pts', num(c.enlazada.puntos))}` : ''
    const titulo = c.enlazada.titulo
    return {
      texto: c.cubre && c.cubre.cuantos < c.cubre.de
        ? t('Cubre «{title}» en {n} de {total}{pts}', { title: titulo, n: c.cubre.cuantos, total: c.cubre.de, pts })
        : t('Cubre «{title}»{pts}', { title: titulo, pts }),
      aviso: false,
    }
  }
  if (c.sinEnlazar) {
    return { texto: t('Hay una abierta («{title}») que esta subida no cubre. Para cubrirla, sube desde Peticiones.', { title: c.sinEnlazar }), aviso: true }
  }
  return { texto: t('Ninguna abierta para {scope}', { scope: c.alcance }), aviso: false }
}

const calidad = (r: string | null, s: string | null) => unidos([r, s]).replace(' · ', ' ')

// De las comparaciones con el catálogo local (null si falló la petición) a lo que enseña la tabla.
export function resumirComparaciones(r: EmuComparaciones | null): YaHay {
  if (!r || r.comparaciones.length === 0) return { estado: 'error' }
  const disponibles = r.comparaciones.filter(c => c.available)
  if (disponibles.length === 0) return { estado: 'sin-catalogo' }
  const filas: FilaYaHay[] = disponibles.flatMap((c, i) => c.matches.map((m, j) => ({
    clave: `${i}-${j}`, nombre: m.name, calidad: calidad(m.resolution, m.source), veredicto: m.veredicto ?? null,
  })))
  return {
    estado: 'listo', filas, total: disponibles.length,
    sinNada: disponibles.filter(c => c.matches.length === 0).length,
    sincronizado: disponibles[0].synced_at ?? null, conclusion: r.conclusion,
  }
}
