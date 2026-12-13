import { useEffect, useState } from 'react'
import { tapar, usePerfilEmu } from '../context/PerfilEmuContext'
import { useCooldown } from '../hooks/useCooldown'
import type { EmuPerfil } from '../types/api'
import { decimalEs, enlacesCuentaEmu, ratioBajo } from '../utils/cuentaEmu'
import { formatNumero, timeAgo } from '../utils/format'
import { IconoAviso, IconoSubida, IconoUsuario } from './Iconos'
import { LogoTracker } from './LogoTracker'
import { Tooltip } from './Tooltip'
import { t } from '../i18n'

const AVISO_RATIO = t('Con ratio por debajo de 1, eMuwarez desactiva la API key: la app deja de poder sincronizar y subir.')
const OTRA_PESTANA = <span className="solo-lector">{' '}{t('(se abre en otra pestaña)')}</span>
const ETIQUETAS = [t('Ratio'), t('Subido'), t('Bajado'), t('Buffer'), t('Sembrando'), t('Descargando'), t('BON'), t('H&R')]

// Sin usuario aún (la primera lectura ha fallado) se enseña al menos el error.
const seEnsena = (perfil: EmuPerfil) => !!(perfil.username || perfil.error)

// Tu cuenta en cada tracker con clave y el enlace a «Mis subidas» (la API no lo da); mensajes y notificaciones están en
// la barra superior y el cajón móvil.
export function CuentaEmu() {
  const { perfil } = usePerfilEmu()
  // La de cada tracker que tiene algo que enseñar, aunque la de eMuwarez no lo tenga.
  const cuentas = perfil ? [perfil, ...(perfil.otros ?? [])].filter(seEnsena) : []
  return <Cuentas cuentas={cuentas} />
}

// The accounts it is given, however many: one table row per tracker, with the figures in aligned columns and their
// labels once (eight figures per tracker spread over a card each repeated every label per tracker). On a phone each row
// stacks into a small block, labelled by `data-etiqueta` (see dashboard.css).
export function Cuentas({ cuentas }: { cuentas: EmuPerfil[] }) {
  if (!cuentas.length) return null
  return <CuentasEnTabla cuentas={cuentas} />
}

// The same username on every tracker (two or more), or null: then it is said once, in the table's header, and each row
// names its tracker instead of repeating it.
export function sharedUser(cuentas: EmuPerfil[]): string | null {
  if (cuentas.length < 2) return null
  const first = cuentas[0].username
  return first && cuentas.every(c => c.username === first) ? first : null
}

// Each account's refresh, by tracker, outside the component: the read in flight and when it may be pressed again.
const refreshes = new Map<string, { pending: Promise<unknown> | null; until: number }>()

// What each row shows: links, warnings, figures and the button that reads the account again. `trackerOnly`: the user is
// said in the header, so the row's link names the tracker alone.
function useCuenta(perfil: EmuPerfil, alturaLogo: 20 | 24, trackerOnly: boolean) {
  const { actualizar, ocultarNombre } = usePerfilEmu()
  const espera = useCooldown()
  const startCooldown = espera.start
  const [actualizando, setActualizando] = useState(false)
  const key = perfil.tracker || 'emu'
  // Mounted again (the table moves when the window crosses the phone width): a read still running and its cooldown go on.
  useEffect(() => {
    const refresh = refreshes.get(key)
    if (!refresh) return
    let live = true
    const left = (refresh.until - Date.now()) / 1000
    if (left > 0) startCooldown(left)
    if (refresh.pending) {
      setActualizando(true)
      refresh.pending.catch(() => { /* the first mount shows it */ }).finally(() => { if (live) { setActualizando(false); startCooldown(60) } })
    }
    return () => { live = false }
  }, [key, startCooldown])
  const emu = !perfil.tracker || perfil.tracker === 'emu'
  const nombre = perfil.nombre ?? 'eMuwarez'
  const enlaces = perfil.username ? { usuario: perfil.username, ...enlacesCuentaEmu(perfil.username, perfil.url) } : null
  // La regla del ratio por debajo de 1 es la de eMuwarez.
  const bajo = emu && ratioBajo(perfil.ratio)
  const hr = perfil.hit_and_runs ?? 0

  const pulsar = async () => {
    setActualizando(true)
    const pending = actualizar()
    refreshes.set(key, { pending, until: 0 })
    try { await pending } catch { /* se queda lo que había */ } finally {
      refreshes.set(key, { pending: null, until: Date.now() + 60_000 })
      setActualizando(false)
      espera.start(60)  // el servidor tampoco vuelve a eMuwarez antes de un minuto
    }
  }

  // Una por etiqueta, en el orden de ETIQUETAS; null si el tracker no la da.
  const cifras: { valor: React.ReactNode; clase: string }[] | null = perfil.ratio == null ? null : [
    { valor: bajo
      ? <Tooltip content={AVISO_RATIO}><span tabIndex={0}><IconoAviso /> {decimalEs(perfil.ratio)}</span></Tooltip>
      : decimalEs(perfil.ratio), clase: bajo ? 'es-malo' : '' },
    { valor: perfil.uploaded && decimalEs(perfil.uploaded), clase: '' },
    { valor: perfil.downloaded && decimalEs(perfil.downloaded), clase: '' },
    { valor: perfil.buffer && decimalEs(perfil.buffer), clase: '' },
    { valor: formatNumero(perfil.seeding), clase: '' },
    { valor: formatNumero(perfil.leeching), clase: '' },
    { valor: formatNumero(perfil.seedbonus), clase: '' },
    { valor: hr > 0 ? <><IconoAviso /> {formatNumero(hr)}</> : formatNumero(hr), clase: hr > 0 ? 'es-aviso' : '' },
  ]

  // The tracker's logo with its name written beside it, then the user (unless the header already says it).
  const tracker = <span className="cuenta-emu-tracker"><LogoTracker tracker={perfil.tracker} nombre={nombre} size={alturaLogo} conNombre /></span>
  const usuario = enlaces ? (
    <a className="cuenta-emu-usuario hover-link" href={enlaces.perfil} target="_blank" rel="noreferrer">
      {tracker}
      {!trackerOnly && <span className="cuenta-emu-nombre">{ocultarNombre ? tapar(enlaces.usuario) : enlaces.usuario}</span>}
      <span className="solo-lector">{' '}{t('(tu perfil en {name}, se abre en otra pestaña)', { name: nombre })}</span>
    </a>
  ) : <span className="cuenta-emu-usuario">{tracker}</span>

  const acciones = (
    <div className="cuenta-emu-acciones">
      {enlaces && (
        <Tooltip content={t('Mis subidas en {name}', { name: nombre })}>
          <a className="cuenta-emu-enlace hover-link" href={enlaces.subidas} target="_blank" rel="noreferrer">
            {/* The text is for screen readers (the table shows the icon): it names the tracker, so the links of
                several accounts don't all read «Mis subidas». */}
            <IconoSubida /> <span className="cuenta-emu-enlace-texto">{t('Mis subidas en {name}', { name: nombre })}</span>{OTRA_PESTANA}
          </a>
        </Tooltip>
      )}
      {perfil.configured && (
        <Tooltip content={t('{estado}. Se vuelve a leer solo cada hora.', {
          estado: perfil.updated_at ? t('Leído de {name} {time}', { name: nombre, time: timeAgo(perfil.updated_at) }) : t('Aún sin leer de {name}', { name: nombre }),
        })}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={pulsar}
            disabled={actualizando || espera.active} aria-label={t('Actualizar tu cuenta de {name}', { name: nombre })}>
            {actualizando ? <span className="spinner emusync-spinner" /> : '↻'}
          </button>
        </Tooltip>
      )}
    </div>
  )

  const rol = perfil.group && <span className="badge cuenta-emu-rol">{perfil.group}</span>
  const error = perfil.error && <span className="cuenta-emu-error" role="status"><IconoAviso /> {perfil.error}</span>
  return { nombre, usuario, rol, cifras, error, acciones }
}

// Una tabla, una fila por tracker y las cifras en columnas alineadas, con las etiquetas una sola vez.
function CuentasEnTabla({ cuentas }: { cuentas: EmuPerfil[] }) {
  const { ocultarNombre } = usePerfilEmu()
  const comun = sharedUser(cuentas)
  const nombre = comun && (ocultarNombre ? tapar(comun) : comun)
  // What the eye reads; a screen reader hears the user once, in the caption, not as part of the «Cuenta» column header.
  const usuario = (movil: boolean) => (
    <span className={`cuentas-tabla-usuario cuentas-tabla-usuario-${movil ? 'movil' : 'escritorio'}`} aria-hidden="true">
      <IconoUsuario />
      <span className="cuenta-emu-nombre">{nombre}</span>
    </span>
  )
  return (
    <div className="cuentas cuentas-tabla-caja">
      <table className="cuentas-tabla">
        <caption className="cuentas-tabla-titulo">
          <span className="solo-lector">
            {t('Tus cuentas en los trackers')}{comun && <>{', '}{t('Usuario: {name}', { name: nombre ?? '' })}</>}
          </span>
          {/* On a phone the header row is hidden: the shared user is shown here instead (one or the other is shown). */}
          {comun && usuario(true)}
        </caption>
        <thead>
          <tr>
            <th scope="col" className="cuentas-tabla-cuenta">
              {t('Cuenta')}
              {comun && usuario(false)}
            </th>
            {ETIQUETAS.map(e => <th key={e} scope="col">{e}</th>)}
            <th scope="col"><span className="solo-lector">{t('Acciones')}</span></th>
          </tr>
        </thead>
        <tbody>
          {cuentas.map(b => <Fila key={b.tracker ?? 'emu'} perfil={b} trackerOnly={!!comun} />)}
        </tbody>
      </table>
    </div>
  )
}

function Fila({ perfil, trackerOnly }: { perfil: EmuPerfil; trackerOnly: boolean }) {
  const c = useCuenta(perfil, 20, trackerOnly)
  return (
    <tr className="cuenta-emu" aria-label={t('Tu cuenta en {name}', { name: c.nombre })}>
      <th scope="row" className="cuentas-tabla-cuenta">
        <div className="cuentas-tabla-quien">{c.usuario}{c.rol}</div>
        {c.cifras && c.error}
      </th>
      {c.cifras
        ? c.cifras.map((x, i) => (
          <td key={ETIQUETAS[i]} className={`cuenta-emu-cifra ${x.clase}`} data-etiqueta={ETIQUETAS[i]}>{x.valor || '—'}</td>
        ))
        : <td colSpan={ETIQUETAS.length} className="cuentas-tabla-sin-cifras">{c.error}</td>}
      <td className="cuentas-tabla-acciones">{c.acciones}</td>
    </tr>
  )
}
