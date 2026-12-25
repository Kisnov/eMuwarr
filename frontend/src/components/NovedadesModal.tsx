import { Modal } from './Modal'
import { t } from '../i18n'
import type { NovedadesVersion } from '../api/maintenance'

const REPO_URL = 'https://github.com/Kisnov/eMuwarr'

// Las novedades por versión (el texto llega del servidor, ya en el idioma de la interfaz). Lo usan el aviso de tras
// actualizar y el botón «Ver novedades» de Diagnóstico.
export function NovedadesModal({ versiones, onClose }: { versiones: NovedadesVersion[]; onClose: () => void }) {
  return (
    <Modal titulo={versiones.length === 1 ? t('Novedades de la versión {version}', { version: versiones[0].version }) : t('Novedades')}
           onClose={onClose} className="modal-wide novedades-modal">
      <div className="modal-body">
        {versiones.length === 0 && <p className="text-muted">{t('Esta versión no trae novedades que contar.')}</p>}
        {versiones.map(v => (
          <section key={v.version} className="novedades-version">
            {versiones.length > 1 && <h3 className="novedades-version-titulo">{v.version}</h3>}
            <ul className="novedades-lista">
              {v.entradas.map(e => (
                <li key={e.titulo}><strong>{e.titulo}</strong> <span className="text-muted">{e.detalle}</span></li>
              ))}
            </ul>
          </section>
        ))}
        <div className="modal-actions">
          <button type="button" className="btn btn-primary" autoFocus onClick={onClose}>{t('Entendido')}</button>
          <a className="novedades-estrella" href={REPO_URL} target="_blank" rel="noreferrer">
            <span aria-hidden="true">★</span> {t('¿Te es útil eMuwarr? Dale una estrella en GitHub')}
          </a>
        </div>
      </div>
    </Modal>
  )
}
