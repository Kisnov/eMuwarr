// Base API client with auth token support
import { t } from '../i18n'

const TOKEN_KEY = 'emuwarez_uploadrr_token'
const BASE_URL = '/api'

// "Recordarme" on LoginPage decides which storage the token lives in:
// localStorage survives closing the browser, sessionStorage is gone as soon
// as the tab/window closes. Only one copy ever exists at a time.
export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY) ?? sessionStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string, remember: boolean = true): void {
  if (remember) {
    localStorage.setItem(TOKEN_KEY, token)
    sessionStorage.removeItem(TOKEN_KEY)
  } else {
    sessionStorage.setItem(TOKEN_KEY, token)
    localStorage.removeItem(TOKEN_KEY)
  }
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(TOKEN_KEY)
}

// A 401 from ANY request wipes the token below — but until this handler was
// added, nothing told the rest of the app the session had just died: App.tsx
// only checks auth once at boot, so a component whose own request 401'd kept
// showing its own local "no autorizado" error while the rest of the SPA sat
// there as if still logged in, until a manual refresh re-ran the boot check
// and finally bounced to /login. Registered by App.tsx so any 401, anywhere,
// bounces to the login screen right away instead of leaving a half-dead page.
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(fn: (() => void) | null): void {
  unauthorizedHandler = fn
}

// A restore that closed every session keeps its answer on screen (it names the copy that undoes it): from the moment
// the restore is sent until the user leaves with endSession(), a 401 from any other request (the event stream, the
// system stats poll, a list refreshed by an event) clears the token without leaving the page. Retained before the
// request, since the sessions are closed before its answer arrives.
let salidaRetenida = false
let salidaPendiente = false

export function retainClosedSession(): void {
  salidaRetenida = true
}

// Ends a retention that wasn't needed (the restore failed or closed nothing): a 401 held meanwhile leaves now.
export function releaseClosedSession(): void {
  const pendiente = salidaPendiente
  salidaRetenida = false
  salidaPendiente = false
  if (pendiente) unauthorizedHandler?.()
}

// Leaves for the login screen as a 401 would, for a page that knows its session has just been closed.
export function endSession(): void {
  salidaRetenida = false
  salidaPendiente = false
  clearToken()
  unauthorizedHandler?.()
}

// What every 401 does, whichever client got it (the JSON one below, or a file transfer): the token goes and the app
// leaves for the login screen, unless a restore that closed the sessions is holding the exit. Returns the error to throw.
export function handleUnauthorized(): ApiClientError {
  clearToken()
  if (salidaRetenida) salidaPendiente = true
  else unauthorizedHandler?.()
  return new ApiClientError(t('No autorizado'), 401, null)
}

export class ApiClientError extends Error {
  status: number
  body: unknown

  constructor(message: string, status: number, body: unknown) {
    super(message)
    this.name = 'ApiClientError'
    this.status = status
    this.body = body
  }
}

// Un 401 de verdad: la sesión ya no vale. Un fallo de red, un 502 o un 503 no lo son:
// ahí el token sigue siendo bueno y quien llama no debe tirarlo.
export function esSesionCaducada(err: unknown): boolean {
  return err instanceof ApiClientError && err.status === 401
}

// FastAPI's `detail` is a plain string for hand-raised HTTPExceptions, but a
// list of Pydantic error objects ({loc, msg, type, ...}) for 422 validation
// failures — stringifying that list directly renders as "[object Object]".
export function extractErrorDetail(data: unknown, fallback: string): string {
  if (typeof data !== 'object' || data === null || !('detail' in data)) return fallback
  const detail = (data as { detail: unknown }).detail
  if (typeof detail === 'string') return detail
  // Algunos errores del backend mandan `detail: {message}`.
  if (detail && typeof detail === 'object' && !Array.isArray(detail) && typeof (detail as { message?: unknown }).message === 'string') {
    return (detail as { message: string }).message
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map(item => (item && typeof item === 'object' && 'msg' in item) ? String((item as { msg: unknown }).msg) : null)
      .filter((m): m is string => Boolean(m))
      // Pydantic prefixes messages raised via `raise ValueError(...)` in a
      // field_validator with "Value error, " — strip it, our own messages
      // are already written to stand on their own.
      .map(m => m.replace(/^Value error,\s*/, ''))
    if (messages.length) return messages.join('; ')
  }
  return fallback
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  skipAuth?: boolean
  signal?: AbortSignal
}

const timedOut = (signal?: AbortSignal) => signal?.aborted === true && signal.reason?.name === 'TimeoutError'
const tookTooLong = (err: unknown) => new ApiClientError(t('El servidor ha tardado demasiado en responder.'), 0, err)

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, skipAuth = false, signal } = options

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }

  if (!skipAuth) {
    const token = getToken()
    if (token) {
      headers['Authorization'] = `Bearer ${token}`
    }
  }

  // fetch only REJECTS when the request never completed at all: DNS/TLS
  // failure, connection reset, a cross-origin redirect (a Cloudflare Access
  // interstitial in front of /api does exactly this), or an extension
  // cancelling it. Every real HTTP answer — including a 403 from a WAF or a
  // 502/524 from a proxy — resolves and is turned into an ApiClientError
  // below.
  //
  // Wrapped here as status 0 so callers see ONE error type and can tell "never
  // reached the server" apart from a real HTTP status, instead of having to
  // sniff for the browser-specific "Failed to fetch" message. Before this,
  // that TypeError escaped as-is and every caller's `instanceof
  // ApiClientError` branch missed it — LoginPage's own "no se pudo conectar"
  // case was unreachable for that reason, and a proxy problem surfaced as a
  // bare "Error inesperado".
  let resp: Response
  try {
    resp = await fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    })
  } catch (err) {
    if (timedOut(signal)) throw tookTooLong(err)
    throw new ApiClientError(
      t('No se pudo conectar con el servidor: la petición no llegó a completarse.'),
      0,
      err,
    )
  }

  if (resp.status === 401) throw handleUnauthorized()

  // Reading the body can fail too, and for the same kind of reason: a proxy
  // that truncates the response, or one that answers with an HTML error page
  // while still claiming application/json. Wrapped so it surfaces as a normal
  // ApiClientError instead of a raw SyntaxError nobody upstream catches.
  let data: unknown
  const ct = resp.headers.get('content-type') ?? ''
  try {
    data = ct.includes('application/json') ? await resp.json() : await resp.text()
  } catch (err) {
    if (timedOut(signal)) throw tookTooLong(err)
    throw new ApiClientError(
      t('El servidor respondió con algo que no se pudo leer (HTTP {status}).', { status: resp.status }),
      resp.status,
      err,
    )
  }

  if (!resp.ok) {
    throw new ApiClientError(extractErrorDetail(data, resp.statusText), resp.status, data)
  }

  return data as T
}

export const api = {
  get: <T>(path: string, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    request<T>(path, { ...opts, method: 'GET' }),
  post: <T>(path: string, body?: unknown, opts?: Omit<RequestOptions, 'method'>) =>
    request<T>(path, { ...opts, method: 'POST', body }),
  patch: <T>(path: string, body?: unknown, opts?: Omit<RequestOptions, 'method'>) =>
    request<T>(path, { ...opts, method: 'PATCH', body }),
  put: <T>(path: string, body?: unknown, opts?: Omit<RequestOptions, 'method'>) =>
    request<T>(path, { ...opts, method: 'PUT', body }),
  delete: <T>(path: string, opts?: Omit<RequestOptions, 'method' | 'body'>) =>
    request<T>(path, { ...opts, method: 'DELETE' }),
}
