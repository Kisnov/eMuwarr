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
