// Adónde lleva «Ir a …» en cada comprobación fallida (ids de services/upload_checks.py). Sin entrada, o con null,
// no se arregla en la app (el fichero, el disco, las variables del contenedor, un tracker que no responde).
import { useEffect, useRef, useState, type RefObject } from 'react'
import { t } from '../../i18n'
import type { UploadCheck } from '../../api/uploads'
import { useSeccionVisible } from '../../context/SeccionVisible'
import { CLAVE_IR_A_SECCION } from '../../pages/ajustes/tipos'
import type { Asistente, PestanaArchivo } from './useAsistente'

export type Arreglo =
  | { nombre: string; paso: 0 | 1 | 2; pestana?: PestanaArchivo; campo?: string }
  | { nombre: string; ajustes: string }

// En qué subida está la comprobación: un pack, una tanda de capítulos (sus pistas no se editan), y si hay paso 0.
export interface Contexto { pack: boolean; tanda: boolean; capitulos: boolean; seleccion: boolean }

// Los campos del paso 1 por el final de su id (useId + «-source»…): PasoArchivo y PasoTemporada los nombran igual.
const SOURCE = { nombre: 'Source', paso: 1, pestana: 'nomenclatura', campo: '[id$="-source"]' } as const

const ARREGLOS: Record<string, (c: UploadCheck, x: Contexto) => Arreglo | null> = {
  // De un fichero suelto, el Resumen ofrece el tipo ahí mismo; en una tanda, el Source del elemento.
  tipo: (_c, x) => x.tanda ? SOURCE : { nombre: t('Tipo'), paso: 2, campo: `select[aria-label="${t('Tipo de la copia')}"]` },
  // The language can't be written in the file: choosing it in «Pistas» would not help.
  idioma_audio: (c, x) => c.fix === 'file_not_editable' ? null
    : c.fix === 'tracks_mode_none' || c.fix === 'reflink_setting' ? { nombre: t('Subida en Configuración'), ajustes: 'subida' }
    : x.pack ? { nombre: t('Pistas sin idioma'), paso: 1, pestana: 'nomenclatura', campo: '[id*="-pista-"]' }
    : x.capitulos ? null
    : { nombre: t('Pistas'), paso: 1, pestana: 'pistas', campo: `select[aria-label^="${t('Idioma de la {pista}', { pista: '' })}"]` },
  season_pack: (c, x) => c.fix === 'provider'
    ? { nombre: t('Proveedor'), paso: 1, pestana: 'nomenclatura', campo: '[id$="-proveedor"], [id$="-proveedor-pack"]' }
    : c.fix === 'tag' ? { nombre: t('Tag'), paso: 1, pestana: 'nomenclatura', campo: '[id$="-tag"]' }
    : c.fix === 'incomplete' && x.seleccion ? { nombre: t('Contenido'), paso: 0 }
    : null,
  qbittorrent: () => ({ nombre: t('qBittorrent en Configuración'), ajustes: 'qbittorrent' }),
  imghosts: () => ({ nombre: t('Proveedores de imágenes en Configuración'), ajustes: 'proveedores-imagenes' }),
  // Solo la clave se arregla en Configuración; caído, lento o bloqueando la IP, no.
  emuwarez: c => c.fix === 'api_key' ? { nombre: t('eMuwarez en Configuración'), ajustes: 'emuwarez' } : null,
  // A BDRemux whose video is an encode: a warning (it doesn't block), with the way to change it.
  source: () => SOURCE,
}

// Another destination tracker's connection check (upload_checks.check_id_de: «tracker_<id>»): its key lives in «Otros
// trackers».
const ARREGLO_OTRO_TRACKER = (c: UploadCheck): Arreglo | null =>
  c.fix === 'api_key' ? { nombre: t('Otros trackers en Configuración'), ajustes: 'otros-trackers' } : null

// A failed check, or a warning that says how to fix it (`fix`).
export const arregloDe = (c: UploadCheck, x: Contexto): Arreglo | null => {
  if (c.status !== 'fail' && !(c.status === 'skip' && c.fix)) return null
  const de = ARREGLOS[c.id] ?? (c.id.startsWith('tracker_') ? ARREGLO_OTRO_TRACKER : undefined)
  return de?.(c, x) ?? null
}

// «Ir a …»: cambia de paso (y de elemento, en una tanda) y enfoca el campo, o abre la sección de Configuración. Va en
// PantallaAsistente tras el efecto que enfoca el paso, para que el campo se quede el foco.
export function useIrAlArreglo(a: Asistente, hoja: RefObject<HTMLElement | null>) {
  const [pendiente, setPendiente] = useState<{
    paso: 0 | 1 | 2; pestana?: PestanaArchivo; campo?: string; id: number | null; armado: boolean; pestanaPuesta?: boolean
  } | null>(null)
  const { step, targetId, targetIsSeason, pestana, elegirPestana, loading, episodePrepping, seasonPlanLoading, remuxLoading, runTrackRemux } = a
  // Tras cambiar el modo de las pistas en Configuración, el plan de pistas de un fichero se vuelve a pedir al volver.
  const seVe = useSeccionVisible()
  const recargarPistas = useRef(false)
  useEffect(() => {
    if (!seVe || !recargarPistas.current) return
    recargarPistas.current = false
    if (!targetIsSeason) void runTrackRemux()
  }, [seVe, targetIsSeason, runTrackRemux])
  useEffect(() => {
    if (!pendiente) return
    // Se fue a otro paso u otro elemento antes de llegar: ya no se enfoca nada.
    if (step !== pendiente.paso || (pendiente.id != null && targetId !== pendiente.id)) { setPendiente(null); return }
    if (pendiente.pestana && pestana !== pendiente.pestana) {
      // Una vez puesta, si cambia es que se eligió otra a mano: el salto se abandona.
      if (pendiente.pestanaPuesta) { setPendiente(null); return }
      elegirPestana(pendiente.pestana)
      setPendiente({ ...pendiente, pestanaPuesta: true })
      return
    }
    // Un pintado de margen: la carga del elemento nuevo empieza en un efecto y aún no se ve en este.
    if (!pendiente.armado) { setPendiente({ ...pendiente, armado: true }); return }
    if (loading || episodePrepping || seasonPlanLoading || (pestana === 'pistas' && remuxLoading)) return
    const raiz = hoja.current
    const campo = pendiente.campo ? raiz?.querySelector<HTMLElement>(pendiente.campo) : null
    // Sin el campo (otro Source, sin pistas que elegir), el panel de la pestaña o el paso, que ya tiene el foco.
    ;(campo ?? (pendiente.pestana ? raiz?.querySelector<HTMLElement>('[role="tabpanel"]') : null))?.focus()
    setPendiente(null)
  }, [pendiente, step, targetId, pestana, elegirPestana, loading, episodePrepping, seasonPlanLoading, remuxLoading, hoja])
  return (arreglo: Arreglo, id: number | null = null) => {
    if ('ajustes' in arreglo) {
      try { sessionStorage.setItem(CLAVE_IR_A_SECCION, arreglo.ajustes) } catch { /* ignore */ }
      if (arreglo.ajustes === 'subida') recargarPistas.current = true
      a.onNavigate?.('settings')
      return
    }
    if (id != null && arreglo.paso === 1) a.editarElemento(id)
    else a.setStep(arreglo.paso)
    // Si ya está en la pestaña pedida, cuenta como puesta: cambiarla después a mano también abandona el salto. Al cambiar
    // de elemento no: la pestaña se reinicia sola y eso no es elegir otra.
    const cambiaElemento = id != null && arreglo.paso === 1 && id !== targetId
    setPendiente({ paso: arreglo.paso, pestana: arreglo.pestana, campo: arreglo.campo, id: arreglo.paso === 1 ? id : null, armado: false,
      pestanaPuesta: !cambiaElemento && arreglo.pestana === pestana })
  }
}
