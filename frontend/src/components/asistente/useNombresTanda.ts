// El nombre del torrent de cada capítulo de una tanda, para el Resumen. Se calcula con los mismos campos que «Subir
// todos» guardará (lo generado más lo editado), con la vista previa barata de la nomenclatura. Las temporadas no pasan
// por aquí: su nombre llega con las comprobaciones (`nombre` de runUploadChecks).
import { useEffect, useState } from 'react'
import { previewNomenclatureFields, type NomenclatureFields } from '../../api/nomenclature'

// undefined: aún se calcula; null: no se pudo (nomenclatura bloqueada o la petición falló).
export type NombresTanda = ReadonlyMap<number, string | null>

// How many names are asked at a time: a batch of 30 episodes used to send 30 requests at once.
const A_LA_VEZ = 3
export function useNombresTanda({ activo, ids, camposDe }: {
  activo: boolean
  ids: readonly number[]
  // Los campos con los que se subirá ese capítulo; null si su nomenclatura está bloqueada o no se generó.
  camposDe: (id: number) => NomenclatureFields | null
}) {
  const [nombres, setNombres] = useState<NombresTanda>(new Map())
  const clave = ids.join(',')

  useEffect(() => {
    if (!activo || ids.length === 0) return
    let vivo = true
    setNombres(new Map())
    const pendientes = [...ids]
    const nombreDe = async (id: number): Promise<string | null> => {
      const campos = camposDe(id)
      if (!campos) return null
      // A passing failure gets a second try: without a name, «Subir todos» skips the episode.
      for (let intento = 0; intento < 2 && vivo; intento++) {
        try { return (await previewNomenclatureFields(id, campos, false)).torrent_name || null } catch { /* once more */ }
      }
      return null
    }
    const turno = async () => {
      while (vivo && pendientes.length) {
        const id = pendientes.shift()!
        const nombre = await nombreDe(id)
        if (vivo) setNombres(prev => new Map(prev).set(id, nombre))
      }
    }
    for (let i = 0; i < Math.min(A_LA_VEZ, ids.length); i++) void turno()
    return () => { vivo = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se calcula al entrar en el paso o cambiar la tanda; lo editado ya no cambia dentro del paso
  }, [activo, clave])

  return nombres
}
