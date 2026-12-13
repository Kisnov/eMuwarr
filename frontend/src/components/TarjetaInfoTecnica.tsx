import type { LibraryItemResponse } from '../types/api'
import { formatBytes } from '../utils/format'
import { t } from '../i18n'
import { ProviderTag } from './ProviderIcon'
import { GruposDeRelease, gruposDeRelease } from './GruposDeRelease'
import {
  Card, FieldRow, ValueChip, ValueIcon, TechInfoCardIcon,
  ResolutionValueIcon, SourceValueIcon, VideoCodecValueIcon,
  AudioCodecValueIcon, LanguageValueIcon, SubtitleValueIcon, SizeValueIcon,
} from './DetailCard'

// Relleno, separación entre filas y bajo el título de las tarjetas de la ficha (los de Card, algo más ceñidos).
export const TARJETA = { padding: '17px 18px', gap: 8, titleGap: 11 }
// Tighter, for the facts rail beside the upload wizard: all three cards have to fit in view. Rows go in a <dl>.
export const COMPACT_CARD = { padding: '8px 14px 8px', gap: 4, titleGap: 5, asList: true }

// Un dato técnico: en su ficha con el icono, o un guion si no se sabe. Una ficha vacía («▭ —») pesaba más que el dato.
function DatoTecnico({ icono, valor, titulo }: { icono: React.ReactNode; valor: string | null | undefined; titulo?: string }) {
  if (!valor) return <span className="muted">—</span>
  return <ValueChip title={titulo}><ValueIcon>{icono}</ValueIcon><span className="txt">{valor}</span></ValueChip>
}

// «Información técnica» de un elemento de la biblioteca: la misma tarjeta en su ficha y junto al asistente de subida.
export function TarjetaInfoTecnica({ item, compact }: { item: LibraryItemResponse; compact?: boolean }) {
  // Consolidated fields (quality, provider, codecs, audio, subs) only appear on
  // a rollup when every child shares the value — the "?" explains that.
  const rollupHelp = item.item_type === 'series'
    ? t('Todas las temporadas deben tener el mismo valor para que se muestre aquí.')
    : item.item_type === 'season'
    ? t('Todos los capítulos deben tener el mismo valor para que se muestre aquí.')
    : undefined
  return (
    // En una serie o temporada, el valor de la fila solo está relleno cuando TODOS los capítulos coinciden. Para
    // enseñar es pobre (una temporada con x264 y x265 salía con un guion), así que la ficha usa la suma de lo que
    // hay debajo: "x264, x265".
    <Card title={t('Información técnica')} icon={<TechInfoCardIcon />} {...(compact ? COMPACT_CARD : TARJETA)}>
      <FieldRow label={t('Resolución')} help={rollupHelp}>
        <DatoTecnico icono={<ResolutionValueIcon />} valor={item.rollup_all?.resolution || item.resolution} />
      </FieldRow>
      <FieldRow label={t('Proveedor')} help={rollupHelp}>
        {/* Con varios proveedores bajo una temporada se pinta uno por
            cada uno, cada cual con su icono y su nombre completo: es
            el mismo control que con uno solo, repetido. */}
        {item.providers_all?.length
          ? <span className="bibdet-proveedores">
              {item.providers_all.map(p => (
                <ValueChip key={p.code} linkable><ProviderTag code={p.code} label={p.label} /></ValueChip>
              ))}
            </span>
          : item.provider
          ? <ValueChip linkable><ProviderTag code={item.provider} label={item.provider_label} /></ValueChip>
          : <span className="muted">—</span>}
      </FieldRow>
      <FieldRow label={t('Source')} help={rollupHelp}>
        <DatoTecnico icono={<SourceValueIcon />} valor={item.rollup_all?.source || item.source} />
      </FieldRow>
      {/* No lleva `help`: a diferencia del resto, aquí salen los de todos los capítulos, no solo si coinciden. */}
      <FieldRow label={t('Grupo')}>
        <GruposDeRelease grupos={gruposDeRelease(item)} />
      </FieldRow>
      <FieldRow label={t('Códec de vídeo')} help={rollupHelp}>
        <DatoTecnico icono={<VideoCodecValueIcon />} valor={item.rollup_all?.video_codec || item.video_codec} />
      </FieldRow>
      <FieldRow label={t('Códec de audio')} help={rollupHelp}>
        <DatoTecnico icono={<AudioCodecValueIcon />} valor={item.rollup_all?.audio_codec || item.audio_codec} />
      </FieldRow>
      {/* These two are the only fields that can carry a dozen values
          (a multi-language release), so they're the ones the card's
          width truncates — the tooltip is where the full list stays
          reachable. */}
      <FieldRow label={t('Idiomas de audio')} help={rollupHelp}>
        <DatoTecnico icono={<LanguageValueIcon />} valor={item.rollup_all?.audio_languages || item.audio_languages}
          titulo={item.rollup_all?.audio_languages || item.audio_languages || undefined} />
      </FieldRow>
      <FieldRow label={t('Subtítulos')} help={rollupHelp}>
        <DatoTecnico icono={<SubtitleValueIcon />} valor={item.rollup_all?.subtitle_languages || item.subtitle_languages}
          titulo={item.rollup_all?.subtitle_languages || item.subtitle_languages || undefined} />
      </FieldRow>
      <FieldRow label={t('Tamaño')}>
        <DatoTecnico icono={<SizeValueIcon />} valor={item.size_bytes ? formatBytes(item.size_bytes) : null} />
      </FieldRow>
    </Card>
  )
}
