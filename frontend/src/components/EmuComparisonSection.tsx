import { useState, useEffect } from 'react'
import { createPortal } from 'react-dom'
import { getEmuComparison, type EmuComparison } from '../api/library'
import { formatBytes } from '../utils/format'
import { InfoIcon } from './InfoIcon'
import { useTooltip } from './Tooltip'
import {
  ValueChip, TechChip, ResolutionValueIcon, SourceValueIcon,
  VideoCodecValueIcon, LanguageValueIcon, SizeValueIcon,
} from './DetailCard'
import { ServiceIcon } from './ServiceIcon'
import { Modal } from './Modal'
import { GruposDeRelease } from './GruposDeRelease'
import { t } from '../i18n'
import { useSeccionVisible } from '../context/SeccionVisible'

// Three-state summary shown in the "eMuwarez" field chip (Información
// técnica card) — collapses EmuComparison's several branches (not in
// catalog, only-loose-episodes, the server's conclusion) down to the three
// words the user actually wants to see at a glance. «Aportas» es la mejora que concluye el servidor.
export type EmuFieldStatus = 'si' | 'no' | 'aportas'

function summarize(data: EmuComparison | null): EmuFieldStatus | null {
  if (!data || !data.available) return null
  const notInCatalog = data.in_catalog === 0 || data.matches.length === 0
  if (notInCatalog) return 'no'
  if (data.only_episodes) return data.have_all_episodes ? 'aportas' : 'si'
  if (aportaAlgo(data)) return 'aportas'
  return 'si'
}

// What the server concludes your copy adds: a trump, or among other resolutions a higher one or Spanish audio.
const aportaAlgo = (data: EmuComparison | null) => data?.conclusion?.nivel === 'trump'
  || (!!data?.aportes?.length && data.conclusion?.nivel === 'otra-resolucion')

const STATUS_LABEL: Record<EmuFieldStatus, string> = { si: t('Sí'), no: t('No'), aportas: t('Aportas') }

// The "eMuwarez" field in Información técnica — fetches the comparison
// itself (same call EmuComparisonContent's data comes from) and shows a
// three-state chip (Sí/No/Aportas). Blinks green whenever there's something
// you could actually act on right now: "Aportas" always (you'd contribute
// something new), "No" only if you HAVE a local copy to upload — a "No" for
// content you don't even have yet (Faltante) isn't actionable at all (there's
// nothing to upload), so it stays the normal static blue border, same as a
// plain "Sí" (already there, nothing better to add).
export function EmuFieldChip({ itemId }: { itemId: number }) {
  const [data, setData] = useState<EmuComparison | null>(null)
  const [loading, setLoading] = useState(true)
  const [showModal, setShowModal] = useState(false)
  // The dialog is portaled out of the section: when the section is hidden (another one opened) it closes, or it would
  // float over the other section.
  const visible = useSeccionVisible()
  if (!visible && showModal) setShowModal(false)

  useEffect(() => {
    let alive = true
    setLoading(true)
    getEmuComparison(itemId)
      .then(d => { if (alive) setData(d) })
      .catch(() => { if (alive) setData(null) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [itemId])

  const status = summarize(data)

  if (loading || status === null) {
    return <span className="muted">—</span>
  }

  const hasLocal = data?.mine_available ?? (data?.mine?.size != null)
  const blink = (status === 'no' && hasLocal) || status === 'aportas' ? 'new' : undefined

  return (
    <>
      <ValueChip as="button" linkable blink={blink} onClick={() => setShowModal(true)} title={t('Ver comparación con eMuwarez')}>
        <span className="brand-icon comp-icono-marca">
          <ServiceIcon type="emu" size={15} />
        </span>
        <span className="txt">{STATUS_LABEL[status]}</span>
      </ValueChip>
      {showModal && createPortal(
        <Modal titulo={t('Comparación con eMuwarez')} onClose={() => setShowModal(false)} className="modal-wide comp-modal-emu">
          <div className="modal-body">
            <EmuComparisonContent data={data} />
          </div>
        </Modal>,
        // Fuera de la tarjeta de la ficha, pero dentro de .hud-app: en body perdía el estilo del HUD.
        document.querySelector('.hud-app') ?? document.body,
      )}
    </>
  )
}

// Detail-card comparison content: your copy vs every eMuwarez torrent that
// matches this movie/season, plus the summary of what you'd add ("Aportes").
// Pure — takes already-fetched data, no fetch of its own (EmuFieldChip above
// owns that) — so it can be dropped into a modal without a second request.
export function EmuComparisonContent({ data }: { data: EmuComparison | null }) {
  const notInCatalog = !!data && (data.in_catalog === 0 || data.matches.length === 0)
  const aportes = data?.aportes ?? []
  const mejora = aportaAlgo(data)
  const mine = data?.mine
  // You only have a real copy to compare if the file is on disk. For a
  // "Faltante" item there's nothing local, so the "Tu copia" row is hidden and
  // the verdict changes accordingly.
  const hasLocal = data?.mine_available ?? (mine?.size != null)

  // If your copy matches a candidate on EVERY visible field (resolution,
  // source, codec, Spanish, size), it's presumed to come from eMuwarez — show
  // that candidate's name on the "Tu copia" row.
  const norm = (v?: string | null) => (v ?? '').trim().toLowerCase()
  const matchedCandidate = mine
    ? data?.matches.find(m =>
        norm(m.resolution) === norm(mine.resolution) &&
        norm(m.source) === norm(mine.source) &&
        norm(m.codec) === norm(mine.codec) &&
        (m.has_spanish === 1) === !!mine.has_es &&
        mine.size != null && m.size != null && formatBytes(mine.size) === formatBytes(m.size),
      )
    : null
  const matchedNameTip = useTooltip(matchedCandidate?.name ?? null)

  if (!data || !data.available) {
    return (
      <span className="comp-mensaje">
        {data?.message ?? t('Sincroniza con eMuwarez para ver la comparación.')}
      </span>
    )
  }

  return (
    <>
      <div className="comp-veredicto">
        {!hasLocal ? (
          notInCatalog ? (
            <span className="comp-veredicto-txt comp-secundario">{t('No lo tienes descargado y no está en eMuwarez todavía')}</span>
          ) : (
            <span className="comp-veredicto-txt comp-acento">{t('Está en eMuwarez, pero aún no lo tienes descargado')}</span>
          )
        ) : notInCatalog ? (
          <span className="comp-veredicto-txt comp-disponible">{t('No está en eMuwarez · Contenido único')}</span>
        ) : data.only_episodes ? (
          <span className="comp-veredicto-txt comp-pendiente">
            {data.have_all_episodes
              ? t('Los capítulos ya están en eMuwarez (sueltos), no hay season pack · tienes todos, podrías aportar el pack de temporada.')
              : t('Los capítulos ya están en eMuwarez (sueltos), no hay season pack (podrías aportar el pack si tienes todos).')}
          </span>
        ) : (
          // Lo que concluye el servidor y, si es una mejora, en qué.
          <>
            <span className={`comp-veredicto-txt${mejora ? '' : ' comp-secundario'}`}>{data.conclusion?.texto}</span>
            {mejora && aportes.map((a, i) => (
              <span key={i} className="comp-chip-aporte">{a.detail}</span>
            ))}
          </>
        )}
      </div>

      {!notInCatalog && (
        <div className="comp-scroll-x">
          <table className="data-table comp-tabla">
            <thead>
              <tr>
                <th>{t('Contenido')}</th>
                <th>{t('Resolución')}</th>
                <th>{t('Source')}</th>
                <th>{t('Grupo')}</th>
                <th>{t('Códec')}</th>
                <th><span className="comp-th-icono">{t('Español')} <InfoIcon text={t('El idioma español se deduce del nombre del torrent; «?» = desconocido.')} /></span></th>
                <th>{t('Tamaño')}</th>
                <th><span className="comp-th-icono">{t('Nombre del Torrent')} <InfoIcon text={t('Si todos los campos coinciden con algún candidato, se presupone que tu copia proviene de eMuwarez.')} /></span></th>
              </tr>
            </thead>
            <tbody>
              {mine && hasLocal && (
                <tr className="comp-fila-tuya">
                  <td className="comp-tuya">{t('Tu copia')}</td>
                  <td className="comp-nowrap"><TechChip icon={ResolutionValueIcon} value={mine.resolution} /></td>
                  <td className="comp-nowrap"><TechChip icon={SourceValueIcon} value={mine.source} /></td>
                  <td className="comp-nowrap">
                    {mine.release_groups?.length ? <GruposDeRelease grupos={mine.release_groups} junto /> : <span className="detcard-atenuado">—</span>}
                  </td>
                  <td className="comp-nowrap"><TechChip icon={VideoCodecValueIcon} value={mine.codec} /></td>
                  <td className="comp-nowrap"><TechChip icon={LanguageValueIcon} value={mine.has_es ? t('Sí') : null} /></td>
                  <td className="comp-nowrap"><TechChip icon={SizeValueIcon} value={formatBytes(mine.size)} /></td>
                  {matchedCandidate ? (
                    <td
                      className="comp-nombre"
                      {...matchedNameTip.triggerProps}
                    >
                      {matchedCandidate.name}
                      {matchedNameTip.tooltipNode}
                    </td>
                  ) : (
                    <td className="comp-vacio">—</td>
                  )}
                </tr>
              )}
              {data.matches.map((m, i) => (
                <tr key={i} className={m === matchedCandidate ? 'comp-fila-coincide' : undefined}>
                  <td className="comp-origen">eMuwarez</td>
                  <td className="comp-nowrap"><TechChip icon={ResolutionValueIcon} value={m.resolution} /></td>
                  <td className="comp-nowrap"><TechChip icon={SourceValueIcon} value={m.source} /></td>
                  <td className="comp-nowrap">
                    {m.release_group ? <GruposDeRelease grupos={[m.release_group]} junto /> : <span className="detcard-atenuado">—</span>}
                  </td>
                  <td className="comp-nowrap"><TechChip icon={VideoCodecValueIcon} value={m.codec} /></td>
                  <td className="comp-nowrap"><TechChip icon={LanguageValueIcon} value={m.has_spanish === 1 ? t('Sí') : m.has_spanish === 0 ? t('No') : '?'} /></td>
                  <td className="comp-nowrap"><TechChip icon={SizeValueIcon} value={formatBytes(m.size)} /></td>
                  <TorrentNameCell name={m.name} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

function TorrentNameCell({ name }: { name: string | null | undefined }) {
  const { triggerProps, tooltipNode } = useTooltip(name ?? null)
  return (
    <td
      className="comp-nombre"
      {...triggerProps}
    >
      {name}
      {tooltipNode}
    </td>
  )
}
