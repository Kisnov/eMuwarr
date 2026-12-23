import { useState } from 'react'
import { createPortal } from 'react-dom'
import type { UploadJob } from '../types/api'
import { copiarTexto } from '../utils/portapapeles'
import { ExternalLinkButtonIcon } from './DetailCard'
import { Modal } from './Modal'
import { useTooltip } from './Tooltip'
import { useSeccionVisible } from '../context/SeccionVisible'
import { t } from '../i18n'

// Tras subir algo que cubría una petición: copia la URL del torrent y abre la petición de eMuwarez, para pulsar
// «Fill» y pegarla. eMuwarez no tiene API para rellenarla desde aquí. Si el navegador no deja copiar, se enseña la
// URL para copiarla a mano.
// `compacto`: solo el icono, para la fila de la lista de Subidas (el nombre va en `aria-label` y en el tooltip).
export function RellenarPeticion({ job, compacto }: { job: UploadJob; compacto?: boolean }) {
  const [copiada, setCopiada] = useState(false)
  const [aMano, setAMano] = useState(false)
  const { triggerProps, tooltipNode } = useTooltip(t('Copia la URL del torrent y abre la petición para pegarla en «Fill»'))
  // The dialog is portaled out of the section: when the section is hidden (another one opened) it closes, or it would
  // float over the other section.
  const visible = useSeccionVisible()
  if (!visible && aMano) setAMano(false)
  const torrent = job.result_url
  const peticion = job.request_url
  if (job.status !== 'completed' || !torrent || !peticion) return null

  const rellenar = async () => {
    // La copia se lanza antes de abrir la pestaña (writeText pide el foco en esta página) y la pestaña se abre en el
    // mismo clic, sin esperar: tras un await el navegador puede darla por no pedida y bloquearla.
    const copia = copiarTexto(torrent)
    const ventana = window.open(peticion, '_blank')
    if (ventana) ventana.opener = null
    const ok = await copia
    setCopiada(ok)
    setAMano(!ok || !ventana)
  }

  return (
    <>
      {compacto ? (
        <button type="button" className="sub-accion sub-accion-primaria" aria-label={copiada ? t('URL copiada') : t('Rellenar petición')} onClick={rellenar} {...triggerProps}>
          <ExternalLinkButtonIcon />
          {tooltipNode}
        </button>
      ) : (
        <button type="button" className="btn btn-primary btn-sm" onClick={rellenar} {...triggerProps}>
          <ExternalLinkButtonIcon /> {copiada ? t('URL copiada') : t('Rellenar petición')}
          {tooltipNode}
        </button>
      )}
      {/* Fuera de la celda fija de acciones, donde el modal quedaría atrapado bajo la columna, pero dentro de .hud-app:
          en el body perdía el estilo del HUD. */}
      {aMano && createPortal(<CopiarAMano url={torrent} peticion={peticion} copiadaYa={copiada} onClose={() => setAMano(false)} />,
        document.querySelector('.hud-app') ?? document.body)}
    </>
  )
}

function CopiarAMano({ url, peticion, copiadaYa, onClose }: { url: string; peticion: string; copiadaYa: boolean; onClose: () => void }) {
  const [copiada, setCopiada] = useState(copiadaYa)
  return (
    <Modal titulo={copiadaYa ? t('Abre la petición') : t('Copia la URL del torrent')} onClose={onClose} className="modal-estrecho">
      <div className="modal-body">
        <p className="rellenar-texto">
          {copiadaYa
            ? t('La URL del torrent ya está copiada, pero el navegador ha bloqueado la pestaña. Abre la petición y pégala con «Fill».')
            : t('El navegador no me deja copiarla solo (suele pasar al abrir la app por http). Cópiala a mano y pégala en la petición, con «Fill».')}
        </p>
        <input
          className="rellenar-url"
          readOnly
          autoFocus
          value={url}
          aria-label={t('URL del torrent')}
          onFocus={e => e.currentTarget.select()}
        />
        <div className="modal-actions">
          <button type="button" className="btn btn-primary btn-sm" onClick={async () => setCopiada(await copiarTexto(url))}>
            {copiada ? t('Copiada') : t('Copiar')}
          </button>
          <a className="btn btn-secondary btn-sm" href={peticion} target="_blank" rel="noreferrer">{t('Abrir la petición')}</a>
        </div>
      </div>
    </Modal>
  )
}
