// A qué trackers se sube: los que se puede (los que tienen clave) y los elegidos, de entrada el principal. Lo
// usan el Resumen del asistente (una subida o una tanda) y el de «Subir por lotes».
import { useCallback, useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { fetchTrackersParaSubir, type TrackerParaSubir } from '../../api/uploads'
import { useAlEntrar } from '../../context/SeccionVisible'
import { principalDe } from '../../utils/elegibilidad'

const NINGUNO: TrackerParaSubir[] = []

// `dePeticion`: the tracker of the request the upload was opened from; if it is offered, it is the starting one.
export function useDestinos(dePeticion?: string | null) {
  // null until it is read: without it nobody knows which one is the principal, so there is nothing to upload to.
  const [lista, setLista] = useState<TrackerParaSubir[] | null>(null)
  const trackersParaSubir = lista ?? NINGUNO
  // Chosen in Configuración, the server lists it first; nothing chosen here yet (null) follows it.
  const principal = principalDe(trackersParaSubir.map(d => d.id))
  const [elegidos, setElegidos] = useState<string[] | null>(null)
  const deEntrada = trackersParaSubir.some(d => d.id === dePeticion) ? dePeticion! : principal
  const trackersElegidos = elegidos ?? [deEntrada]
  const deEntradaActual = useRef(deEntrada)
  deEntradaActual.current = deEntrada
  const setTrackersElegidos = useCallback((que: string[] | ((prev: string[]) => string[])) =>
    setElegidos(prev => typeof que === 'function' ? que(prev ?? [deEntradaActual.current]) : que), [])
  // Se vuelve a pedir al entrar en la sección: las claves cambian en Ajustes. If that fails, the earlier one stays.
  const [fallo, setFallo] = useState(false)
  const [leyendo, setLeyendo] = useState(false)
  const ultima = useRef(0)
  const leerTrackers = useCallback(() => {
    const esta = ++ultima.current
    setLeyendo(true)
    fetchTrackersParaSubir()
      .then(nueva => { if (esta === ultima.current) { setLista(nueva); setFallo(false) } })
      .catch(() => { if (esta === ultima.current) setFallo(true) })
      .finally(() => { if (esta === ultima.current) setLeyendo(false) })
  }, [])
  useAlEntrar(leerTrackers)
  // A chosen tracker that is not offered (it has no key: eMuwarez's isn't required either, and one can be removed in
  // Ajustes after a draft was saved) would leave nothing to upload to and no box to untick: it goes, and if none is
  // left of a non-empty choice, the principal.
  useEffect(() => {
    if (!trackersParaSubir.length || !elegidos) return
    const hay = (id: string) => trackersParaSubir.some(d => d.id === id)
    if (elegidos.every(hay)) return
    const quedan = elegidos.filter(hay)
    setElegidos(quedan.length ? quedan : null)
  }, [trackersParaSubir, elegidos])
  const elegirTracker = (id: string, si: boolean) =>
    setTrackersElegidos(prev => si ? [...new Set([...prev, id])] : prev.filter(x => x !== id))
  // Los elegidos, en el orden de la lista (el principal primero). Si ninguno tiene clave, eMuwarez: sus comprobaciones
  // dicen qué falta. Not read yet, none.
  const destinos = !lista ? []
    : lista.length ? lista.filter(d => trackersElegidos.includes(d.id))
    : [{ id: 'emu', nombre: 'eMuwarez' }]
  // Some tracker besides eMuwarez can be uploaded to, even if it is the only one: its rules are asked for and the
  // Resumen shows the choice. With eMuwarez alone nothing of this shows.
  const hayOtros = trackersParaSubir.some(d => d.id !== 'emu')
  // «eMuwarez», «eMuwarez y N.O.B.S»: lo que dicen el botón y la confirmación.
  const destinoSubida = destinos.length > 1
    ? t('{list} y {last}', { list: destinos.slice(0, -1).map(d => d.nombre).join(', '), last: destinos[destinos.length - 1].nombre })
    : destinos[0]?.nombre ?? ''
  return {
    trackersParaSubir, principal, trackersElegidos, setTrackersElegidos, elegirTracker, destinos, destinoSubida, hayOtros,
    listo: lista !== null, sinLista: fallo && lista === null, leyendo, leerTrackers,
  }
}
