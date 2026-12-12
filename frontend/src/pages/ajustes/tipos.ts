// A tab exposes its save action so the page-header (top-right) can render the
// button, like the sync buttons in Biblioteca/Peticiones.
export interface SaveExpose {
  dirty: boolean
  saving: boolean
  // Aún no hay nada cargado que guardar (la carga falló).
  deshabilitado?: boolean
  // Resolves once saved: true if it was, false if it failed (the page's one «Guardar» stops there).
  onSave: () => Promise<boolean>
  // Back to what is saved: the page's one «Descartar» calls it with the shared form's.
  onDiscard?: () => void
  label: string
}

// La sección de Configuración a la que se pide ir desde otra pantalla (el asistente de subida); SettingsPage la recoge al entrar.
export const CLAVE_IR_A_SECCION = 'emuwarez_ajustes_seccion'
