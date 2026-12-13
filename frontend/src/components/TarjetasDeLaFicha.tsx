import { Fragment } from 'react'
import type { LibraryItemResponse, InstanceSafeResponse } from '../types/api'
import { StatusBadge } from './StatusBadge'
import { CampoPeticion, PeticionesDebajo } from './CampoPeticion'
import { EmuFieldChip } from './EmuComparisonSection'
import { formatDate, formatItemType } from '../utils/format'
import { t } from '../i18n'
import { buildDeepLink, idVerifyUrl } from '../utils/libraryItem'
import { ExternalIdLink } from './ExternalIdLink'
import { ServiceLabel } from './ServiceIcon'
import { useTooltip } from './Tooltip'
import {
  Card, FieldRow, ValueChip, ValueIcon,
  StatusCardIcon, ExternalIdsCardIcon, TypeValueIcon, CalendarValueIcon,
} from './DetailCard'
import { TARJETA, COMPACT_CARD } from './TarjetaInfoTecnica'

// «Estado de la biblioteca» e «Identificadores externos» de un elemento: las mismas tarjetas en su ficha y junto al
// asistente de subida.

export function TarjetaEstado({ item, instances = [], onOpenRequest, conEmu = false, compact }: {
  item: LibraryItemResponse
  /** Para enlazar el origen con su Radarr o Sonarr; sin ellas va sin enlace. */
  instances?: InstanceSafeResponse[]
  /** Abre una petición en su ficha de Peticiones (la fila «Petición»). */
  onOpenRequest?: (requestId: number) => void
  /** La fila «eMuwarez», que pide la comparación con el catálogo. El asistente ya la enseña en su paso. */
  conEmu?: boolean
  /** Tighter: the upload wizard's facts rail. */
  compact?: boolean
}) {
  const deepLink = buildDeepLink(item, instances)
  // Same restriction the old standalone "Comparación con eMuwarez" section
  // used: series is a rollup (drill into seasons instead), episodes roll
  // into their season — only movie/season/episode have a real comparison.
  const isEmuComparable = item.item_type === 'movie' || item.item_type === 'season' || item.item_type === 'episode'
  const originTip = useTooltip(deepLink ? t('Abrir en {name}', { name: item.instance_name ?? item.instance_type ?? '' }) : null)
  return (
    <Card title={t('Estado de la biblioteca')} icon={<StatusCardIcon />} {...(compact ? COMPACT_CARD : TARJETA)}>
      <FieldRow label={t('Tipo')}>
        <ValueChip><ValueIcon><TypeValueIcon /></ValueIcon><span className="txt">{formatItemType(item.item_type)}</span></ValueChip>
      </FieldRow>
      <FieldRow label={t('Origen')}>
        {item.instance_type
          ? (
            <ValueChip linkable>
              {deepLink
                ? <a className="hover-link" href={deepLink} target="_blank" rel="noreferrer" {...originTip.triggerProps}><ServiceLabel type={item.instance_type} label={item.instance_name ?? item.instance_type} size={15} />{originTip.tooltipNode}</a>
                : <ServiceLabel type={item.instance_type} label={item.instance_name ?? item.instance_type} size={15} />}
            </ValueChip>
          )
          : <span className="muted">—</span>}
      </FieldRow>
      <FieldRow label={t('Estado')}><StatusBadge status={item.local_status} type="local" /></FieldRow>
      <FieldRow label={t('Petición')}>
        <CampoPeticion itemType={item.item_type} requestStatus={item.request_status} peticion={item.peticion}
          onAbrirPeticion={onOpenRequest} />
      </FieldRow>
      <PeticionesDebajo itemType={item.item_type} debajo={item.peticiones_debajo} onAbrirPeticion={onOpenRequest} max={compact ? 3 : undefined} />
      {conEmu && isEmuComparable && (
        <FieldRow label="eMuwarez">
          <EmuFieldChip itemId={item.id} />
        </FieldRow>
      )}
      <FieldRow label={t('Ruta')}>
        <span className="bibdet-ruta" translate="no">
          {compact ? breakAfterSlashes(item.prepared_path || item.path || '—') : item.prepared_path || item.path || '—'}
        </span>
      </FieldRow>
      <FieldRow label={t('Actualizado')}>
        <ValueChip><ValueIcon><CalendarValueIcon /></ValueIcon><span className="txt">{formatDate(item.updated_at)}</span></ValueChip>
      </FieldRow>
    </Card>
  )
}

// The path in pieces that end at a «/» (the rail's narrow column, where each piece is an inline-block): it wraps between
// folders, not inside a name, unless a name alone is wider than the line.
function breakAfterSlashes(path: string): React.ReactNode {
  const parts = path.split('/')
  return parts.map((part, i) => {
    const last = i === parts.length - 1
    if (last && !part) return null
    return (
      <Fragment key={i}>
        <span className="bibdet-ruta-trozo">{last ? part : `${part}/`}</span>
        {!last && <wbr />}
      </Fragment>
    )
  })
}

export function TarjetaIdentificadores({ item, compact }: { item: LibraryItemResponse; compact?: boolean }) {
  const isTv = item.item_type !== 'movie'
  return (
    <Card title={t('Identificadores externos')} icon={<ExternalIdsCardIcon />} {...(compact ? COMPACT_CARD : TARJETA)}>
      <FieldRow label="TMDb">
        {item.tmdb_id ? <ValueChip linkable={Boolean(idVerifyUrl('tmdb', item.tmdb_id, isTv))}><ExternalIdLink id={item.tmdb_id} href={idVerifyUrl('tmdb', item.tmdb_id, isTv)} label="TMDb" /></ValueChip> : <span className="muted">—</span>}
      </FieldRow>
      <FieldRow label="IMDb">
        {item.imdb_id ? <ValueChip linkable={Boolean(idVerifyUrl('imdb', item.imdb_id, isTv))}><ExternalIdLink id={item.imdb_id} href={idVerifyUrl('imdb', item.imdb_id, isTv)} label="IMDb" /></ValueChip> : <span className="muted">—</span>}
      </FieldRow>
      {/* TVDB y TVmaze son bases de SERIES: Radarr no trae ninguno de
          los dos para una película, así que serían un "—" fijo y no se
          muestran. TVmaze lo da Sonarr en su payload (tvMazeId) y lo
          trae el 96% de las series.

          No se añade tvRageId, que Sonarr también manda: solo lo trae
          la mitad, y sus fichas devuelven 404 (comprobado con dos ids
          reales), así que el enlace no llevaría a ninguna parte. */}
      {item.item_type !== 'movie' && (
        <>
          <FieldRow label="TVDB">
            {item.tvdb_id ? <ValueChip linkable={Boolean(idVerifyUrl('tvdb', item.tvdb_id, isTv))}><ExternalIdLink id={item.tvdb_id} href={idVerifyUrl('tvdb', item.tvdb_id, isTv)} label="TVDB" /></ValueChip> : <span className="muted">—</span>}
          </FieldRow>
          <FieldRow label="TVmaze">
            {item.tvmaze_id ? <ValueChip linkable={Boolean(idVerifyUrl('tvmaze', item.tvmaze_id, isTv))}><ExternalIdLink id={item.tvmaze_id} href={idVerifyUrl('tvmaze', item.tvmaze_id, isTv)} label="TVmaze" /></ValueChip> : <span className="muted">—</span>}
          </FieldRow>
        </>
      )}
      <FieldRow label="MAL">
        {item.mal_id ? <ValueChip linkable={Boolean(idVerifyUrl('mal', item.mal_id, isTv))}><ExternalIdLink id={item.mal_id} href={idVerifyUrl('mal', item.mal_id, isTv)} label="MAL" /></ValueChip> : <span className="muted">—</span>}
      </FieldRow>
    </Card>
  )
}
