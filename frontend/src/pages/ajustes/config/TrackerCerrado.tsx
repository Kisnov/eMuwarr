import { Campo, QuitarClave } from '../Campo'
import { t } from '../../../i18n'

// In place of a closed tracker's key, test and pause: nothing can be done with it but remove the key it left.
export function TrackerCerrado({ nombre, configurado, enmascarado, quitar, setQuitar }: {
  nombre: string
  configurado?: boolean
  enmascarado?: string | null
  quitar: boolean
  setQuitar: (quitar: boolean) => void
}) {
  return (
    <>
      <p className="form-group aj-campo form-hint">{t('{name} ha cerrado: eMuwarr ya no lee nada de él ni le sube. Tus subidas, estadísticas e historial de allí se conservan.', { name: nombre })}</p>
      {configurado && (
        <Campo
          etiqueta={t('API key de {name}', { name: nombre })}
          ayuda={enmascarado ? <code className="aj-code-mascara">{enmascarado}</code> : undefined}
        >
          {() => <QuitarClave quitar={quitar} onCambio={setQuitar} />}
        </Campo>
      )}
    </>
  )
}
