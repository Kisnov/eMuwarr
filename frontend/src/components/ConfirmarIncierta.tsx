import { Modal } from './Modal'
import { t, tj } from '../i18n'

// Antes de reintentar o volver a subir algo cuya subida se cortó mientras se enviaba al tracker: puede estar ya en él.
// `esperando`: aún no se puede (las comprobaciones se rehacen), y el «sí» espera.
// `yaSubido`: its torrent IS on the tracker (the upload failed or was cancelled afterwards); it is uploaded again only
// if the tracker deleted it. `reenviable`: «Reenviar a qBittorrent» can seed it (it has the torrent's id and files).
export function ConfirmarIncierta({ titulo, tracker, verbo, esperando = false, yaSubido = false, reenviable = false, onNo, onSi }: {
  titulo?: string; tracker: string; verbo: 'reintentar' | 'subir'; esperando?: boolean; yaSubido?: boolean
  reenviable?: boolean; onNo: () => void; onSi: () => void
}) {
  const retry = verbo === 'reintentar'
  if (yaSubido) {
    return (
      <Modal titulo={t('Ya está en {tracker}', { tracker })} onClose={onNo} className="sub-modal-520">
        <div className="modal-body">
          <p className="sub-t13">
            {tj('El torrent de {title} ya se subió a {tracker}, aunque la subida no terminó.',
              { title: <strong>«{titulo}»</strong>, tracker })}
          </p>
          <p className="sub-muted sub-t13">
            {reenviable
              ? t('Usa «Reenviar a qBittorrent» en esa subida para sembrarlo. Vuelve a subirlo solo si el tracker lo ha borrado.')
              : t('Comprueba en {tracker} que sigue ahí. Vuelve a subirlo solo si el tracker lo ha borrado.', { tracker })}
          </p>
          {/* The old upload keeps owning the prepared file (and qBittorrent may still hold it): both go first. */}
          <p className="sub-muted sub-t13">
            {t('Antes de volver a subirlo, quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra) y borra esa subida de la lista: si no, la preparación falla.')}
          </p>
          <div className="sub-modal-pie">
            <button className="btn btn-secondary" type="button" autoFocus onClick={onNo}>{retry ? t('No reintentar') : t('No subir')}</button>
            <button className="btn btn-primary" type="button" disabled={esperando} onClick={onSi}>{t('Lo han borrado: subir otra vez')}</button>
          </div>
        </div>
      </Modal>
    )
  }
  return (
    <Modal titulo={retry ? t('Reintentar una subida que puede estar ya en el tracker') : t('Subir de nuevo algo que puede estar ya en el tracker')}
      onClose={onNo} className="sub-modal-520">
      <div className="modal-body">
        <p className="sub-t13">
          {tj('{title} se cortó mientras se enviaba a {tracker}: puede haberse subido aunque no llegara la respuesta.',
            { title: <strong>«{titulo}»</strong>, tracker })}
        </p>
        <p className="sub-muted sub-t13">
          {retry
            ? t('Compruébalo en {tracker} antes de reintentar. Una subida pendiente de moderación no sale en la búsqueda, y si cambiaste el nombre se subiría dos veces.', { tracker })
            : t('Compruébalo en {tracker} antes de subir. Una subida pendiente de moderación no sale en la búsqueda, y si cambiaste el nombre se subiría dos veces.', { tracker })}
        </p>
        <div className="sub-modal-pie">
          <button className="btn btn-secondary" type="button" autoFocus onClick={onNo}>{retry ? t('No reintentar') : t('No subir')}</button>
          <button className="btn btn-primary" type="button" disabled={esperando} onClick={onSi}>{retry ? t('Ya lo he comprobado: reintentar') : t('Ya lo he comprobado: subir')}</button>
        </div>
      </div>
    </Modal>
  )
}
