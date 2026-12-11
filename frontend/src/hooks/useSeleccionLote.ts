import { useCallback, useEffect, useRef, useState } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { MAX_ELEMENTOS_LOTE } from '../utils/lote'

const porId = (item: { id: number }) => item.id

/**
 * Lo marcado para «Subir por lotes». Vive en el estado de la página y no en el DOM: la lista y la rejilla solo
 * pintan lo que se ve (FilasVirtuales, RejillaVirtual). Se guarda el elemento entero y no solo su id, porque un
 * filtro o una recarga pueden quitarlo de la lista y sigue marcado.
 *
 * `alternar` y `limpiar` son estables: las filas y tarjetas reciben `seleccionado` (un booleano) y `alternar`,
 * nunca el Map, que rompería su `memo` y repintaría todas con cada clic.
 *
 * Biblioteca marca por id (Peticiones, por el de la petición); el Panel, por `claveDelPanel` (una fila por
 * petición). `claveDe` tiene que ser estable
 * (una función de módulo).
 */
export function useSeleccionLote<T extends { id: number } = LibraryItemResponse, K = number>(
  maximo = MAX_ELEMENTOS_LOTE,
  claveDe: (item: T) => K = porId as unknown as (item: T) => K,
) {
  const [seleccion, setSeleccion] = useState<ReadonlyMap<K, T>>(() => new Map())

  const alternar = useCallback((item: T) => {
    setSeleccion(prev => {
      const clave = claveDe(item)
      const sig = new Map(prev)
      if (sig.has(clave)) sig.delete(clave)
      else if (sig.size >= maximo) return prev
      else sig.set(clave, item)
      return sig
    })
  }, [maximo, claveDe])

  // Sin nada marcado no cambia el estado: no repinta la página para nada.
  const limpiar = useCallback(() => {
    setSeleccion(prev => (prev.size === 0 ? prev : new Map()))
  }, [])

  // After a reload: unmarks what the fresh list shows can no longer go in a batch (a request whose upload another tab
  // started). What the list doesn't show (hidden by a filter, or gone) stays marked, as before.
  const podar = useCallback((recargados: readonly T[], sigueValiendo: (item: T) => boolean) => {
    setSeleccion(prev => {
      const fuera = recargados.filter(item => prev.has(claveDe(item)) && !sigueValiendo(item))
      if (fuera.length === 0) return prev
      const sig = new Map(prev)
      for (const item of fuera) sig.delete(claveDe(item))
      return sig
    })
  }, [claveDe])

  const tiene = useCallback((clave: K) => seleccion.has(clave), [seleccion])

  // Lo marcado ahora mismo, para quien lo lee después de esperar: «Subir seleccionadas» pide fichas antes de abrir el
  // modal y, si mientras tanto se marca, desmarca o limpia algo, vuelve a prepararlo con lo nuevo. Cada cambio crea un
  // Map nuevo, así que basta comparar referencias.
  const actual = useRef(seleccion)
  useEffect(() => { actual.current = seleccion }, [seleccion])
  const vigente = useCallback(() => actual.current, [])

  return { seleccion, total: seleccion.size, lleno: seleccion.size >= maximo, alternar, limpiar, podar, tiene, vigente }
}
