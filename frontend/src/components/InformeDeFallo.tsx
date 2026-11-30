import { useState } from 'react'
import { getInformeDeFallo } from '../api/maintenance'
import { descargarRegistro } from '../api/uploads'
import { copiarTexto } from '../utils/portapapeles'

// Lo que se adjunta a un informe de fallo: el diagnóstico para pegar y, en una subida, su registro entero. El servidor
// quita siempre las claves; «Ocultar» quita también rutas, nombre del release y grupos, para un issue público.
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
      setEstado({ ok: false, texto: (e instanceof Error ? e.message : String(e)) || 'error desconocido' })
    } finally {
      setOcupado(false)
    }
  }

  const copiar = () => hacer(async () => {
    const texto = await getInformeDeFallo({ jobId, ocultar })
    if (!await copiarTexto(texto)) throw new Error('El navegador no ha dejado copiar')
    return 'Diagnóstico copiado: pégalo en el issue'
  })
  const descargar = () => hacer(async () => {
    await descargarRegistro(jobId!, ocultar)
    return 'Registro descargado'
  })

  return (
    <div className="informe-fallo">
      <label className="informe-fallo__ocultar">
        <input type="checkbox" checked={ocultar} onChange={e => setOcultar(e.target.checked)} />
        Ocultar rutas, nombre del release y grupos
      </label>
      {conCopia && (
        <button className="btn btn-secondary btn-sm" type="button" onClick={copiar} disabled={ocupado}>Copiar diagnóstico</button>
      )}
      {conDescarga && jobId !== undefined && (
        <button className="btn btn-secondary btn-sm" type="button" onClick={descargar} disabled={ocupado}>Descargar registro</button>
      )}
      {estado && (
        <span role={estado.ok ? 'status' : 'alert'} className={`informe-fallo__estado${estado.ok ? '' : ' informe-fallo__estado--error'}`}>
          {estado.texto}
        </span>
      )}
    </div>
  )
}
