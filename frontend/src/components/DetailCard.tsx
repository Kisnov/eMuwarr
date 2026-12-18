import { createContext, useContext } from 'react'
import { InfoIcon } from './InfoIcon'
import { useTooltip } from './Tooltip'
import { t } from '../i18n'

// Shared building blocks for the "dedicated detail page" visual style
// (Radarr/Sonarr-style: back button, compact header with fixed-size poster,
// fields grouped into semantic cards) — used by LibraryDetailPage,
// RequestDetailPage and UploadJobDetailPage so all three stay visually and
// dimensionally identical.

// One shared standard size for every dedicated page's poster + card row —
// Biblioteca's "Información técnica" (8 value-chip rows) is the tallest
// card in the app, so this is calibrated to fit it comfortably; pages with
// fewer fields (Subidas, Peticiones) just stretch their cards up to the
// same standard instead of sizing smaller on their own. Used as the grid's
// `minHeight` (a floor, not a cap — content is never clipped if it ever
// needs more) and as the poster's fixed height, so both always agree.
export const DETAIL_CARD_HEIGHT = 480

// Wraps the header + poster/cards row in a hero banner using the content's
// own fanart/backdrop (Radarr/Sonarr's `images[coverType=fanart].remoteUrl`,
// same origin as the poster) as background, fading to the normal page
// background by the bottom edge — same wrapper on all three dedicated pages
// (Biblioteca/Subidas/Peticiones) so they get it identically. Renders
// children with no wrapper at all when there's no backdrop, so a page
// without one is laid out exactly as it always was.
export function DetailHero({ backdropUrl, className, children }: {
  backdropUrl?: string | null; className?: string; children: React.ReactNode
}) {
  if (!backdropUrl) return <>{children}</>
  return (
    <div className={className ? `detail-hero ${className}` : 'detail-hero'} style={{ '--hero-image': `url(${JSON.stringify(backdropUrl)})` } as React.CSSProperties}>
      {children}
    </div>
  )
}

// Wraps a dedicated page's title in the same card look as the other
// dedicated-page cards (e.g. "Estado de la biblioteca") via .detail-card —
// some content backdrops are very light/bright, and the title text
// (light-on-transparent by default) becomes unreadable sitting directly on
// top of one. Used identically by LibraryDetailPage, RequestsPage's detail
// view and UploadJobDetailPage.
export function DetailTitle({ children }: { children: React.ReactNode }) {
  return (
    <div className="detail-card detcard-titulo-pagina">
      {children}
    </div>
  )
}

// Renders a canonical "Serie (Año)" / "Serie (Año) - Temporada X" / "Serie
// (Año) - SxxEyy[ - Nombre]" display title (services.library.
// content_display_title) with the "(Año)" segment muted, same as every other
// secondary/year annotation in the app — everything else stays full-weight.
// Falls back to plain text unchanged if no "(YYYY)" is found (e.g. a raw,
// un-canonicalized title used before the single-item fetch resolves).
export function DetailTitleText({ title }: { title: string }) {
  const m = title.match(/^(.*?)(\(\d{4}\))(.*)$/)
  if (!m) return <>{title}</>
  const [, before, year, after] = m
  return (
    <>
      {before}
      <span className="detcard-anio">{year}</span>
      {after}
    </>
  )
}

// padding/gap/titleGap are overridable per page, but every current usage
// sticks to the defaults — tuned to fit 8 value-chip rows inside
// DETAIL_CARD_HEIGHT.
// With `asList` the rows are a description list (<dl>, each FieldRow a <dt>/<dd>): the upload wizard's facts rail.
// Without it (Biblioteca's detail page and the others) they render as before.
const RowsAsList = createContext(false)
/** Whether the card's rows sit in a <dl>: a row drawn by hand (PeticionesDebajo) then uses dt/dd too. */
export function useRowsAsList(): boolean {
  return useContext(RowsAsList)
}

export function Card({ title, icon, children, padding = '21px 19px', gap = 10, titleGap = 13, asList = false }: {
  title: string
  icon?: React.ReactNode
  children: React.ReactNode
  padding?: string
  gap?: number
  titleGap?: number
  asList?: boolean
}) {
  const Rows = asList ? 'dl' : 'div'
  // padding y titleGap llegan por props: se quedan en línea.
  return (
    <div className="detail-card detcard-tarjeta" style={{ padding }}>
      <div className="detail-card-title detcard-titulo" style={{ marginBottom: titleGap, paddingBottom: titleGap / 2 }}>
        {icon && <span className="detcard-icono">{icon}</span>}
        {title}
      </div>
      {/* `--row-gap` drives the spacing AROUND the divider CSS (below) adds
          between rows — a plain flex `gap` can't have a line running through
          it, so the divider comes from `.detail-card-rows > * + *` in
          components.css instead (its `+` selector also naturally skips a
          FieldRow that rendered null, e.g. a missing external ID — no empty
          divider line where there's no DOM node). */}
      <Rows className="detail-card-rows" style={{ ['--row-gap' as string]: `${gap}px` } as React.CSSProperties}>
        <RowsAsList.Provider value={asList}>{children}</RowsAsList.Provider>
      </Rows>
    </div>
  )
}

export function FieldRow({ label, children, help }: { label: string; children: React.ReactNode; help?: string }) {
  if (useRowsAsList()) {
    return (
      <div className="detcard-fila">
        <dt className="detcard-fila-etiqueta">
          {label}
          {help && <InfoIcon text={help} />}
        </dt>
        <dd className="detcard-fila-valor">{children}</dd>
      </div>
    )
  }
  return (
    <div className="detcard-fila">
      <span className="detcard-fila-etiqueta">
        {label}
        {help && <InfoIcon text={help} />}
      </span>
      {/* overflow:hidden alongside minWidth:0 so a very long value (a 20
          language audio list) truncates inside the row instead of widening
          the whole card — the chip's own ellipsis needs a bounded parent. */}
      <span className="detcard-fila-valor">{children}</span>
    </div>
  )
}

// The mini-card a field's VALUE sits in (not the label — that stays plain
// text, see FieldRow above). `linkable` fields (has a real click/hover
// action — a link or a button) light up their whole padded
// area and turn the text accent-blue on hover, not just an inner element's
// own tight hitbox; static fields (plain specs, badges) stay put.
export function ValueChip({ children, linkable = false, as = 'span', onClick, title, blink }: {
  children: React.ReactNode
  linkable?: boolean
  as?: 'span' | 'button'
  onClick?: () => void
  title?: string
  // Pulses the chip's own border/glow between `blink` (green "new"/actionable,
  // red "failed", blue "live"/in-progress) and its normal linkable-blue —
  // see .chip-blink-new/.chip-blink-alert/.chip-blink-live in components.css.
  blink?: 'new' | 'alert' | 'live'
}) {
  const { triggerProps, tooltipNode } = useTooltip(title ?? null)
  const className = `value-chip${linkable ? ' linkable' : ''}${blink ? ` chip-blink-${blink}` : ''}`
  if (as === 'button') {
    return <button type="button" className={className} onClick={onClick} {...triggerProps}>{children}{tooltipNode}</button>
  }
  return <span className={className} {...triggerProps}>{children}{tooltipNode}</span>
}

// Wraps a plain contextual icon (currentColor) placed before a field value —
// e.g. Tipo, Resolución, Tamaño. Colored via `.vicon` in components.css so it
// follows the chip's own hover color for the rare linkable case.
export function ValueIcon({ children }: { children: React.ReactNode }) {
  return <span className="vicon">{children}</span>
}

// Icon + text with no chip box, for a table row (Peticiones, Subidas): a
// `ValueChip` there is read as a button whether it does anything or not —
// with ten of them per row, everything on the screen looks clickable. This
// is for the ones that DON'T open anything (a spec, a type); an actual link
// keeps its `ValueChip linkable` (see OriginCell/deepLink in both pages),
// so a chip border still means "this opens something".
export function PlainValue({ icon, children }: { icon?: React.ReactNode; children: React.ReactNode }) {
  return (
    <span className="detcard-plano">
      {icon && <span className="vicon">{icon}</span>}
      <span className="detcard-plano-texto">{children}</span>
    </span>
  )
}

// Same mini-tarjeta (icon + value) the "Información técnica" card uses,
// reused in comparison tables (eMuwarez vs. tu copia, Petición vs. tu
// biblioteca) so their cells read the same way instead of plain text. Falls
// back to plain muted text for "no value"/"unknown" (—, ?, empty) instead of
// an empty-looking chip.
export function TechChip({ icon: Icon, value }: { icon: React.ComponentType; value: string | null | undefined }) {
  if (!value || value === '—' || value === '?') {
    return <span className="detcard-atenuado">{value || '—'}</span>
  }
  return <ValueChip><ValueIcon><Icon /></ValueIcon><span className="txt">{value}</span></ValueChip>
}

// Glowing circular status icon — shared by the "Verificar subida" checklist
// (UploadWizardModal) and any other pass/fail/skip indicator that should
// read as the same affordance (e.g. a comparison table's ✓/✗ marks).
// `quiet`: the same mark as a small cue next to a word that already says it (Peticiones' «Lista»): decorative, in the
// soft tone, without the glow.
export function CheckStatusIcon({ status, quiet = false, size = 16 }: { status: 'ok' | 'fail' | 'skip'; quiet?: boolean; size?: number }) {
  const color = status === 'ok' ? 'var(--color-available)' : status === 'skip' ? 'var(--color-warning)' : 'var(--color-error)'
  const label = status === 'ok' ? t('Correcto') : status === 'skip' ? t('Omitido') : t('Falla')
  return (
    <svg viewBox="0 0 24 24" width={size} height={size}
      {...(quiet ? { 'aria-hidden': true } : { role: 'img', 'aria-label': label })}
      className="detcard-check"
      style={quiet ? { color: status === 'ok' ? 'var(--color-available-soft)' : color } : { color, filter: `drop-shadow(0 0 4px ${color})` }}>
      <circle cx="12" cy="12" r="9.5" fill="none" stroke="rgba(56,189,255,.18)" strokeWidth="2" />
      <circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" strokeWidth="2" />
      {status === 'ok' && (
        <path d="M5.5 12.5l4 4L18.5 7.5" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      )}
      {status === 'skip' && (
        <>
          <path d="M12 7.5v5.2" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
          <circle cx="12" cy="16.3" r="1.15" fill="currentColor" />
        </>
      )}
      {status === 'fail' && (
        <path d="M7 7l10 10M17 7L7 17" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      )}
    </svg>
  )
}

// Fixed-size poster (300px, 2:3) used at the top of every dedicated detail
// page, next to the title/action-buttons header.
export function DetailPoster({ url, alt, fallbackIcon, alto = DETAIL_CARD_HEIGHT }: {
  url?: string | null; alt: string; fallbackIcon: React.ReactNode
  /** Alto en px; por defecto el estándar de las fichas (DETAIL_CARD_HEIGHT). */
  alto?: number
}) {
  // La altura sale de DETAIL_CARD_HEIGHT (constante del módulo) o de `alto`: en línea.
  return (
    // Sin póster, `sin-poster`: en un móvil el marco vacío empujaba los datos fuera de la pantalla y se oculta.
    <div className={`detail-poster detcard-poster${url ? '' : ' sin-poster'}`} style={{ height: alto }}>
      {url ? (
        <img
          src={url}
          alt={alt}
          className="detcard-poster-img"
          onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
        />
      ) : (
        <div className="detcard-poster-vacio">
          {fallbackIcon}
        </div>
      )}
    </div>
  )
}

// --- Card-title icons (blue, same stroke style as Sidebar's nav icons) -----

function Icon({ children, size = 15 }: { children: React.ReactNode; size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  )
}

// "Estado de la biblioteca / la petición / la subida" — same info-circle
// wherever a card's whole purpose is showing a status.
export function StatusCardIcon() {
  return <Icon><circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12" y2="11" /><line x1="12" y1="8" x2="12.01" y2="8" /></Icon>
}

// "Información técnica" — a chip, for codec/resolution/technical specs.
export function TechInfoCardIcon() {
  return (
    <Icon>
      <rect x="5" y="5" width="14" height="14" rx="2" /><rect x="9" y="9" width="6" height="6" />
      <path d="M9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3" />
    </Icon>
  )
}

// "Archivo entero" — a shield with a tick, for the whole-file decode check.
export function IntegrityCardIcon() {
  return <Icon><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="M9 12l2 2 4-4" /></Icon>
}

// "Identificadores externos" — a link/chain, for TMDb/IMDb/TVDB/MAL.
export function ExternalIdsCardIcon() {
  return (
    <Icon>
      <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
      <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
    </Icon>
  )
}

// "Detalle pedido" — a clipboard, same shape family as Sidebar's "requests" icon.
export function RequestCardIcon() {
  return (
    <Icon>
      <path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" />
      <rect x="9" y="3" width="6" height="4" rx="1" /><path d="M9 12h6M9 16h4" />
    </Icon>
  )
}

// --- Action-button icons (currentColor — inherit the button's own text color) ---

export function UploadButtonIcon() {
  return <Icon size={14}><path d="M12 19V5M5 12l7-7 7 7" /><path d="M5 19h14" /></Icon>
}

export function RequestButtonIcon() {
  return <Icon size={14}><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" /><rect x="9" y="3" width="6" height="4" rx="1" /><path d="M9 12h6M9 16h4" /></Icon>
}

export function LibraryButtonIcon() {
  return (
    <Icon size={14}>
      <path d="M4 19V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v14" /><path d="M4 19h16" /><path d="M8 7h8M8 11h5" />
    </Icon>
  )
}

export function ExternalLinkButtonIcon() {
  return (
    <Icon size={14}>
      <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
      <polyline points="15 3 21 3 21 9" /><line x1="10" y1="14" x2="21" y2="3" />
    </Icon>
  )
}

export function CancelButtonIcon() {
  return <Icon size={14}><circle cx="12" cy="12" r="10" /><line x1="15" y1="9" x2="9" y2="15" /><line x1="9" y1="9" x2="15" y2="15" /></Icon>
}

export function RetryButtonIcon() {
  return (
    <Icon size={14}>
      <path d="M1 4v6h6" /><path d="M3.51 15a9 9 0 1 0 .49-9.36L1 10" />
    </Icon>
  )
}

export function DeleteButtonIcon() {
  return (
    <Icon size={14}>
      <polyline points="3 6 5 6 21 6" />
      <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
      <line x1="10" y1="11" x2="10" y2="17" /><line x1="14" y1="11" x2="14" y2="17" />
    </Icon>
  )
}

// --- Field-value icons (mono, currentColor via .vicon — see ValueIcon) ----
// One per plain-spec field shared across Biblioteca/Peticiones/Subidas, so
// the same concept (Tipo, a date, a source…) always shows the same glyph.

export function TypeValueIcon() {
  return <Icon size={14}><path d="M20.59 13.41 13.42 20.58a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82Z" /><circle cx="7" cy="7" r="1" /></Icon>
}

export function ResolutionValueIcon() {
  return <Icon size={14}><rect x="2" y="4" width="20" height="14" rx="2" /><line x1="8" y1="21" x2="16" y2="21" /><line x1="12" y1="17" x2="12" y2="21" /></Icon>
}

export function SourceValueIcon() {
  return <Icon size={14}><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="3" /></Icon>
}

// "Cualquiera" — an unrestricted Resolución/Source request (no specific
// value asked for), shown instead of ResolutionValueIcon/SourceValueIcon so
// it reads as "no restriction" rather than "no data". Infinity glyph.
export function AnyValueIcon() {
  return <Icon size={14}><path d="M9.5 8c-1.5 0-3 1.5-3 4s1.5 4 3 4c1.5 0 2.5-1.5 4-4c1.5-2.5 2.5-4 4-4c1.5 0 3 1.5 3 4s-1.5 4-3 4c-1.5 0-2.5-1.5-4-4c-1.5-2.5-2.5-4-4-4z" /></Icon>
}

export function VideoCodecValueIcon() {
  return <Icon size={14}><path d="M23 7l-7 5 7 5V7z" /><rect x="1" y="5" width="15" height="14" rx="2" /></Icon>
}

export function AudioCodecValueIcon() {
  return <Icon size={14}><path d="M2 12h2M6 8v8M10 5v14M14 8v8M18 10v4M22 12h-2" /></Icon>
}

export function LanguageValueIcon() {
  return <Icon size={14}><circle cx="12" cy="12" r="10" /><line x1="2" y1="12" x2="22" y2="12" /><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" /></Icon>
}

export function SubtitleValueIcon() {
  return <Icon size={14}><rect x="2" y="4" width="20" height="16" rx="2" /><path d="M6 9h4M6 13h8M13 9h5" /></Icon>
}

export function ReleaseGroupValueIcon() {
  return <Icon size={14}><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75" /></Icon>
}

export function SizeValueIcon() {
  return <Icon size={14}><line x1="22" y1="12" x2="2" y2="12" /><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z" /><line x1="6" y1="16" x2="6.01" y2="16" /><line x1="10" y1="16" x2="10.01" y2="16" /></Icon>
}

export function AuthorValueIcon() {
  return <Icon size={14}><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></Icon>
}

export function CalendarValueIcon() {
  return <Icon size={14}><rect x="3" y="4" width="18" height="18" rx="2" /><line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" /><line x1="3" y1="10" x2="21" y2="10" /></Icon>
}

export function SeasonValueIcon() {
  return <Icon size={14}><path d="M12 2 2 7l10 5 10-5-10-5Z" /><path d="M2 17l10 5 10-5" /><path d="M2 12l10 5 10-5" /></Icon>
}

export function EpisodeValueIcon() {
  return <Icon size={14}><circle cx="12" cy="12" r="10" /><polygon points="10 8 16 12 10 16 10 8" fill="currentColor" /></Icon>
}

export function PointsValueIcon() {
  return <Icon size={14}><polygon points="12 2 15 9 22 9 16.5 13.5 18.5 21 12 16.5 5.5 21 7.5 13.5 2 9 9 9 12 2" fill="currentColor" stroke="none" /></Icon>
}

export function ThumbsUpValueIcon() {
  return <Icon size={14}><path d="M7 10v12" /><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2h0a3.13 3.13 0 0 1 3 3.88Z" /></Icon>
}

export function CommentValueIcon() {
  return <Icon size={14}><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" /></Icon>
}

// "Actividad" (Subidas) — same document-with-lines as Sidebar's "Logs" nav icon.
export function LogsValueIcon() {
  return (
    <Icon size={14}>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
      <polyline points="14,2 14,8 20,8" /><line x1="16" y1="13" x2="8" y2="13" /><line x1="16" y1="17" x2="8" y2="17" />
    </Icon>
  )
}

