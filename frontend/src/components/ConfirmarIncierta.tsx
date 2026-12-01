import { Modal } from './Modal'

// Antes de reintentar o volver a subir algo cuya subida se cortó mientras se enviaba al tracker: puede estar ya en él.
// `esperando`: aún no se puede (las comprobaciones se rehacen), y el «sí» espera.
export function ConfirmarIncierta({ titulo, tracker, verbo, esperando = false, onNo, onSi }: {
  titulo?: string; tracker: string; verbo: 'reintentar' | 'subir'; esperando?: boolean; onNo: () => void; onSi: () => void
}) {
  return (
    <Modal titulo={`${verbo === 'reintentar' ? 'Reintentar una subida' : 'Subir de nuevo algo'} que puede estar ya en el tracker`}
      onClose={onNo} className="sub-modal-520">
      <div className="modal-body">
        <p className="sub-t13">
          <strong>«{titulo}»</strong> se cortó mientras se enviaba a {tracker}: puede haberse subido aunque no llegara
          la respuesta.
        </p>
        <p className="sub-muted sub-t13">
          Compruébalo en {tracker} antes de {verbo}. Una subida pendiente de moderación no sale en la búsqueda, y si
          cambiaste el nombre se subiría dos veces.
        </p>
        <div className="sub-modal-pie">
          <button className="btn btn-secondary" type="button" autoFocus onClick={onNo}>No {verbo}</button>
          <button className="btn btn-primary" type="button" disabled={esperando} onClick={onSi}>Ya lo he comprobado: {verbo}</button>
        </div>
      </div>
    </Modal>
  )
}
