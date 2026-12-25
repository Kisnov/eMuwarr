// Cómo va la subida que se prepara en el asistente, para fuera de su pantalla: una frase corta para el menú y, si las
// comprobaciones terminan mientras se mira otra sección, un aviso en la campana.
import { useEffect, useRef } from 'react'
import { t } from '../../i18n'
import { avisarSubidaPreparada } from '../../api/notifications'
import { useSeccionVisible } from '../../context/SeccionVisible'
import type { Asistente } from './useAsistente'

export interface Avance {
  texto: string
  // La pasada de comprobaciones sigue en marcha.
  comprobando?: boolean
  // La pasada terminó: cuántos elementos se pueden subir, o que se cortó sin resultado.
  resultado?: { total: number; bloqueadas: number; incompleta?: boolean }
}

export function avanceDe(a: Asistente): Avance | null {
  const { step, batchQueue, batchPhase } = a
  if (step !== 2) return null
  if (batchQueue.length > 1) {
    const total = batchQueue.length
    if (batchPhase === 'processing') return { texto: t('encolando') }
    if (batchPhase === 'done') {
      // Acabar el recorrido no es haber encolado: cada elemento pudo fallar por su cuenta.
      const encoladas = a.batchResults.filter(r => r.status === 'queued').length
      return { texto: encoladas === a.batchResults.length ? t('encolada')
        : encoladas === 0 ? t('no se encoló nada') : t('{n} de {total} encoladas', { n: encoladas, total: a.batchResults.length }) }
    }
    if (a.batchChecksError) return { texto: t('no se pudo comprobar'), resultado: { total, bloqueadas: 0, incompleta: true } }
    // Por dónde va la pasada, no cuántos resultados hay: al repetirla quedan los de antes hasta que se rehacen.
    if (a.batchChecksLoading) return { texto: t('comprobando {n} de {total}', { n: Math.min(a.batchChecksIndex + 1, total), total }), comprobando: true }
    if (a.mirandoNormas || !a.batchEnvChecks || !batchQueue.every(id => a.batchContentChecks.has(id))) return { texto: t('comprobando'), comprobando: true }
    // Sin el entorno (qBittorrent, eMuwarez, la carpeta de salida) no se sube ninguna.
    const bloqueadas = a.batchEnvChecks.ready
      ? batchQueue.filter(id => a.batchContentChecks.get(id)?.ready === false).length : total
    // «Subir todas» también pide un tracker elegido: sin él no está lista, y no hay nada que anunciar.
    if (bloqueadas < total && !a.destinoSubida) return { texto: t('falta elegir tracker') }
    const texto = bloqueadas === 0 ? t('lista para subir')
      : bloqueadas === total ? t('no se puede subir')
      : bloqueadas === 1 ? t('{n} de {total} no se puede subir', { n: bloqueadas, total }) : t('{n} de {total} no se pueden subir', { n: bloqueadas, total })
    return { texto, resultado: { total, bloqueadas } }
  }
  if (a.uploading) return { texto: t('encolando') }
  if (a.checksLoading || a.mirandoNormas) return { texto: t('comprobando'), comprobando: true }
  if (a.checksError) return { texto: t('no se pudo comprobar'), resultado: { total: 1, bloqueadas: 0, incompleta: true } }
  if (!a.checks) return null
  if (!a.checks.ready) return { texto: t('no se puede subir'), resultado: { total: 1, bloqueadas: 1 } }
  if (a.canUpload) return { texto: t('lista para subir'), resultado: { total: 1, bloqueadas: 0 } }
  // Las comprobaciones pasan, pero «Subir» pide además un tracker elegido que lo admita por sus normas. Mientras las
  // de alguno no han llegado aún, se sigue comprobando; con ellas, no se puede subir hasta revisar los trackers.
  if (a.hayOtros && a.destinos.some(d => !a.reglas.has(d.id))) return { texto: t('comprobando'), comprobando: true }
  return { texto: t('revisa los trackers'), resultado: { total: 1, bloqueadas: 1 } }
}

export function useAvance(a: Asistente, onAvance?: (avance: string | null) => void) {
  const seVe = useSeccionVisible()
  const avance = avanceDe(a)
  const texto = avance?.texto ?? null
  const alCambiar = useRef(onAvance)
  alCambiar.current = onAvance
  useEffect(() => { alCambiar.current?.(texto) }, [texto])

  // Al pasar de «comprobando» a tener resultado, y solo si no se está mirando. Un resultado igual al último anunciado
  // no se repite: la pasada puede rehacerse sola (llegan las normas de otro tracker) y acabar en lo mismo.
  const comprobando = !!avance?.comprobando
  const resultado = avance?.resultado
  const clave = resultado ? `${resultado.total}|${resultado.bloqueadas}|${resultado.incompleta ? 1 : 0}` : null
  const comprobaba = useRef(false)
  const anunciado = useRef<string | null>(null)
  const oculta = useRef(!seVe)
  oculta.current = !seVe
  const { id, title } = a.item
  useEffect(() => {
    if (comprobando) { comprobaba.current = true; return }
    if (!resultado || !comprobaba.current) return
    comprobaba.current = false
    if (!oculta.current || anunciado.current === clave) return
    anunciado.current = clave
    // Si el aviso no llega, la subida sigue ahí: el menú ya dice cómo ha quedado.
    void avisarSubidaPreparada({ item_id: id, titulo: title, ...resultado }).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `clave` resume `resultado`, que es un objeto nuevo en cada pintado
  }, [comprobando, clave, id, title])
}
