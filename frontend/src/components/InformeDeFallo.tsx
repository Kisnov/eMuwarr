import { useState } from 'react'
import { getInformeDeFallo } from '../api/maintenance'
import { descargarRegistro } from '../api/uploads'
import { copiarTexto } from '../utils/portapapeles'
import { t } from '../i18n'

// Diagnóstico para pegar y registro de una subida; sin claves siempre y, con «Ocultar», sin rutas, release ni grupos.
export function InformeDeFallo({ jobId, conDescarga = false, conCopia = true }: {
  jobId?: number
  conDescarga?: boolean
  conCopia?: boolean
}) {
  const [ocultar, setOcultar] = useState(true)
  const [ocupado, setOcupado] = useState(false)
  const [estado, setEstado] = useState<{ ok: boolean; texto: string } | null>(null)

  async function hacer(accion: () => Promise<string>) {
    setOcupado(true)
    setEstado(null)
    try {
      setEstado({ ok: true, texto: await accion() })
    } catch (e: unknown) {
      setEstado({ ok: false, texto: (e instanceof Error ? e.message : String(e)) || t('error desconocido') })
    } finally {
      setOcupado(false)
    }
  }

  const copiar = () => hacer(async () => {
    const texto = await getInformeDeFallo({ jobId, ocultar })
    if (!await copiarTexto(texto)) throw new Error(t('El navegador no ha dejado copiar'))
    return t('Diagnóstico copiado: pégalo en el issue')
  })
  const descargar = () => hacer(async () => {
    await descargarRegistro(jobId!, ocultar)
    return t('Registro descargado')
  })

  return (
    <div className="informe-fallo">
      <label className="informe-fallo__ocultar">
        <input type="checkbox" checked={ocultar} onChange={e => setOcultar(e.target.checked)} />
        {t('Ocultar rutas, nombre del release y grupos')}
      </label>
      {conCopia && (
        <button className="btn btn-secondary btn-sm" type="button" onClick={copiar} disabled={ocupado}>{t('Copiar diagnóstico')}</button>
      )}
      {conDescarga && jobId !== undefined && (
        <button className="btn btn-secondary btn-sm" type="button" onClick={descargar} disabled={ocupado}>{t('Descargar registro')}</button>
      )}
      {estado && (
        <span role={estado.ok ? 'status' : 'alert'} className={`informe-fallo__estado${estado.ok ? '' : ' informe-fallo__estado--error'}`}>
          {estado.texto}
        </span>
      )}
    </div>
  )
}
