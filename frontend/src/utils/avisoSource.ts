// El aviso de Source. Lo redacta el servidor (source_assistant.aviso_source_discrepante); aquí solo se decide si se
// enseña con el Source que hay ahora en el campo:
// - "mediainfo" (the Source tool points elsewhere): gone once Source says what MediaInfo says.
// - "encode" (an untouched source whose video carries a hand encoder's parameters): gone once Source no longer says
//   BDRemux or Full BluRay (source_assistant.SOURCES_SIN_TOCAR).
import type { SourceComparison } from '../api/nomenclature'

const SOURCES_SIN_TOCAR = new Set(['BDRemux', 'Full BluRay'])

export function avisoSourceVisible(
  aviso: string | null | undefined,
  comparacion: Pick<SourceComparison, 'from_mediainfo' | 'aviso'> | null | undefined,
  sourceActual: string | null | undefined,
): string | null {
  if (!aviso) return null
  if (comparacion?.aviso === 'encode') return sourceActual && SOURCES_SIN_TOCAR.has(sourceActual) ? aviso : null
  if (comparacion?.from_mediainfo && sourceActual === comparacion.from_mediainfo) return null
  return aviso
}
