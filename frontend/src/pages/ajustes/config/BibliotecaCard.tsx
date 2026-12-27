import { InfoIcon } from '../../../components/InfoIcon'
import { Campo } from '../Campo'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import type { ConfigForm } from './useConfigForm'
import { t, tj } from '../../../i18n'

export function BibliotecaCard({ form }: { form: ConfigForm }) {
  const { allowedRoots, setAllowedRoots } = form

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={(
          <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />
          </svg>
        )}
        titulo={t('Acceso a la biblioteca')}
        info={<InfoIcon text={t('Antes de subir un archivo, la app comprueba que su ruta está dentro de una de estas carpetas: una red de seguridad para que nunca se toque un archivo fuera de donde debería. Si la dejas vacía, las subidas reales se bloquearán hasta que la rellenes.')} />}
        descripcion={tj('La carpeta donde este contenedor accede a tu biblioteca (el punto de montaje del volumen, no necesariamente el mismo que reportan Radarr/Sonarr). Por ejemplo: {path} si lo montas igual que Radarr/Sonarr. Varias rutas separadas por comas.', {
          path: <code>/data</code>,
        })}
      />
      <Campo etiqueta={t('Rutas permitidas')} ayuda={t('Solo se sube lo que está dentro de ellas. Vacío, no se sube nada.')}>
        {c => (
          <input
            {...c}
            className="form-input"
            value={allowedRoots}
            onChange={e => setAllowedRoots(e.target.value)}
            placeholder="/data"
            autoComplete="off"
            spellCheck={false}
          />
        )}
      </Campo>
      <Campo etiqueta={t('Carpetas adicionales de Biblioteca')} ayuda={t('Una ruta por línea. Permiten añadir carpetas manuales sin autorizar subidas. No cambian los permisos de edición.')}>
        {c => (
          <textarea
            {...c}
            className="form-input"
            rows={2}
            value={form.libraryRoots}
            onChange={e => form.setLibraryRoots(e.target.value)}
            placeholder="/archivo"
            spellCheck={false}
          />
        )}
      </Campo>
    </div>
  )
}
