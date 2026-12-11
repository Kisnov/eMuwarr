import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ErrorDeCarga } from './ErrorDeCarga'
import { useConfigForm, type ConfigForm } from './config/useConfigForm'
import { useSeccionActiva } from './config/useSeccionActiva'
import { IndiceSecciones } from './config/IndiceSecciones'
import { BarraGuardado } from './config/BarraGuardado'
import { SeccionAvanzado } from './config/SeccionAvanzado'
import { AccountCard } from './config/AccountCard'
import { SessionsCard } from './config/SessionsCard'
import { WidgetCard } from './config/WidgetCard'
import { EmuwarezCard } from './config/EmuwarezCard'
import { OtrosTrackersCard } from './config/OtrosTrackersCard'
import { TmdbCard } from './config/TmdbCard'
import { QbitCard } from './config/QbitCard'
import { ProveedoresVideoCard } from './config/ProveedoresVideoCard'
import { ProveedoresImagenesCard } from './config/ProveedoresImagenesCard'
import { BibliotecaCard } from './config/BibliotecaCard'
import { OtrosCard } from './config/OtrosCard'
import { desplazarAlContenedor } from '../../utils/desplazar'
import { t } from '../../i18n'

// Lo que falta por configurar y lo que más se toca va primero: eMuwarez y TMDb son imprescindibles y, sin clave, salían
// por debajo de la primera pantalla, detrás de Cuenta y Sesiones. `palabras` son términos que el buscador también acepta
// aunque no salgan escritos en la tarjeta (sinónimos o lo que solo aparece dentro de un modal).
const TARJETAS: { id: string; titulo: string; palabras?: string; tarjeta: (form: ConfigForm) => ReactNode }[] = [
  { id: 'emuwarez', titulo: 'eMuwarez', palabras: t('clave api key token tracker usuario'), tarjeta: form => <EmuwarezCard form={form} /> },
  { id: 'tmdb', titulo: 'TMDb', palabras: t('clave api key token pais'), tarjeta: form => <TmdbCard form={form} /> },
  { id: 'qbittorrent', titulo: 'qBittorrent', palabras: t('cliente torrent seeding qui'), tarjeta: form => <QbitCard form={form} /> },
  { id: 'proveedores-video', titulo: t('Proveedores de vídeo'), palabras: t('plataformas streaming source'), tarjeta: form => <ProveedoresVideoCard form={form} /> },
  { id: 'proveedores-imagenes', titulo: t('Proveedores de imágenes'), palabras: t('capturas screenshots clave api key imgbox imgbb ptpimg pixhost'), tarjeta: form => <ProveedoresImagenesCard form={form} /> },
  { id: 'otros-trackers', titulo: t('Otros trackers'), palabras: t('clave api key tracker'), tarjeta: form => <OtrosTrackersCard form={form} /> },
  { id: 'otros', titulo: t('Otros'), tarjeta: form => <OtrosCard form={form} /> },
  { id: 'widget', titulo: t('Widget para Homepage'), palabras: t('clave token'), tarjeta: () => <WidgetCard /> },
  { id: 'cuenta', titulo: t('Cuenta'), palabras: t('usuario contrasena password'), tarjeta: () => <AccountCard /> },
  { id: 'sesiones', titulo: t('Sesiones abiertas'), tarjeta: () => <SessionsCard /> },
]
const AVANZADO = { id: 'avanzado', titulo: t('Avanzado') }
const ENTRADAS: { id: string; titulo: string; palabras?: string }[] = [...TARJETAS.map(({ id, titulo, palabras }) => ({ id, titulo, palabras })), AVANZADO]
const IDS = ENTRADAS.map(e => e.id)

// Without dots either: «nobs» finds N.O.B.S.
const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{Diacritic}/gu, '').replace(/\./g, '').toLowerCase().trim()

// Lo que el buscador lee de cada tarjeta: título, etiquetas, la línea que dice para qué sirve, las ayudas y los botones
// (con su nombre accesible, así «Quitar Pixhost» cuenta aunque solo enseñe una ✕).
const BUSCABLE = 'h2, label, .form-label, .aj-cab__desc, .form-hint, button'

// `seccionPedida`: la sección a la que saltar en cuanto se pinte el formulario (se pidió desde otra pantalla).
export function ConfigTab({ seccionPedida = null, onSeccionAtendida }: { seccionPedida?: string | null; onSeccionAtendida?: () => void }) {
  const form = useConfigForm()

  if (form.loading) return <p className="aj-cargando">{t('Cargando…')}</p>
  if (form.errorCarga) {
    return (
      <div className="aj-cargando">
        <ErrorDeCarga mensaje={t('No se pudo cargar la configuración: {error}', { error: form.errorCarga })} onReintentar={form.reintentar} />
      </div>
    )
  }
  return <ConfigFormulario form={form} seccionPedida={seccionPedida} onSeccionAtendida={onSeccionAtendida} />
}

function ConfigFormulario({ form, seccionPedida, onSeccionAtendida }: {
  form: ConfigForm
  seccionPedida: string | null
  onSeccionAtendida?: () => void
}) {
  const raiz = useRef<HTMLDivElement>(null)
  const [consulta, setConsulta] = useState('')
  // Los ids de las secciones cuyo texto (ver BUSCABLE) contiene la consulta; null sin consulta.
  const [coinciden, setCoinciden] = useState<Set<string> | null>(null)
  const [avanzadoAbierto, setAvanzadoAbierto] = useState(false)
  const [resaltada, setResaltada] = useState<string | null>(null)
  const { activa, elegir } = useSeccionActiva(IDS, raiz)

  useEffect(() => {
    const q = normalizar(consulta)
    if (!q) { setCoinciden(null); return }
    const ids = new Set<string>()
    raiz.current?.querySelectorAll<HTMLElement>('[data-seccion]').forEach(el => {
      const textos = [...el.querySelectorAll(BUSCABLE)].map(n => `${n.textContent ?? ''} ${n.getAttribute('aria-label') ?? ''}`)
      const entrada = ENTRADAS.find(e => e.id === el.dataset.seccion)
      if (normalizar([entrada?.titulo ?? '', entrada?.palabras ?? '', ...textos].join(' ')).includes(q)) ids.add(el.dataset.seccion!)
    })
    setCoinciden(ids)
    // Una búsqueda que acierta dentro de Avanzado la abre.
    if (ids.has(AVANZADO.id)) setAvanzadoAbierto(true)
  }, [consulta])

  // La tarjeta entera puede ser más alta que la pantalla: con la búsqueda activa, el primer campo que coincide se marca
  // y se trae a la vista si no lo está. Va tras pintar el filtro, con las tarjetas que no coinciden ya ocultas.
  useEffect(() => {
    const q = normalizar(consulta)
    if (!q || !coinciden?.size) return
    const nodo = [...(raiz.current?.querySelectorAll<HTMLElement>('[data-seccion]:not([hidden]) :is(label, .form-label, .form-hint)') ?? [])]
      .find(n => !n.closest('[hidden]:not(.aj-tracker__cuerpo)') && normalizar(n.textContent ?? '').includes(q))
    // A match inside a collapsed tracker row opens that row first (a discrete click flushes synchronously).
    const cuerpo = nodo?.closest<HTMLElement>('.aj-tracker__cuerpo[hidden]')
    if (cuerpo) raiz.current?.querySelector<HTMLButtonElement>(`[aria-controls="${cuerpo.id}"]`)?.click()
    const campo = nodo?.closest<HTMLElement>('.form-group') ?? nodo
    if (!campo) return
    campo.classList.add('aj-coincide')
    desplazarAlContenedor(campo, { block: 'nearest' })
    return () => campo.classList.remove('aj-coincide')
  }, [consulta, coinciden])

  useEffect(() => {
    if (!resaltada) return
    const timer = window.setTimeout(() => setResaltada(null), 1600)
    return () => window.clearTimeout(timer)
  }, [resaltada])

  const visible = (id: string) => coinciden === null || coinciden.has(id)

  function saltar(id: string) {
    elegir(id)
    if (id === AVANZADO.id) setAvanzadoAbierto(true)
    requestAnimationFrame(() => {
      const el = raiz.current?.querySelector<HTMLElement>(`[data-seccion="${id}"]`)
      if (!el) return
      const reducido = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      // Solo se mueve el contenedor de la página: scrollIntoView desplazaba también la ventana en el móvil y dejaba
      // la mitad de abajo en blanco (ver utils/desplazar).
      desplazarAlContenedor(el, { behavior: reducido ? 'auto' : 'smooth', block: 'start' })
      el.focus({ preventScroll: true })
      setResaltada(id)
    })
  }

  // Sin búsqueda, que podría ocultarla.
  useEffect(() => {
    if (!seccionPedida) return
    setConsulta('')
    saltar(seccionPedida)
    onSeccionAtendida?.()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al llegar una petición
  }, [seccionPedida])

  const seccion = (id: string, contenido: ReactNode) => (
    <div
      key={id}
      id={`aj-seccion-${id}`}
      data-seccion={id}
      tabIndex={-1}
      hidden={!visible(id)}
      className={`aj-seccion${resaltada === id ? ' aj-seccion--resaltada' : ''}`}
    >
      {contenido}
    </div>
  )

  return (
    <div ref={raiz} className="aj-config">
      <IndiceSecciones
        entradas={ENTRADAS.filter(e => visible(e.id))}
        activa={activa}
        consulta={consulta}
        onConsulta={setConsulta}
        onSaltar={saltar}
      />
      <div className="aj-config__contenido">
        {coinciden?.size === 0 && (
          <p role="status" className="form-hint aj-config__vacio">
            {t('Ninguna sección coincide con «{query}». Las notificaciones (Discord, Telegram), el diagnóstico y los backups están en sus pestañas.', { query: consulta.trim() })}
          </p>
        )}
        {/* Nueve tarjetas en cuatro columnas de ancho: cada una con el alto que
            le pida su contenido (ver settings-config-grid en dashboard.css). La
            página entera se desplaza si no caben todas, no cada tarjeta por
            separado. */}
        <div className="settings-config-grid">
          {TARJETAS.map(c => seccion(c.id, c.tarjeta(form)))}
        </div>
        {seccion(AVANZADO.id, (
          <SeccionAvanzado
            abierta={avanzadoAbierto}
            onAlternar={() => setAvanzadoAbierto(a => !a)}
          >
            <BibliotecaCard form={form} />
          </SeccionAvanzado>
        ))}
      </div>
      {(form.cambios > 0 || form.saving) && (
        <BarraGuardado
          resumen={form.cambios === 1 ? t('1 campo ha cambiado') : t('{n} campos han cambiado', { n: form.cambios })}
          guardando={form.saving}
          onGuardar={form.handleSave}
          onDescartar={form.descartar}
        />
      )}
    </div>
  )
}
