import type { Ajustes } from './seleccionSubida'
import { idiomasParaServidor, type IdiomasPorPosicion } from './idiomasPack'
import { t } from '../i18n'

/**
 * De dónde sale el proveedor de un pack de temporada, para enseñarlo bajo el
 * campo Proveedor del asistente: "Proveedor: FLMN (detectado en el nombre del
 * archivo del capítulo 1)". El servidor decide el proveedor una sola vez para
 * la carpeta y todos los capítulos y dice de dónde lo ha sacado.
 */
export function textoOrigenProveedor(
  propuesto: string | null | undefined,
  detalle: string | null | undefined,
  actual: string | null | undefined,
): string | null {
  if (!actual) return null
  // Cambiado en el desplegable: ya no es lo que detectó el servidor.
  if (actual !== propuesto) return t('Proveedor: {provider} (elegido a mano; se aplica a todos los capítulos)', { provider: actual })
  return detalle ? t('Proveedor: {provider} ({detail})', { provider: actual, detail: detalle }) : null
}

// "Sin proveedor" elegido a mano, tal como lo entiende el servidor
// (nomenclature.SIN_PROVEEDOR): no es lo mismo que no mandar nada, que deja
// que el servidor lo detecte.
export const SIN_PROVEEDOR = ''

/**
 * El Proveedor elegido A MANO por temporada, en tres estados: sin entrada (no
 * se ha elegido), `null` ("Sin proveedor" elegido) o un código.
 */
export type ProveedoresElegidos = ReadonlyMap<number, string | null>

/**
 * Lo que se manda al servidor como `provider` de una temporada; lo leen igual
 * la vista previa del plan, las comprobaciones y la cola. `undefined`: no se
 * eligió nada (el servidor decide); `SIN_PROVEEDOR`: "Sin proveedor"; si no,
 * el código. El detectado nunca viaja como elección: con proveedores distintos
 * el pack se validaría sin que nadie eligiera uno.
 */
export function proveedorParaServidor(elegidos: ProveedoresElegidos, id: number): string | undefined {
  if (!elegidos.has(id)) return undefined
  return elegidos.get(id) ?? SIN_PROVEEDOR
}

/**
 * Los ajustes de una temporada tal como viajan a la cola, con el Proveedor de
 * proveedorParaServidor y, si se eligió alguno, el idioma de las pistas de
 * audio sin idioma (por posición, para todos los capítulos).
 */
export function ajustesDeTemporada(
  ajustes: Ajustes | undefined,
  elegidos: ProveedoresElegidos,
  id: number,
  idiomas?: IdiomasPorPosicion,
): Ajustes | undefined {
  const provider = proveedorParaServidor(elegidos, id)
  const conIdiomas = idiomasParaServidor(idiomas)
  if (!ajustes && provider === undefined && !conIdiomas) return undefined
  return { ...(ajustes ?? {}), provider, ...(conIdiomas ? { idiomas: conIdiomas } : {}) }
}
