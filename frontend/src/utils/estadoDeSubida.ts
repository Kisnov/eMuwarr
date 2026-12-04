import type { SeedingResponse } from '../api/seeding'
import type { UploadJob } from '../types/api'
import { claseSeeding, seedingDe } from './seeding'
import { t } from '../i18n'
import { currentPhaseInfo, phaseLabel, progressCounter, queuedWaitText, statusLabel } from './uploadStatus'

// El chip de una subida que eMuwarez aún no enseña, con su ayuda (la marca sale de «Tus subidas», leída cada 6 h).
export const PENDIENTE_MODERACION = {
  texto: t('Pendiente de moderación'),
  clase: 'badge status-partial',
  ayuda: t('eMuwarez aún no enseña este torrent: está pendiente de moderación (hasta 24 h). Se deduce de «Tus subidas», que lee la tarea «Leer tus subidas»: una subida recién aprobada puede seguir marcada un rato, y una rechazada o borrada se ve igual.'),
}

// El estado de una subida tal como lo abre el detalle: una frase, su tono (el único color de la cabecera) y,
// si falló o quedó a medias, el motivo.
export type Tono = 'ok' | 'aviso' | 'error' | 'curso' | 'neutro'

export interface EstadoVisible {
  tono: Tono
  simbolo: string
  titulo: string
  // Lo que acompaña al título: la fase en curso, el puesto en la cola…
  resumen?: string
  // Por qué falló, o qué quedó a medias.
  motivo?: string
  // El tiempo transcurrido, aparte para que no se anuncie entero en cada cambio.
  transcurrido?: string
  // El estado en qBittorrent de una subida completada, con la clase de insignia de Seeding.
  seeding?: { texto: string; clase: string }
  // Completada, pero eMuwarez aún no la enseña (ver PENDIENTE_MODERACION).
  pendienteModeracion?: boolean
}

// Llegó a eMuwarez pero el añadido a qBittorrent falló (la fase queda «fallida» aunque la subida esté completada).
export function noLlegoAQbit(job: UploadJob): boolean {
  return job.progress?.phases?.some(p => p.key === 'qbittorrent_add' && p.status === 'failed') ?? false
}

function pasoDe(job: UploadJob, estado: string): string | undefined {
  return job.pasos?.find(p => p.estado === estado)?.nombre
}

export function estadoVisible(job: UploadJob, seeding: SeedingResponse | null): EstadoVisible {
  const tracker = job.tracker_nombre || 'eMuwarez'  // el de la subida (N.O.B.S, Milnueve…)
  switch (job.status) {
    case 'completed': {
      const i = seedingDe(seeding, job.id)
      const enQbit = i ? { texto: t('{label} en qBittorrent', { label: i.etiqueta }), clase: claseSeeding(i.estado) } : undefined
      const sinQbit = noLlegoAQbit(job)
      const titulo = job.result_url ? t('Subido a {tracker}', { tracker }) : t('Subida completada')
      const pendienteModeracion = job.pendiente_moderacion || undefined
      if (sinQbit) {
        return { tono: 'aviso', simbolo: '!', titulo, seeding: enQbit, pendienteModeracion,
          motivo: job.puede_reenviar_qbit
            ? t('El torrent está en {tracker}, pero no se pudo añadir a qBittorrent: usa «Reenviar a qBittorrent» o añádelo a mano.', { tracker })
            : t('El torrent está en {tracker}, pero no se pudo añadir a qBittorrent: añádelo a mano para sembrarlo.', { tracker }) }
      }
      return { tono: 'ok', simbolo: '✓', titulo, seeding: enQbit, pendienteModeracion }
    }
    case 'failed': {
      const paso = pasoDe(job, 'fallido')
      return { tono: 'error', simbolo: '✕', titulo: paso ? t('Falló en «{step}»', { step: paso }) : t('La subida falló'),
        motivo: job.puede_reenviar_qbit
          ? t('El torrent ya está en {tracker}: usa «Reenviar a qBittorrent» para sembrarlo.', { tracker })
          : job.error_message || undefined }
    }
    case 'cancelled': {
      const paso = pasoDe(job, 'cancelado')
      return { tono: 'neutro', simbolo: '■', titulo: paso ? t('Cancelada en «{step}»', { step: paso }) : t('Subida cancelada'),
        motivo: job.error_message || undefined }
    }
    case 'running':
    case 'preparing': {
      const info = currentPhaseInfo(job)
      const fase = info?.label ?? phaseLabel(job.progress_phase, job)
      const contador = progressCounter(job)
      return { tono: 'curso', simbolo: '●', titulo: t('Subiendo'),
        resumen: `${fase}${info?.counterText ? ` (${info.counterText})` : ''}`, transcurrido: contador || undefined }
    }
    case 'queued':
      return { tono: 'curso', simbolo: '●', titulo: t('En cola'), resumen: queuedWaitText(job) }
    case 'staging':
      return { tono: 'curso', simbolo: '●', titulo: t('Preparando'), resumen: t('Generando nomenclatura') }
    case 'ready':
      return { tono: 'neutro', simbolo: '○', titulo: t('Lista para subir') }
    default:
      return { tono: 'neutro', simbolo: '○', titulo: statusLabel(job.status) }
  }
}
