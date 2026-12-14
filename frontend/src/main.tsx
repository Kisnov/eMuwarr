import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/globals.css'
import './styles/layout.css'
import './styles/components.css'
import './styles/segmented.css'  // before biblioteca.css and estadisticas.css, which size its options
import './styles/dashboard.css'
import './styles/hud-theme.css'
import './styles/themes.css'
import './styles/backdrop.css'
import './styles/tour.css'
import './styles/asistente.css'
import './styles/ajustes.css'
import './styles/peticiones.css'
import './styles/detalle-subida.css'
import './styles/guia.css'
import './styles/setup.css'
import './styles/subidas.css'
import './styles/lote.css'
import './styles/sticky-action-bar.css'  // after lote.css, so it wins over .lote-barra's own surface
import './styles/panel.css'
import './styles/estadisticas.css'
import './styles/componentes.css'
import './styles/comparacion.css'
import './styles/tareas-instancias.css'
import './styles/biblioteca.css'
import './styles/paleta.css'
import './styles/componentes-menores.css'
import './styles/paginas.css'
import { App } from './App'
import { LimiteDeErrores } from './components/LimiteDeErrores'
import { iniciarEscaladoUi } from './utils/uiScale'
import { initTheme } from './utils/theme'
import { language, t } from './i18n'

// Antes del primer render: así el primer pintado ya sale al tamaño bueno, sin
// el salto de ver la interfaz a escala 1 y encogerse un instante después.
iniciarEscaladoUi()
initTheme()
document.documentElement.lang = language()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LimiteDeErrores donde={t('la aplicación')}>
      <App />
    </LimiteDeErrores>
  </StrictMode>,
)
