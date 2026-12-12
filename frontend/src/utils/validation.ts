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
 *  connection uses stays as typed. A draft without a scheme (`qbit.local?token=…`) is cut the same way. When what is
 *  left isn't a plain host[:port] (`http://admin:pa/ss@host` cuts inside the password), or an @ comes after the cut,
 *  it returns null: the caller shows a placeholder rather than a piece of it. */
export function urlOrigin(value: string): string | null {
  const v = value.trim()
  const m = /^((?:[a-z][a-z\d+.-]*:\/\/)?)([^/?#]*)/i.exec(v)!
  // An @ after the cut makes it ambiguous: `http://admin:123/secret@host` would show `http://admin:123`, a user and
  // part of a password that looks like a port. A real qBittorrent address has no @ in its path, so show none.
  if (v.slice(m[0].length).includes('@')) return null
  const host = m[2].slice(m[2].lastIndexOf('@') + 1)
  // Letters of any script: an internationalized name (`servidor.españa.test`) is a plain host too.
  if (host && !/^(?:[\p{L}\p{M}\p{N}_.-]+|\[[\da-f:.]+\])(?::\d{1,5})?$/iu.test(host)) return null
  return m[1] + host
}
