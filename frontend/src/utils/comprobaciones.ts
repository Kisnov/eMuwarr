import type { UploadCheck } from '../api/uploads'
import { t } from '../i18n'

// Por qué no se puede subir: la primera comprobación fallida y cuántas más hay. Sin ninguna fallida (el backend dijo
// que no está listo sin decir por qué), la frase de siempre.
export function motivoDelBloqueo(checks: UploadCheck[] | undefined): string {
  const fallidas = (checks ?? []).filter(c => c.status === 'fail')
  if (fallidas.length === 0) return t('La subida no se puede realizar')
  const { label } = fallidas[0]
  const otras = fallidas.length - 1
  return t('No se puede subir: {label}{more}', {
    label: `${label[0].toLowerCase()}${label.slice(1)}`, more: otras > 0 ? ` ${t('(y {n} más)', { n: otras })}` : '',
  })
}

// The job page's check rows: the fixed ones, then another destination's connection check (upload_checks.check_id_de:
// «tracker_<id>», its own label names the tracker), one row each. With those and no eMuwarez check, eMuwarez wasn't a
// destination: no «Pendiente» row for it.
export function conOtrosTrackers<T extends { id: string; label: string }>(
  fijas: T[], checks: readonly Pick<UploadCheck, 'id'>[], etiqueta: string,
): { id: string; label: string }[] {
  const otros = checks.filter(c => c.id.startsWith('tracker_'))
  const conEmu = !otros.length || checks.some(c => c.id === 'emuwarez')
  return [...fijas.filter(x => x.id !== 'emuwarez' || conEmu), ...otros.map(c => ({ id: c.id, label: etiqueta }))]
}
