// Cómo va la subida que se prepara en el asistente, para fuera de su pantalla: una frase corta para el menú y, si las
// comprobaciones terminan mientras se mira otra sección, un aviso en la campana.
import { useEffect, useRef } from 'react'
import { avisarSubidaPreparada } from '../../api/notifications'
import { useSeccionVisible } from '../../context/SeccionVisible'
import type { Asistente } from './useAsistente'

export interface Avance {
  texto: string
  // Las comprobaciones han terminado y se sabe cuántos elementos se pueden subir.
  resultado?: { total: number; bloqueadas: number }
}

export function avanceDe(a: Asistente): Avance | null {
  const { step, batchQueue, batchPhase, batchIndex } = a
  if (step !== 2) return null
  if (batchQueue.length > 1) {
    const total = batchQueue.length
    if (batchPhase === 'processing') return { texto: `encolando ${Math.min(batchIndex + 1, total)} de ${total}` }
    if (batchPhase === 'done') return { texto: 'encolada' }
    const comprobadas = batchQueue.filter(id => a.batchContentChecks.has(id)).length
    if (a.batchChecksError) return { texto: 'no se pudo comprobar' }
    if (a.batchChecksLoading || !a.batchEnvChecks || comprobadas < total) {
      return { texto: `comprobando ${Math.min(comprobadas + 1, total)} de ${total}` }
    }
    // Sin el entorno (qBittorrent, eMuwarez, la carpeta de salida) no se sube ninguna.
    const bloqueadas = a.batchEnvChecks.ready
      ? batchQueue.filter(id => a.batchContentChecks.get(id)?.ready === false).length : total
    const texto = bloqueadas === 0 ? 'lista para subir'
      : bloqueadas === total ? 'no se puede subir'
      : `${bloqueadas} de ${total} no se ${bloqueadas === 1 ? 'puede' : 'pueden'} subir`
    return { texto, resultado: { total, bloqueadas } }
  }
  if (a.uploading) return { texto: 'encolando' }
  if (a.checksLoading) return { texto: 'comprobando' }
  if (a.checksError) return { texto: 'no se pudo comprobar' }
  if (!a.checks) return null
  return a.checks.ready
    ? { texto: 'lista para subir', resultado: { total: 1, bloqueadas: 0 } }
    : { texto: 'no se puede subir', resultado: { total: 1, bloqueadas: 1 } }
}

export function useAvance(a: Asistente, onAvance?: (avance: string | null) => void) {
  const seVe = useSeccionVisible()
  const avance = avanceDe(a)
  const texto = avance?.texto ?? null
  const alCambiar = useRef(onAvance)
  alCambiar.current = onAvance
  useEffect(() => { alCambiar.current?.(texto) }, [texto])

  // Una vez por pasada: al pasar de «comprobando» a tener resultado, y solo si no se está mirando.
  const total = avance?.resultado?.total
  const bloqueadas = avance?.resultado?.bloqueadas
  const comprobaba = useRef(false)
  const oculta = useRef(!seVe)
  oculta.current = !seVe
  const { id, title } = a.item
  useEffect(() => {
    if (total === undefined || bloqueadas === undefined) {
      comprobaba.current = texto?.startsWith('comprobando') ?? false
      return
    }
    if (!comprobaba.current) return
    comprobaba.current = false
    // Si el aviso no llega, la subida sigue ahí: el menú ya dice cómo ha quedado.
    if (oculta.current) void avisarSubidaPreparada({ item_id: id, titulo: title, total, bloqueadas }).catch(() => {})
  }, [texto, total, bloqueadas, id, title])
}
