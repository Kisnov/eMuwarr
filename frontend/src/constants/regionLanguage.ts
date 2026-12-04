// Region (ISO 3166-1) option list for Settings/setup — a broad practical
// set, not exhaustive. There's no language option: eMuwarez requires titles
// always in Spanish, so that's hardcoded (services/tmdb_titles.py), not a
// user setting.

import { t } from '../i18n'

export interface SelectOption {
  value: string
  label: string
}

export const REGION_OPTIONS: SelectOption[] = [
  { value: 'ES', label: t('España') },
  { value: 'MX', label: t('México') },
  { value: 'AR', label: t('Argentina') },
  { value: 'CO', label: t('Colombia') },
  { value: 'CL', label: t('Chile') },
  { value: 'PE', label: t('Perú') },
  { value: 'VE', label: t('Venezuela') },
  { value: 'UY', label: t('Uruguay') },
  { value: 'US', label: t('Estados Unidos') },
  { value: 'GB', label: t('Reino Unido') },
  { value: 'FR', label: t('Francia') },
  { value: 'DE', label: t('Alemania') },
  { value: 'IT', label: t('Italia') },
  { value: 'PT', label: t('Portugal') },
  { value: 'BR', label: t('Brasil') },
  { value: 'NL', label: t('Países Bajos') },
  { value: 'CA', label: t('Canadá') },
  { value: 'AU', label: t('Australia') },
  { value: 'JP', label: t('Japón') },
  { value: 'KR', label: t('Corea del Sur') },
]
