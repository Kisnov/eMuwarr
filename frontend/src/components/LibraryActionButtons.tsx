import type { LibraryItemResponse } from '../types/api'
import type { LibraryActionKind } from './LibraryTreeRow'
import { Tooltip } from './Tooltip'
import { UploadButtonIcon, RequestButtonIcon } from './DetailCard'
import { RAZON_POR_IDENTIFICAR } from '../utils/lote'
import { listDisplayTitle } from '../utils/libraryItem'
import { t } from '../i18n'

// Single source of truth for the per-item action buttons, shared by the detail
// page and the tree. Both [Subir] and [Petición] are always shown; when the item is
// missing (Faltante) "Subir" is disabled — you can't upload what you don't
// have. A season with SOME but not all episodes Disponible ("Parcial") is the
// same story: build_season_pack_plan() blocks an incomplete pack outright
// (services/season_pack.py), so there's no point letting the user open the
// wizard just to hit that wall inside the pre-upload checks — disabled here,
// same as Faltante, instead. For a series/season, "Subir" opens the wizard,
// which asks which season/episode (or the whole season) to target.
export function LibraryActionButtons({ item, onAction, title, soloIcono = false }: {
  item: LibraryItemResponse
  onAction: (kind: LibraryActionKind, item: LibraryItemResponse) => void
  title?: string
  // En la tabla de Biblioteca los botones van sin texto: el icono ya lo dice,
  // el tooltip lo explica, y la columna de Título gana ese ancho. En la ficha
  // del contenido sí se etiquetan, que ahí sobra sitio.
  soloIcono?: boolean
  // True for a series row anywhere in Biblioteca (its own page AND the
  // list/table): "Subir" opens the multi-season checklist instead of the
  // single season/episode picker. Never for a season's own page, which has
  // exactly one season to offer.
}) {
  const missing = item.local_status === 'Faltante'
  // Carpeta manual sin ficha de TMDb: en la ficha la acción principal pasa a «Identificar»; en la tabla lo hace la
  // chapa «Por identificar» de la columna Estado.
  const porIdentificar = !!item.por_identificar
  // El brillo de btn-primary es para la acción principal de la vista (DESIGN.md): en la ficha, «Subir». En la
  // tabla se repiten en cada fila y van en secundario; «Petición» nunca es la principal.
  // A row's icon buttons name their item: a screen reader's list of buttons would otherwise hear one «Subir» per row.
  const labelTitle = soloIcono ? listDisplayTitle(item) : null
  const claseSubir = soloIcono ? 'btn btn-secondary btn-sm btn-icon-only' : porIdentificar ? 'btn btn-secondary btn-sm' : 'btn btn-primary btn-sm'
  // A season no longer gets disabled for being incomplete or for its episodes
  // disagreeing: both of those only rule out the PACK, and the wizard now
  // offers a per-episode mode where neither applies. The reason moves to the
  // "Temporada entera" card inside, which is where it actually decides
  // something. Only "nothing held at all" still blocks, since then there is
  // no file to upload by any route.
  return (
    <>
      {porIdentificar && !soloIcono && (
        <Tooltip content={t('Busca su ficha en TMDb y confírmala para poder subirlo.')}>
          <button className="btn btn-primary btn-sm" onClick={() => onAction('identificar', item)}>{t('Identificar')}</button>
        </Tooltip>
      )}
      <Tooltip content={missing
        ? t('No se puede subir: contenido faltante (no lo tienes en disco).')
        : porIdentificar ? t('No se puede subir: {reason}', { reason: RAZON_POR_IDENTIFICAR })
        : (title ?? t('Prepara y sube este contenido a eMuwarez (nomenclatura, comprobaciones y subida).'))}>
        <button
          className={claseSubir}
          onClick={() => onAction('upload', item)}
          disabled={missing || porIdentificar}
          aria-label={labelTitle ? t('Subir {title}', { title: labelTitle }) : t('Subir')}
        >
          <UploadButtonIcon />{soloIcono ? null : ` ${t('Subir')}`}
        </button>
      </Tooltip>
      <Tooltip content={t('Crea una petición de este contenido en eMuwarez.')}>
        <button className={`btn btn-secondary btn-sm${soloIcono ? ' btn-icon-only' : ''}`}
                onClick={() => onAction('request', item)} aria-label={labelTitle ? t('Petición {title}', { title: labelTitle }) : t('Petición')}>
          <RequestButtonIcon />{soloIcono ? null : ` ${t('Petición')}`}
        </button>
      </Tooltip>
    </>
  )
}
