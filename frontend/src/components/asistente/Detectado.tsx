import type { Asistente } from './useAsistente'

type Campo = 'title' | 'source' | 'provider' | 'tag'
const NOMBRE: Record<Campo, string> = { title: 'Título', source: 'Source', provider: 'Proveedor', tag: 'Tag' }

// El valor detectado tal como lo enseña el desplegable; sin Proveedor o sin Tag es un valor más.
function textoDe(a: Asistente, campo: Campo, valor: string | null | undefined): string {
  if (campo === 'source') return a.sources.find(s => s.code === valor)?.label ?? valor ?? ''
  if (campo === 'provider') {
    const p = a.providers.find(x => x.code === valor)
    return p ? `${p.name} (${p.code})` : valor || 'sin proveedor'
  }
  if (campo === 'tag') return valor || 'sin Tag'
  return valor ?? ''
}

// Bajo un campo cambiado a mano (dentro de su .asist-campo): el valor que detectó la app y un botón para volver a él.
export function Detectado({ a, campo }: { a: Asistente; campo: Campo }) {
  const actual = a.fields[campo]
  const detectado = a.detectado?.[campo]
  // Sin Source o sin Título detectado no hay a qué volver; undefined: no hay un detectado fiable.
  if (detectado === undefined || ((campo === 'source' || campo === 'title') && !detectado)) return null
  if ((actual || '') === (detectado || '')) return null
  const texto = textoDe(a, campo, detectado)
  return (
    <span className="asist-detectado">
      Detectado: <span translate="no">{texto}</span> ·{' '}
      <button
        type="button" className="asist-restaurar" aria-label={`Restaurar el ${NOMBRE[campo]} detectado: ${texto}`}
        // El botón desaparece al restaurar: el foco pasa antes al campo.
        onClick={e => { e.currentTarget.closest('.asist-campo')?.querySelector('select')?.focus(); a.restaurar(campo) }}
      >
        restaurar
      </button>
    </span>
  )
}
