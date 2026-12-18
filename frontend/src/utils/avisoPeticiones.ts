import { t } from '../i18n'

// ── How request notices reach Discord/Telegram (Ajustes → Notificaciones) ──────────────────────────────────────────

/**
 * Each request you can fill notifies as it happens, or one daily digest gathers them (the «Resumen de peticiones»
 * task). The bell always gets them at once. Copy of services/ajustes_registro.py::MODOS_AVISO_PETICIONES:
 * test_copias_frontend.py checks they match.
 */
export type ModoAvisoPeticiones = 'al_momento' | 'resumen'

export const MODO_AVISO_PETICIONES_POR_DEFECTO: ModoAvisoPeticiones = 'al_momento'

/** What the drop-down in Ajustes → Notificaciones offers, in this order. */
export const MODOS_AVISO_PETICIONES: { value: ModoAvisoPeticiones; label: string }[] = [
  { value: 'al_momento', label: t('Una por petición, al momento') },
  { value: 'resumen', label: t('Un resumen al día') },
]
