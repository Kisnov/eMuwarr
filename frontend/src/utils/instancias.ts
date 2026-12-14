import type { InstanceSafeResponse } from '../types/api'
import { timeAgo } from './format'
import { isValidHttpUrl } from './validation'
import { t } from '../i18n'

// Errores de campo de un formulario de instancia (Instancias y el asistente); vacío si todo está bien.
export interface ErroresDeCampo { name?: string; url?: string; api_key?: string }

// Una carpeta manual no lleva URL ni clave: `url` es su ruta, absoluta tal como la ve la aplicación.
export function validarInstancia(
  f: { type?: string; name?: string; url?: string; api_key?: string }, exigirClave: boolean,
): ErroresDeCampo {
  const e: ErroresDeCampo = {}
  if (!f.name?.trim()) e.name = t('Escribe un nombre.')
  if (f.type === 'carpeta') {
    if (!f.url?.trim()) e.url = t('Escribe la ruta de la carpeta.')
    else if (!f.url.trim().startsWith('/')) e.url = t('La ruta tiene que ser absoluta: empieza por /.')
    return e
  }
  if (!f.url?.trim()) e.url = t('Escribe la URL de la instancia.')
  else if (!isValidHttpUrl(f.url)) e.url = t('La URL debe empezar por http:// o https:// e incluir un host válido.')
  if (exigirClave && !f.api_key?.trim()) e.api_key = t('Pega la API key de la instancia.')
  return e
}

// Una instancia que la vigilancia no vio responder en su última mirada (dato de /dashboard/summary).
export interface CaidaDeInstancia {
  id: number
  nombre: string
  tipo: string
  ultima_sincronizacion: string | null
}

export interface EstadoDeInstancia {
  tono: 'ok' | 'error' | 'neutro'
  etiqueta: string
  // Un dato más que explica el estado («Última prueba: hace 5 min»); no siempre lo hay.
  detalle?: { titulo: string; valor: string }
}

/**
 * Cómo está una instancia, sin afirmar más de lo que se sabe. Manda lo más reciente y fiable: desactivada, lo que ve la
 * vigilancia (que mira cada pocos minutos) y, si no hay nada de eso, el resultado de la última prueba hecha a mano.
 * Sin ninguna de las dos no se dice que responda.
 */
export function estadoDeInstancia(inst: InstanceSafeResponse, caidas: CaidaDeInstancia[]): EstadoDeInstancia {
  if (!inst.enabled) return { tono: 'neutro', etiqueta: t('Desactivada') }
  const caida = caidas.find(c => c.id === inst.id)
  if (caida) {
    return {
      tono: 'error',
      etiqueta: t('No responde'),
      detalle: { titulo: t('Última sincronización'), valor: caida.ultima_sincronizacion ? timeAgo(caida.ultima_sincronizacion) : t('nunca') },
    }
  }
  const prueba = inst.last_test_status
  if (prueba === 'ok') {
    return { tono: 'ok', etiqueta: t('Prueba correcta'), detalle: { titulo: t('Última prueba'), valor: timeAgo(inst.last_test_at) } }
  }
  if (prueba) {
    const motivo = prueba.replace(/^error:\s*/i, '')
    return {
      tono: 'error',
      etiqueta: t('Prueba fallida'),
      detalle: { titulo: t('Última prueba'), valor: `${timeAgo(inst.last_test_at)}${motivo ? ` · ${motivo}` : ''}` },
    }
  }
  return { tono: 'neutro', etiqueta: t('Sin probar') }
}

// One instance's share of a library sync run (the «Sincronizar bibliotecas» task): how many it read, or its error.
export interface SyncOfInstance {
  id: number
  at: string | null
  ok: boolean
  imported?: number
  missing?: number
  error?: string
}

/**
 * An instance's lines in the library sync runs, newest first. The server writes one line per instance into the run's
 * details (services/library/sync.py `sync_all`): `<type>:<name>: <imported> importados, <missing> faltantes`, or
 * `ERROR — <type>:<name>: <reason>`. The words are translated when written, so only the numbers are read. A run that
 * didn't read this instance (it was disabled, or had another name then) leaves no entry.
 */
export function syncsOfInstance(
  inst: { type: string; name: string },
  runs: { id: number; started_at: string | null; details: string | null }[],
): SyncOfInstance[] {
  const key = `${inst.type}:${inst.name}: `
  const errorKey = `ERROR — ${key}`
  const out: SyncOfInstance[] = []
  for (const run of runs) {
    for (const raw of (run.details ?? '').split('\n')) {
      const line = raw.trim()
      if (line.startsWith(errorKey)) {
        out.push({ id: run.id, at: run.started_at, ok: false, error: line.slice(errorKey.length) })
        break
      }
      if (line.startsWith(key)) {
        const counts = /^(\d+)\D+?(\d+)\D*$/.exec(line.slice(key.length))
        if (counts) {
          out.push({ id: run.id, at: run.started_at, ok: true, imported: Number(counts[1]), missing: Number(counts[2]) })
          break
        }
      }
    }
  }
  return out
}
