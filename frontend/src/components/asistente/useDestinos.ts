// A qué trackers se sube: los que se puede (los que tienen clave) y los elegidos, eMuwarez de entrada si está. Lo
// usan el Resumen del asistente (una subida o una tanda) y el de «Subir por lotes».
import { useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { fetchTrackersParaSubir, type TrackerParaSubir } from '../../api/uploads'
import { useAlEntrar } from '../../context/SeccionVisible'

export function useDestinos() {
  const [trackersParaSubir, setTrackersParaSubir] = useState<TrackerParaSubir[]>([])
  const [trackersElegidos, setTrackersElegidos] = useState<string[]>(['emu'])
  // `listo`: ha llegado la lista (o no se pudo leer). Se vuelve a pedir al entrar en la sección: las claves cambian en Ajustes.
  const [listo, setListo] = useState(false)
  const ultima = useRef(0)
  useAlEntrar(() => {
    const esta = ++ultima.current
    fetchTrackersParaSubir()
      .then(lista => { if (esta === ultima.current) setTrackersParaSubir(lista) })
      .catch(() => { /* solo eMuwarez, como siempre */ })
      .finally(() => { if (esta === ultima.current) setListo(true) })
  })
  // A chosen tracker that is not offered (it has no key: eMuwarez's isn't required either, and one can be removed in
  // Ajustes after a draft was saved) would leave nothing to upload to and no box to untick: it goes, and if none is
  // left of a non-empty choice, eMuwarez or, without it, the first one offered.
  useEffect(() => {
    if (!trackersParaSubir.length) return
    const hay = (id: string) => trackersParaSubir.some(d => d.id === id)
    if (trackersElegidos.every(hay)) return
    const quedan = trackersElegidos.filter(hay)
    setTrackersElegidos(quedan.length ? quedan : [hay('emu') ? 'emu' : trackersParaSubir[0].id])
  }, [trackersParaSubir, trackersElegidos])
  const elegirTracker = (id: string, si: boolean) =>
    setTrackersElegidos(prev => si ? [...new Set([...prev, id])] : prev.filter(x => x !== id))
  // Los elegidos, en el orden de la lista (el principal primero). Sin lista (no se pudo leer, o ninguno tiene clave),
  // eMuwarez: sus comprobaciones dicen qué falta.
  const destinos = trackersParaSubir.length
    ? trackersParaSubir.filter(d => trackersElegidos.includes(d.id))
    : [{ id: 'emu', nombre: 'eMuwarez' }]
  // Some tracker besides eMuwarez can be uploaded to, even if it is the only one: its rules are asked for and the
  // Resumen shows the choice. With eMuwarez alone nothing of this shows.
  const hayOtros = trackersParaSubir.some(d => d.id !== 'emu')
  // «eMuwarez», «eMuwarez y N.O.B.S»: lo que dicen el botón y la confirmación.
  const destinoSubida = destinos.length > 1
    ? t('{list} y {last}', { list: destinos.slice(0, -1).map(d => d.nombre).join(', '), last: destinos[destinos.length - 1].nombre })
    : destinos[0]?.nombre ?? ''
  return { trackersParaSubir, trackersElegidos, setTrackersElegidos, elegirTracker, destinos, destinoSubida, hayOtros, listo }
}
