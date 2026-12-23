import { useState } from 'react'
import { t, tj } from '../i18n'
import { borrarLote, cancelarLote, reintentarLote } from '../api/uploads'
import type { LoteAccionResult, LoteBorrarResult, LoteResumen } from '../types/api'
import { useTooltip } from './Tooltip'
import { Modal } from './Modal'

const cuenta = (n: number, una: string, varias: string) => `${n} ${n === 1 ? una : varias}`

// Los contadores del banner, en el orden en que avanza una subida; solo se enseñan los que no son cero.
type Contador = 'en_cola' | 'en_marcha' | 'completadas' | 'fallidas' | 'canceladas'
const CONTADORES: { clave: Contador; una: string; varias: string }[] = [
  { clave: 'en_cola', una: t('en cola'), varias: t('en cola') },
  { clave: 'en_marcha', una: t('en marcha'), varias: t('en marcha') },
  { clave: 'completadas', una: t('completada'), varias: t('completadas') },
  { clave: 'fallidas', una: t('fallida'), varias: t('fallidas') },
  { clave: 'canceladas', una: t('cancelada'), varias: t('canceladas') },
]

// El orden de la barra: lo hecho primero, luego lo que va y lo que espera, y al final lo que no salió.
const ORDEN_BARRA: Contador[] = ['completadas', 'en_marcha', 'en_cola', 'fallidas', 'canceladas']

// «3 canceladas · 1 ya había empezado»: lo que dice el banner tras «Cancelar pendientes».
function textoCancelacion(r: LoteAccionResult, soloPendientes: boolean): string {
  if (r.canceladas === 0 && r.intactas === 0) return t('No había ninguna que cancelar.')
  const partes = [cuenta(r.canceladas, t('cancelada'), t('canceladas'))]
  if (r.intactas > 0) {
    partes.push(soloPendientes
      ? (r.intactas === 1 ? t('{n} ya había empezado', { n: r.intactas }) : t('{n} ya habían empezado', { n: r.intactas }))
      : (r.intactas === 1 ? t('{n} no se pudo parar', { n: r.intactas }) : t('{n} no se pudieron parar', { n: r.intactas })))
  }
  return partes.join(' · ')
}

// «2 reintentadas»; las que se saltaron van aparte, cada una con su motivo.
function textoReintento(r: LoteAccionResult): string {
  if (r.reintentadas === 0) return r.saltadas.length > 0 ? t('Ninguna reintentada') : t('No había ninguna que reintentar.')
  return cuenta(r.reintentadas, t('reintentada'), t('reintentadas'))
}

// «3 borradas (con 2 reintentos) · 1 sigue en cola o en marcha»: lo que dice el banner tras «Borrar lote».
function textoBorrado(r: LoteBorrarResult): string {
  if (r.borradas === 0 && r.en_curso === 0) return t('No había ninguna terminada que borrar.')
  const reintentos = r.intentos - r.borradas
  const partes = [
    cuenta(r.borradas, t('borrada'), t('borradas')) + (reintentos > 0 ? ` ${t('(con {n})', { n: cuenta(reintentos, t('reintento'), t('reintentos')) })}` : ''),
  ]
  if (r.en_curso > 0) {
    partes.push(r.en_curso === 1
      ? t('1 sigue en cola o en marcha y no se ha borrado')
      : t('{n} siguen en cola o en marcha y no se han borrado', { n: r.en_curso }))
  }
  return partes.join(' · ')
}

type Aviso = { texto: string; saltadas: LoteAccionResult['saltadas'] } | { error: string }

/**
 * Sobre la tabla de Subidas filtrada por un lote: cuántas hay en cada estado, «Cancelar pendientes», «Reintentar
 * fallidas», «Borrar lote» (las terminadas) y «Quitar filtro». Si el freno paró el lote, por qué y cuántas paró. El resumen lo pide UploadsPage en su `load()`, que ya refrescan los avisos del servidor.
 */
export function BannerLote({ loteId, resumen, totalConocido, sinSubidas = false, onQuitar, onHecho }: {
  loteId: string
  // null mientras llega o si el servidor no conoce el lote (404): sin contadores ni acciones.
  resumen: LoteResumen | null
  // Lo que dicen las filas cargadas, hasta que llega el resumen.
  totalConocido: number | null
  // El servidor ya no conoce el lote: se borraron todas sus subidas.
  sinSubidas?: boolean
  onQuitar: () => void
  // Tras cancelar, reintentar o borrar: recargar la lista y el resumen.
  onHecho: () => Promise<void> | void
}) {
  const [confirmar, setConfirmar] = useState(false)
  const [confirmarBorrar, setConfirmarBorrar] = useState(false)
  const [tambienEnMarcha, setTambienEnMarcha] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const [aviso, setAviso] = useState<Aviso | null>(null)

  const total = resumen?.total ?? totalConocido
  const puedeCancelar = !!resumen?.puede_cancelar && !ocupado
  const puedeReintentar = !!resumen?.puede_reintentar && !ocupado
  const cancelarTip = useTooltip(resumen?.puede_cancelar ? null : t('No queda ninguna en cola ni en marcha'))
  const reintentarTip = useTooltip(resumen?.puede_reintentar ? null : t('No hay ninguna fallida ni cancelada'))
  // Lo que «Borrar lote» se llevaría: los elementos terminados, salgan bien o mal.
  const terminadas = resumen ? resumen.completadas + resumen.fallidas + resumen.canceladas : 0
  const puedeBorrar = terminadas > 0 && !ocupado
  const borrarTip = useTooltip(terminadas > 0 ? null : t('No hay ninguna terminada que borrar'))

  const abrirCancelar = () => { setTambienEnMarcha(false); setConfirmar(true) }

  const hacerCancelar = async () => {
    const soloPendientes = !tambienEnMarcha
    setConfirmar(false); setOcupado(true); setAviso(null)
    try {
      const r = await cancelarLote(loteId, soloPendientes)
      setAviso({ texto: textoCancelacion(r, soloPendientes), saltadas: [] })
      await onHecho()
    } catch (e: unknown) {
      setAviso({ error: e instanceof Error ? e.message : t('No se pudo cancelar el lote.') })
    } finally { setOcupado(false) }
  }

  const hacerReintentar = async () => {
    setOcupado(true); setAviso(null)
    try {
      const r = await reintentarLote(loteId)
      setAviso({ texto: textoReintento(r), saltadas: r.saltadas })
      await onHecho()
    } catch (e: unknown) {
      setAviso({ error: e instanceof Error ? e.message : t('No se pudieron reintentar las fallidas del lote.') })
    } finally { setOcupado(false) }
  }

  const hacerBorrar = async () => {
    setConfirmarBorrar(false); setOcupado(true); setAviso(null)
    try {
      const r = await borrarLote(loteId)
      setAviso({ texto: textoBorrado(r), saltadas: [] })
      await onHecho()
    } catch (e: unknown) {
      setAviso({ error: e instanceof Error ? e.message : t('No se pudo borrar el lote.') })
    } finally { setOcupado(false) }
  }

  const enCola = resumen?.en_cola ?? 0
  const enMarcha = resumen?.en_marcha ?? 0

  return (
    <div className="sub-lote-banner sub-no-encoge">
      <div className="sub-lote-banner-fila">
        <span className="sub-lote-banner-titulo">
          {sinSubidas ? t('Lote sin subidas') : total != null ? t('Lote de {n}', { n: cuenta(total, t('subida'), t('subidas')) }) : t('Lote')}
        </span>
        {resumen && (
          <ul className="sub-lote-contadores" aria-label={t('Estado del lote')}>
            {CONTADORES.filter(c => resumen[c.clave] > 0).map(c => (
              <li key={c.clave} className={`sub-lote-contador sub-lote-contador-${c.clave}`}>
                <span className="sub-lote-punto" aria-hidden="true" />
                {cuenta(resumen[c.clave], c.una, c.varias)}
              </li>
            ))}
          </ul>
        )}
        <div className="sub-lote-banner-acciones">
          {/* aria-disabled y no disabled: apagados siguen recibiendo el ratón y el foco, y su tooltip dice por qué.
              data-ayuda: on a touch screen, tapping one that is off opens that reason (a button's tap is otherwise its own). */}
          <button type="button" className="btn btn-danger btn-sm" aria-disabled={!puedeCancelar}
            data-ayuda={resumen?.puede_cancelar ? undefined : ''}
            onClick={() => { if (puedeCancelar) abrirCancelar() }} {...cancelarTip.triggerProps}>
            {t('Cancelar pendientes')}
            {cancelarTip.tooltipNode}
          </button>
          <button type="button" className="btn btn-primary btn-sm" aria-disabled={!puedeReintentar}
            data-ayuda={resumen?.puede_reintentar ? undefined : ''}
            onClick={() => { if (puedeReintentar) hacerReintentar() }} {...reintentarTip.triggerProps}>
            {t('Reintentar fallidas')}
            {reintentarTip.tooltipNode}
          </button>
          <button type="button" className="btn btn-danger btn-sm" aria-disabled={!puedeBorrar}
            data-ayuda={terminadas > 0 ? undefined : ''}
            onClick={() => { if (puedeBorrar) setConfirmarBorrar(true) }} {...borrarTip.triggerProps}>
            {t('Borrar lote')}
            {borrarTip.tooltipNode}
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onQuitar}>{t('Quitar filtro')}</button>
        </div>
      </div>

      {resumen && resumen.total > 0 && (
        // Los elementos del lote por estado, en el orden en que avanza una subida; el texto de los contadores ya lo
        // dice, así que la barra es solo un vistazo.
        <div className="sub-lote-barra" aria-hidden="true">
          {ORDEN_BARRA.filter(c => resumen[c] > 0).map(c => (
            // Valor calculado: la parte del lote que está en este estado.
            <span key={c} className={`sub-lote-tramo sub-lote-tramo-${c}`} style={{ flexGrow: resumen[c] }} />
          ))}
        </div>
      )}

      {resumen?.parado && (
        <p className="sub-lote-parado" role="note">
          {resumen.parado}.{' '}
          {resumen.paradas === 1
            ? t('1 subida no llegó a empezar; «Reintentar fallidas» la relanza.')
            : t('{n} subidas no llegaron a empezar; «Reintentar fallidas» las relanza.', { n: resumen.paradas })}
        </p>
      )}

      {aviso && ('error' in aviso ? (
        <p className="error-text sub-lote-aviso" role="alert">{aviso.error}</p>
      ) : (
        <div className="sub-lote-aviso" role="status">
          {aviso.texto}
          {aviso.saltadas.length > 0 && (
            <ul className="sub-lote-saltadas">
              {aviso.saltadas.map(s => (
                <li key={s.job_id}>
                  <strong>{s.title || t('Subida #{n}', { n: s.job_id })}</strong>: {s.errors.join('; ') || t('No se pudo reintentar.')}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}

      {confirmar && (
        <Modal titulo={t('Cancelar las pendientes del lote')} onClose={() => setConfirmar(false)} className="sub-modal-520">
          <div className="modal-body">
            <p className="sub-t13">
              {enCola > 0
                ? <>{tj('Se cancelarán las {n} del lote que esperan en la cola. Aún no han tocado ningún fichero.', { n: <strong>{cuenta(enCola, t('subida'), t('subidas'))}</strong> })}</>
                : <>{t('No queda ninguna subida del lote esperando en la cola.')}</>}
            </p>
            <label className="checkbox-label sub-lote-casilla">
              <input type="checkbox" checked={tambienEnMarcha} onChange={e => setTambienEnMarcha(e.target.checked)} />
              {t('Parar también las que ya se están preparando o subiendo')}{enMarcha > 0 ? ` (${enMarcha})` : ''}
            </label>
            {tambienEnMarcha && (
              <p className="sub-muted sub-t13">
                {tj('Las que están preparando ficheros se marcarán como {canceladas} y se detendrán al terminar el paso en curso, no al instante. Podrás {reintentarlas} después: revisa el archivo antes, por si quedó algo a medio renombrar.', {
                  canceladas: <strong>{t('canceladas')}</strong>, reintentarlas: <strong>{t('reintentarlas')}</strong>,
                })}
              </p>
            )}
            <div className="sub-modal-pie">
              <button className="btn btn-secondary" type="button" onClick={() => setConfirmar(false)}>
                {t('Dejarlas seguir')}
              </button>
              <button className="btn btn-primary" type="button" disabled={enCola === 0 && !tambienEnMarcha} onClick={hacerCancelar}>
                {tambienEnMarcha ? t('Cancelar todas') : t('Cancelar las pendientes')}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {confirmarBorrar && (
        <Modal titulo={t('Borrar el lote')} onClose={() => setConfirmarBorrar(false)} className="sub-modal-520">
          <div className="modal-body">
            <p className="sub-t13">
              {tj('Se borrarán las {n} del lote (completadas, fallidas o canceladas), con todo lo registrado de cada una: registro de actividad, capturas y demás datos generados. Esta acción no se puede deshacer.', {
                n: <strong>{cuenta(terminadas, t('subida terminada'), t('subidas terminadas'))}</strong>,
              })}
            </p>
            <p className="sub-t13">
              {tj('Como al borrar una fila suelta, cada subida se borra {entera}: también los que hiciste de ese mismo contenido fuera de este lote (sueltos o en otro lote).', {
                entera: <strong>{t('entera, con todos sus intentos')}</strong>,
              })}
            </p>
            {enCola + enMarcha > 0 && (
              <p className="sub-t13">
                {enCola + enMarcha === 1
                  ? <>{tj('La que sigue en cola o en marcha {aviso}.', { aviso: <strong>{t('no se borra')}</strong> })}</>
                  : <>{tj('Las {n} que siguen en cola o en marcha {aviso}.', { n: <strong>{enCola + enMarcha}</strong>, aviso: <strong>{t('no se borran')}</strong> })}</>}
              </p>
            )}
            <p className="sub-muted sub-t13">
              {t('Los archivos de vídeo de tu biblioteca no se tocan. Solo se borra el registro en esta aplicación.')}
            </p>
            <div className="sub-modal-pie">
              <button className="btn btn-secondary" type="button" onClick={() => setConfirmarBorrar(false)}>
                {t('No borrar')}
              </button>
              <button className="btn btn-danger" type="button" onClick={hacerBorrar}>
                {terminadas === 1 ? t('Borrar 1 subida') : t('Borrar {n} subidas', { n: terminadas })}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
