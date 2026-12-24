import type { MediaInfoReport } from '../../api/library'
import { t } from '../../i18n'
import { IconoAviso } from '../Iconos'
import { InfoIcon } from '../InfoIcon'
import { Tooltip } from '../Tooltip'

// MediaInfo field/value table — shared by the single-file "Ver MediaInfo"
// card and the season target's per-episode accordion. `onSourceToolClick` makes the Source row's MediaInfo cell open the
// Source comparison.
export function MediaInfoTable({ report, onSourceToolClick }: {
  report: MediaInfoReport
  onSourceToolClick?: () => void
}) {
  if (!report.available) {
    return <p className="text-warning asist-t12 asist-m0"><IconoAviso /> {report.message}</p>
  }
  return (
    <div className="detail-card asist-tabla-caja asist-tabla-caja-mediainfo">
      <table className="asist-tabla asist-tabla-mediainfo">
        <colgroup>
          <col />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr>
            <th className="asist-th">{t('Campo')}</th>
            <th className="asist-th">MediaInfo</th>
            <th className="asist-th">eMuwarez</th>
          </tr>
        </thead>
        <tbody>
          {report.rows.map((r, i) => {
            const isSourceRow = r.field === 'Source'
            return (
              <tr key={i} className="asist-fila">
                <td className="asist-celda-mi asist-negrita">
                  <span className="asist-fila-info">
                    {r.field}
                    {r.help && <InfoIcon text={r.help} />}
                  </span>
                </td>
                <td className="asist-celda-mi asist-mono text-muted asist-romper">
                  {isSourceRow && onSourceToolClick ? (
                    <Tooltip content={t('Ver comparación del source')}>
                      <button type="button" className="source-bitrate-link" onClick={onSourceToolClick}>
                        {r.mediainfo}
                      </button>
                    </Tooltip>
                  ) : r.mediainfo}
                </td>
                <td className="asist-celda-mi asist-mono asist-romper">{r.emu}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
