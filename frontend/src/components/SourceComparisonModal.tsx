import type { SourceComparison } from '../api/nomenclature'
import { Modal } from './Modal'
import { t } from '../i18n'

// Opened from the button next to Source and from the Source row of «Ver MediaInfo».
export function SourceComparisonModal({ comparison, onClose }: { comparison: SourceComparison; onClose: () => void }) {
  return (
    <Modal titulo={t('Comparación del Source')} onClose={onClose} className="modal-wide comp-modal-fuente">
      <div className="modal-body">
        <div className="detail-card comp-caja">
          <table className="comp-tabla-fuente">
            <thead>
              <tr>
                <th className="comp-th">{t('Nombre del archivo')}</th>
                <th className="comp-th">Radarr/Sonarr</th>
              </tr>
            </thead>
            <tbody>
              <tr className="comp-fila-borde">
                <td className="comp-celda-mono">{comparison.from_name || '—'}</td>
                <td className="comp-celda-mono">{comparison.from_radarr || '—'}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </Modal>
  )
}
