import { Component, type ErrorInfo, type ReactNode } from 'react'
import { ErrorState } from './ErrorState'
import { esErrorDeCarga, pagina } from '../utils/lazyConReintento'
import { t } from '../i18n'

interface Props {
  children: ReactNode
  // Qué se rompió, para el mensaje: «la página», «la aplicación»…
  donde?: string
}

interface Estado {
  // Aparte del error: lo lanzado puede ser null o undefined, y entonces el
  // error por sí solo no diría que hubo fallo.
  fallo: boolean
  error: unknown
}

/**
 * Atrapa un error de render de lo que lleva dentro. Sin esto, React desmonta
 * toda la aplicación al primer error y deja la pantalla en negro hasta
 * recargar. Con él se ve un mensaje, el resto de la aplicación sigue en pie y
 * «Reintentar» vuelve a pintar lo que falló.
 */
export class LimiteDeErrores extends Component<Props, Estado> {
  state: Estado = { fallo: false, error: null }

  static getDerivedStateFromError(error: unknown): Estado {
    return { fallo: true, error }
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error('Error de render:', error, info.componentStack)
  }

  // Un chunk que no se pudo bajar no vuelve a pedirse pintando otra vez (`lazy` guarda el fallo): hace falta recargar,
  // que además trae el index.html de la versión publicada.
  private reintentar = () => {
    if (esErrorDeCarga(this.state.error)) pagina.recargar()
    else this.setState({ fallo: false, error: null })
  }

  render() {
    if (!this.state.fallo) return this.props.children
    return (
      <ErrorState
        title={t('Algo ha fallado en {where}', { where: this.props.donde ?? t('esta página') })}
        message={t('Se ha producido un error al mostrarla. El resto de la aplicación sigue funcionando. Si se repite, recarga la página (F5) y avisa de lo que estabas haciendo.')}
        onRetry={this.reintentar}
      />
    )
  }
}
