// Shared by every form that takes a Radarr/Sonarr/qBittorrent base URL
// (Setup wizard, Instancias, Configuración) — catches obvious garbage
// client-side instead of waiting on a round-trip to the backend's own
// validators (which reject the same thing, but only after a submit).
export function isValidHttpUrl(value: string): boolean {
  const v = value.trim()
  if (!v) return false
  try {
    const u = new URL(v)
    return u.protocol === 'http:' || u.protocol === 'https:'
  } catch {
    return false
  }
}

// Una URL que se enseña o se enlaza tal cual (la pública de qBittorrent): http(s) con host y sin usuario ni
// contraseña dentro. El servidor aplica la misma regla (ajustes_registro.error_de_url_publica).
export function isValidPublicUrl(value: string): boolean {
  const v = value.trim()
  if (!isValidHttpUrl(v) || /\s/.test(v)) return false
  try {
    const u = new URL(v)
    return !!u.hostname && !u.username && !u.password
  } catch {
    return false
  }
}

/** What of a URL may be shown on screen: its scheme, host and port only. The user and password it can carry
 *  (`http://u:p@host`) and a path or query (which may hold a token) are left out. Only for display: what the
 *  connection uses stays as typed. Text that isn't a URL with a scheme is shown as it is. */
export function urlOrigin(value: string): string {
  const m = /^([a-z][a-z\d+.-]*:\/\/)([^/?#]*)/i.exec(value.trim())
  if (!m) return value
  const host = m[2].slice(m[2].lastIndexOf('@') + 1)
  return m[1] + host
}
