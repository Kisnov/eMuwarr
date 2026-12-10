// The trailer pasted in the Resumen: a YouTube link or its bare id. The same rule as the server's
// (services/trailer_check.youtube_id) and Uploadrr's `--youtube`, which both check it again.
const YOUTUBE_ID = /^[A-Za-z0-9_-]{11}$/
const YOUTUBE_URL = /^(?:https?:\/\/)?(?:(?:www|m|music)\.)?(?:youtube\.com\/(?:watch\?(?:[^#]*&)?v=|embed\/|shorts\/|live\/|v\/)|youtu\.be\/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])/

/** The video id of a YouTube link (watch?v=, youtu.be/, embed/, shorts/, live/) or of a bare id; null otherwise. */
export function youtubeId(texto: string): string | null {
  const limpio = texto.trim()
  if (YOUTUBE_ID.test(limpio)) return limpio
  return YOUTUBE_URL.exec(limpio)?.[1] ?? null
}
