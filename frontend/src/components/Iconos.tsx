// Iconos de línea para los sitios donde antes había un emoji (📺 🎬 ⚠ ⛔...).
// Mismo trazo que los de la barra lateral y el Panel: heredan el color del
// texto (currentColor) y miden 1em por defecto, así que crecen con el
// font-size de donde se pongan (un aviso en una línea de texto, el hueco de un
// póster sin imagen). Son decorativos: el texto de al lado ya dice lo mismo,
// por eso van con aria-hidden.

interface IconoProps {
  size?: number | string
  style?: React.CSSProperties
}

function Svg({ size = '1em', style, children }: IconoProps & { children: React.ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={{ flexShrink: 0, verticalAlign: '-0.125em', ...style }}
    >
      {children}
    </svg>
  )
}

export function IconoSerie(props: IconoProps) {
  return <Svg {...props}><rect x="3" y="6" width="18" height="12" rx="2" /><path d="M8 21h8M12 18v3M8.5 2.5 12 6l3.5-3.5" /></Svg>
}

export function IconoPelicula(props: IconoProps) {
  return <Svg {...props}><rect x="3" y="3" width="18" height="18" rx="2" /><path d="M7.5 3v18M16.5 3v18M3 7.5h4.5M3 12h18M3 16.5h4.5M16.5 7.5H21M16.5 16.5H21" /></Svg>
}

export function IconoDocumental(props: IconoProps) {
  return <Svg {...props}><rect x="2" y="6" width="14" height="12" rx="2" /><path d="m22 8-6 4 6 4z" /></Svg>
}

/** Serie (o temporada o capítulo) frente a película: el hueco del póster. */
export function IconoTipo({ serie, ...props }: IconoProps & { serie: boolean }) {
  return serie ? <IconoSerie {...props} /> : <IconoPelicula {...props} />
}

export function IconoAviso(props: IconoProps) {
  return <Svg {...props}><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></Svg>
}

export function IconoCerrar(props: IconoProps) {
  return <Svg {...props}><path d="M18 6 6 18M6 6l12 12" /></Svg>
}

export function IconoBloqueado(props: IconoProps) {
  return <Svg {...props}><circle cx="12" cy="12" r="9" /><path d="m5.6 5.6 12.8 12.8" /></Svg>
}

export function IconoBandeja(props: IconoProps) {
  return <Svg {...props}><path d="M22 12h-6l-2 3h-4l-2-3H2" /><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z" /></Svg>
}

export function IconoEstrella(props: IconoProps) {
  return <Svg {...props}><path d="m12 3 2.7 5.6 6.1.8-4.5 4.2 1.1 6.1L12 16.8l-5.4 2.9 1.1-6.1-4.5-4.2 6.1-.8z" /></Svg>
}

export function IconoDocumento(props: IconoProps) {
  return <Svg {...props}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></Svg>
}

export function IconoEnchufe(props: IconoProps) {
  return <Svg {...props}><path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0zM12 17v5" /></Svg>
}

export function IconoLibros(props: IconoProps) {
  return <Svg {...props}><path d="M4 19V5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v14" /><path d="M4 19h16M8 7h8M8 11h5" /></Svg>
}

export function IconoSubida(props: IconoProps) {
  return <Svg {...props}><path d="M12 15V3M7 8l5-5 5 5" /><path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" /></Svg>
}

/** La cuenta: el mismo en la barra superior, en Configuración y en el asistente. */
export function IconoUsuario(props: IconoProps) {
  return <Svg {...props}><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2" /><circle cx="12" cy="7" r="4" /></Svg>
}

/** Tus mensajes y tus notificaciones de eMuwarez. */
export function IconoCorreo(props: IconoProps) {
  return <Svg {...props}><rect x="2" y="4" width="20" height="16" rx="2" /><path d="m22 7-10 6L2 7" /></Svg>
}

export function IconoCampana(props: IconoProps) {
  return <Svg {...props}><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" /></Svg>
}

/** La moneda dorada de los puntos de una petición (Peticiones y «Recompensa» del Panel); su color y tamaño van en `.iconos-puntos`. */
export function IconoPuntos() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className="iconos-puntos">
      <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1.41 15.09V18h-2v-.91c-1.28-.26-2.34-1.06-2.41-2.35h1.47c.07.67.55 1.19 1.94 1.19 1.49 0 1.82-.75 1.82-1.21 0-.63-.33-1.22-2.01-1.62-1.87-.45-3.15-1.22-3.15-2.76 0-1.29 1.05-2.13 2.34-2.41V7h2v.92c1.39.34 2.09 1.4 2.13 2.55h-1.47c-.04-.71-.42-1.19-1.65-1.19-1.17 0-1.87.53-1.87 1.28 0 .66.51 1.09 2.01 1.48s3.15 1.04 3.15 2.9c-.01 1.37-1.04 2.12-2.34 2.35z" />
    </svg>
  )
}

/** El orden de una columna: un triángulo hacia arriba o hacia abajo, centrado como el ▼ de los filtros, o los dos si no ordena por ella. */
export function IconoOrden({ sentido, ...props }: IconoProps & { sentido: 'asc' | 'desc' | null }) {
  const forma = sentido === 'asc' ? 'M12 8 19 16H5z' : sentido === 'desc' ? 'M12 16 5 8h14z' : 'M12 3 19 11H5zM12 21 5 13h14z'
  return <Svg {...props}><path d={forma} fill="currentColor" stroke="none" /></Svg>
}

/** El desplegable: apunta a la derecha cerrado y hacia abajo abierto. */
export function IconoDesplegar({ abierto, ...props }: IconoProps & { abierto: boolean }) {
  return <Svg {...props} style={{ transform: abierto ? 'rotate(90deg)' : undefined, ...props.style }}><path d="m9 6 6 6-6 6" /></Svg>
}

/** La lupa del botón de búsqueda (Ctrl+K). */
export function IconoBuscar(props: IconoProps) {
  return <Svg {...props}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></Svg>
}

/** Cerrar sesión: la flecha sale de la puerta. */
export function IconoSalir(props: IconoProps) {
  return <Svg {...props}><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="m16 17 5-5-5-5M21 12H9" /></Svg>
}

/** El ojo del interruptor «ocultar usuario»: abierto muestra el nombre, tachado lo tapa. */
export function IconoOjo({ tachado, ...props }: IconoProps & { tachado?: boolean }) {
  return tachado
    ? <Svg {...props}><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24M1 1l22 22" /></Svg>
    : <Svg {...props}><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" /><circle cx="12" cy="12" r="3" /></Svg>
}

/** La interrogación del botón del tour guiado. */
export function IconoAyuda(props: IconoProps) {
  return <Svg {...props}><circle cx="12" cy="12" r="10" /><path d="M9.1 9a2.9 2.9 0 0 1 5.7 1c0 1.9-2.7 2-2.8 3.8M12 17.2h.01" /></Svg>
}

/** Las cabeceras de las tarjetas de Diagnóstico y Backup (Configuración): el mismo trazo que el resto. */
export function IconoBaseDatos(props: IconoProps) {
  return <Svg {...props}><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5" /><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" /></Svg>
}

export function IconoVersion(props: IconoProps) {
  return <Svg {...props}><circle cx="12" cy="12" r="10" /><path d="m16 12-4-4-4 4M12 16V8" /></Svg>
}

// A run control's triangle: «Ejecutar ahora» where a row has no room for the words (the button carries them as its name).
export function IconPlay(props: IconoProps) {
  return <Svg {...props}><path d="M7 4.5v15l12-7.5-12-7.5z" /></Svg>
}

// A plain tick: the selected chip of a filter says so with it, not with its colour alone.
export function IconCheck(props: IconoProps) {
  return <Svg {...props}><path d="M20 6 9 17l-5-5" /></Svg>
}

export function IconoComprobar(props: IconoProps) {
  return <Svg {...props}><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></Svg>
}

export function IconoCarpeta(props: IconoProps) {
  return <Svg {...props}><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" /></Svg>
}

export function IconoRutas(props: IconoProps) {
  return <Svg {...props}><path d="M8 3 4 7l4 4M4 7h16M16 21l4-4-4-4M20 17H4" /></Svg>
}

export function IconoGuardar(props: IconoProps) {
  return <Svg {...props}><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z" /><path d="M17 21v-8H7v8M7 3v5h8" /></Svg>
}

export function IconoArchivo(props: IconoProps) {
  return <Svg {...props}><rect x="2" y="3" width="20" height="5" rx="1" /><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8M10 12h4" /></Svg>
}

export function IconoRestaurar(props: IconoProps) {
  return <Svg {...props}><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" /><path d="M3 3v5h5" /></Svg>
}
