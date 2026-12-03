// A qué trackers se sube: los que se puede (eMuwarez y los que tienen clave) y los elegidos, eMuwarez de entrada. Lo
// usan el Resumen del asistente (una subida o una tanda) y el de «Subir por lotes».
import { useRef, useState } from 'react'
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
  const elegirTracker = (id: string, si: boolean) =>
    setTrackersElegidos(prev => si ? [...new Set([...prev, id])] : prev.filter(x => x !== id))
  // Los elegidos, en el orden de la lista (eMuwarez primero). Sin lista (no se pudo leer), eMuwarez, como siempre.
  const destinos = trackersParaSubir.length
    ? trackersParaSubir.filter(d => trackersElegidos.includes(d.id))
    : [{ id: 'emu', nombre: 'eMuwarez' }]
  // «eMuwarez», «eMuwarez y N.O.B.S»: lo que dicen el botón y la confirmación.
  const destinoSubida = destinos.length > 1
    ? t('{list} y {last}', { list: destinos.slice(0, -1).map(d => d.nombre).join(', '), last: destinos[destinos.length - 1].nombre })
    : destinos[0]?.nombre ?? ''
  return { trackersParaSubir, trackersElegidos, setTrackersElegidos, elegirTracker, destinos, destinoSubida, listo }
}
