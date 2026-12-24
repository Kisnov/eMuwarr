// El aviso de Source lo redacta el servidor (source_assistant.aviso_source_encode): un source «sin tocar» cuyo vídeo
// lleva parámetros de encoder. Aquí se quita en cuanto el campo ya no dice BDRemux ni Full BluRay (SOURCES_SIN_TOCAR).
const SOURCES_SIN_TOCAR = new Set(['BDRemux', 'Full BluRay'])

export function avisoSourceVisible(aviso: string | null | undefined, sourceActual: string | null | undefined): string | null {
  return aviso && sourceActual && SOURCES_SIN_TOCAR.has(sourceActual) ? aviso : null
}
