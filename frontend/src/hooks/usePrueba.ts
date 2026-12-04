import { useState } from 'react'
import type { IntegrationTestResult } from '../api/integrationTests'
import { t } from '../i18n'

/**
 * El resultado de un «Probar conexión» de lo que resume `firma` (los valores que se prueban). Cualquier cambio de la
 * firma lo borra y descarta la respuesta de una prueba que siga en curso, aunque la firma vuelva luego a ser la misma
 * (al guardar una clave, el campo vuelve a quedar vacío).
 */
export function usePrueba(firma: string, servicio: string) {
  const [estado, setEstado] = useState<{ firma: string; version: number; resultado: IntegrationTestResult | null }>(
    { firma, version: 0, resultado: null })
  const [probando, setProbando] = useState(false)
  if (estado.firma !== firma) setEstado(e => ({ firma, version: e.version + 1, resultado: null }))

  async function probar(peticion: () => Promise<IntegrationTestResult>) {
    const { version } = estado
    const poner = (resultado: IntegrationTestResult) => setEstado(e => (e.version === version ? { ...e, resultado } : e))
    setProbando(true)
    setEstado(e => ({ ...e, resultado: null }))
    try {
      poner(await peticion())
    } catch {
      poner({ ok: false, service: servicio, status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setProbando(false)
    }
  }

  return { resultado: estado.resultado, probando, probar }
}
