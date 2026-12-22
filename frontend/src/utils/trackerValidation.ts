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

// Match the rendered markup in Uploadrr's descgen.py. Comparisons only render complete rows.
function imagesIn(body: string) {
  const images = new Set<string>()
  // Split at literal blocks, including one left open at the end. Odd entries are the captured tag names.
  const sections = body.split(/\[(code|pre|noparse)(?:=[^\]\r\n]*)?\][\s\S]*?(?:\[\/\1\]|(?![\s\S]))/gi)
  const markup = /\[comparison=([^\]]*)\]([\s\S]*?)\[\/comparison\]|(?:\[url=(https?:\/\/[^\s[\]<>]+)\]\s*)?\[img(?:=\d+(?:x\d+)?|[ \t]+[^\]\r\n]+)?\]\s*(https?:\/\/[^\s[\]<>]+)\s*\[\/img\](\s*\[\/url\])?/gi
  for (let i = 0; i < sections.length; i += 2) {
    for (const [, sources, block, link, image, closingLink] of sections[i].matchAll(markup)) {
      if (image) {
        // Distinct links can identify different captures even when their preview URL is shared.
        images.add(link && closingLink && link !== image ? `${link} ${image}` : image)
      } else {
        const urls = block.match(/https?:\/\/[^\s,[\]<>]+/gi) ?? []
        const imageUrls = urls.filter(url => /\.(?:png|jpg)(?=$|[?&#;])/i.test(url))
        const columns = sources.split(',').length
        imageUrls.slice(0, imageUrls.length - imageUrls.length % columns).forEach(url => images.add(url))
      }
    }
  }
  return images.size
}

const YEAR = /\b(?:18|19|20)\d{2}\b/
const withSpaces = (text: string) => text.replace(/[\s._-]+/g, ' ').trim().toLowerCase()

// The name after its title, which may hold a year itself, as in "Blade Runner 2049".
function afterTitle(name: string, title?: string | null) {
  const prefix = title && withSpaces(title)
  if (prefix && name.startsWith(prefix) && !/^[\p{L}\p{N}_]/u.test(name.slice(prefix.length))) return name.slice(prefix.length)
  return name.replace(/^\d{4}\b/, '')
}

export interface SummaryReport {
  problems: string[]  // breaks a rule of the tracker as things stand
  checks: string[]    // can't be known before uploading
  passed: string[]
}

export function validateSummary(target: TrackerParaSubir, name: string | null | undefined, description: string, type: string, trailer: string, title?: string | null): SummaryReport {
  const problems: string[] = []
  const checks: string[] = []
  const passed: string[] = []
  const { name_fields: fields = [], min_screens: min = 0, max_screens: max = 0, movie_trailer, english_description, synopsis } = target.validation ?? {}

  if (fields.length && target.nombre_propio) checks.push(t('Uploadrr generará el nombre al subir.'))
  else if (fields.length && !name?.trim()) checks.push(t('Nombre pendiente.'))
  else if (fields.length && name) {
    const text = withSpaces(name)
    if (fields.includes('year') && !YEAR.test(afterTitle(text, title))) problems.push(t('No se reconoce el año.'))
    // "Other" can be part of the title. In generated names the resolution follows the year or episode.
    const hasResolution = /\b\d{3,4}[pi]\b/.test(text) || /\b(?:(?:18|19|20)\d{2}\)?|s\d{2,}(?:e\d{2,})*)\s+other\b/.test(text)
    if (fields.includes('resolution') && !hasResolution) problems.push(t('No se reconoce la resolución.'))
    if (fields.includes('season')) {
      if (type === 'season' && !/\bs\d{2,}\b/.test(text)) problems.push(t('No se reconoce la temporada (S01).'))
      if (type === 'episode' && !/\bs\d{2,}(?:e\d{2,})+\b/.test(text)) problems.push(t('No se reconoce el capítulo (S01E01).'))
    }
    if (!problems.length) passed.push(t('Nombre sin avisos.'))
  }

  const { body, automatic } = descriptionParts(description)
  if (min || max) {
    const screens = automatic('screens')
    const taken = screens ? target.capturas : 0
    // A pack may also get screenshots of every episode, as many as its episodes: its total isn't known.
    const unknown = taken == null || (taken > 0 && type === 'season' && !!target.capturas_por_capitulo)
    const manual = imagesIn(body)
    const possibleTotal = unknown ? null : taken + manual
    // Each distinct manual embed can replace at most one automatic capture.
    const guaranteedAutomatic = Math.max(0, (taken ?? 0) - manual)
    // An image in the text may be a logo: it counts towards the minimum, not the maximum.
    if (possibleTotal != null && possibleTotal < min) {
      if (!screens) problems.push(t('El marcador desactiva las capturas automáticas.'))
      problems.push(t('Capturas: {n} de {min} como mínimo.', { n: possibleTotal, min }))
    } else if (max && guaranteedAutomatic > max) {
      problems.push(t('Capturas: {n}, más del máximo de {max}.', { n: guaranteedAutomatic, max }))
    } else if (screens && possibleTotal != null && !manual) {
      passed.push(t('Capturas previstas: {n}.', { n: possibleTotal }))
    } else {
      if (!screens) checks.push(t('El marcador desactiva las capturas automáticas.'))
      checks.push(min && max ? t('Comprueba las capturas al subir (entre {min} y {max}).', { min, max })
        : min ? t('Comprueba las capturas al subir (mínimo {min}).', { min })
          : t('Comprueba las capturas al subir (máximo {max}).', { max }))
    }
  }
  if (movie_trailer && type === 'movie') {
    if (/\[youtube\]\s*[\w-]{11}\s*\[\/youtube\]/i.test(body)) passed.push(t('Tráiler indicado.'))
    else if (!automatic('trailer')) problems.push(t('El marcador desactiva el tráiler automático.'))
    else if (youtubeId(trailer)) checks.push(t('Enlace indicado. Comprueba que Uploadrr añada el tráiler.'))
    else checks.push(t('Tráiler de la película pendiente.'))
  }
  if (english_description) checks.push(t('Comprueba que la descripción esté en inglés.'))
  if (synopsis) {
    const text = body.replace(/\[(img|youtube)\b[^\]]*\][\s\S]*?\[\/\1\]/gi, '').replace(/\[[^\]]*\]/g, '').trim()
    if (text) checks.push(t('Comprueba que la descripción incluya una sinopsis.'))
    else problems.push(t('Falta la sinopsis en la descripción.'))
  }
  return { problems, checks, passed }
}
