import type { TrackerParaSubir } from '../api/uploads'
import { youtubeId } from '../components/asistente/trailer'
import { t } from '../i18n'

// As in Uploadrr's descgen.py, the last marker wins and none of the marker lines are sent.
function descriptionParts(description: string) {
  let options = ['full']
  const body = description.split(/\r\n?|\n/).filter(line => {
    const text = line.trim()
    if (!text.startsWith('# USE:')) return true
    options = text.slice(6).trim().split('+')
    return false
  }).join('\n')
  const mode = options[0].toLowerCase()
  const automatic = (part: string) => mode === 'full'
    || (mode !== 'as-is' && mode !== 'signature-only' && options.includes(part))
  return { body, automatic }
}

export function validateSummary(target: TrackerParaSubir, name: string | null | undefined, description: string, type: string, trailer: string, title?: string | null) {
  const result = { name: [] as string[], description: [] as string[], trailerOk: false }
  const { name_fields: fields = [], min_screens: min = 0, max_screens: max = 0, movie_trailer, english_description, synopsis } = target.validation ?? {}
  if (target.nombre_propio) result.name.push(t('Uploadrr generará el nombre al subir.'))
  else if (!name?.trim()) {
    if (fields.length) result.name.push(t('Nombre pendiente.'))
  } else {
    // A year can be part of the title, as in "Blade Runner 2049".
    const normalize = (text: string) => text.replace(/[\s._-]+/g, ' ').trim().toLowerCase()
    const prefix = title && normalize(title)
    const trimmed = normalize(name)
    const afterTitle = prefix && (trimmed === prefix || trimmed.startsWith(prefix + ' ') || trimmed.startsWith(prefix + '('))
      ? trimmed.slice(prefix.length) : trimmed.replace(/^\d{4}\b/, '')
    if (fields.includes('year') && !/\b(?:18|19|20)\d{2}\b/.test(afterTitle)) result.name.push(t('No se reconoce el año.'))
    // "Other" can be part of the title. In generated names the resolution follows the year or episode.
    const hasResolution = /\b\d{3,4}[pi]\b/i.test(name)
      || /\b(?:(?:18|19|20)\d{2}\)?|S\d{2,}(?:E\d{2,})?)\s+Other\b/i.test(name)
    if (fields.includes('resolution') && !hasResolution) result.name.push(t('No se reconoce la resolución.'))
    if (fields.includes('season')) {
      if (type === 'season' && !/\bS\d{2,}\b/i.test(name)) result.name.push(t('No se reconoce la temporada (S01).'))
      if (type === 'episode' && !/\bS\d{2,}E\d{2,}\b/i.test(name)) result.name.push(t('No se reconoce el capítulo (S01E01).'))
    }
  }

  const { body, automatic } = descriptionParts(description)
  const notes = result.description
  if (min || max) {
    const screens = automatic('screens')
    if (!screens) notes.push(t('El marcador desactiva las capturas automáticas.'))
    // Images can be logos or covers, so even enough tags cannot prove the screenshots meet the rules.
    if (!screens && (body.match(/\[img(?:=[^\]]+)?\]\s*[^\s[][^[]*\[\/img\]/gi) ?? []).length < min) {
      notes.push(t('No se ven suficientes capturas en el BBCode (mínimo {min}).', { min }))
    } else if (min && max) {
      notes.push(t('Comprueba las capturas al subir (entre {min} y {max}).', { min, max }))
    } else if (min) {
      notes.push(t('Comprueba las capturas al subir (mínimo {min}).', { min }))
    } else {
      notes.push(t('Comprueba las capturas al subir (máximo {max}).', { max }))
    }
  }
  if (movie_trailer && type === 'movie') {
    if (/\[youtube\]\s*[\w-]{11}\s*\[\/youtube\]/i.test(body)) result.trailerOk = true
    else if (!automatic('trailer')) notes.push(t('El marcador desactiva el tráiler automático.'))
    else if (youtubeId(trailer)) notes.push(t('Enlace indicado. Comprueba que Uploadrr añada el tráiler.'))
    else notes.push(t('Tráiler de la película pendiente.'))
  }
  if (english_description) notes.push(t('Comprueba que la descripción esté en inglés.'))
  if (synopsis) notes.push(t('Comprueba que la descripción incluya una sinopsis.'))
  return result
}
