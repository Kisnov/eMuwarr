import { useState, useEffect, useRef } from 'react'
import {
  setupAdmin, setupTmdb, setupTracker, setupInstance,
  setupQbit, setupProviders, setupImghosts, setupComplete,
} from '../api/setup'
import { t, tj } from '../i18n'
import { login } from '../api/auth'
import { startLibrarySync } from '../api/library'
import { fetchSettings, updateSettings } from '../api/settings'
import { testTmdbConnection, testEmuwarezConnection, testTrackerConnection, testArrConnection, testQbitConnection, testImghostConnection, type IntegrationTestResult } from '../api/integrationTests'
import { AppLogo } from '../components/AppLogo'
import { ServiceIcon } from '../components/ServiceIcon'
import { LogoTracker } from '../components/LogoTracker'
import { Favicon, domainOf } from '../components/Favicon'
import { ProviderPriorityPicker } from '../components/ProviderPriorityPicker'
import { SortableList, DragHandleIcon, PistaReordenar, type DragHandleProps } from '../components/SortableList'
import { InfoIcon } from '../components/InfoIcon'
import { ExternalLinkButtonIcon } from '../components/DetailCard'
import { REGION_OPTIONS } from '../constants/regionLanguage'
import { SETUP_STEPS, SETUP_STEP_LABELS } from '../types/domain'
import type { SetupStep } from '../types/domain'
import type { SetupStatusResponse } from '../types/api'
import { isValidHttpUrl } from '../utils/validation'
import { validarInstancia, type ErroresDeCampo } from '../utils/instancias'
import { HoverTitle } from '../components/Tooltip'
import { EMU_URL } from '../constants/emu'
import { IconoAviso, IconoCerrar, IconoOjo, IconoUsuario } from '../components/Iconos'
import { Campo, ResultadoPrueba, enfocarPrimerError } from './ajustes/Campo'

// Mirrors validate_password_strength() in web/security.py exactly (same
// regexes) so the checklist never drifts from what the backend enforces.
const PASSWORD_RULES: { label: string; test: (p: string) => boolean }[] = [
  { label: t('Al menos 12 caracteres'), test: p => p.length >= 12 },
  { label: t('Una letra minúscula'), test: p => /[a-z]/.test(p) },
  { label: t('Una letra mayúscula'), test: p => /[A-Z]/.test(p) },
  { label: t('Un número'), test: p => /\d/.test(p) },
  { label: t('Un símbolo (no alfanumérico)'), test: p => /[^a-zA-Z0-9]/.test(p) },
]

function PasswordChecklist({ password }: { password: string }) {
  return (
    <ul className="setup-reglas">
      {PASSWORD_RULES.map(rule => {
        const ok = rule.test(password)
        return (
          <li key={rule.label} className={ok ? 'setup-regla setup-regla-ok' : 'setup-regla'}>
            <span>{ok ? '✓' : '○'}</span>
            <span>{rule.label}</span>
          </li>
        )
      })}
    </ul>
  )
}

// Una API key: oculta como en Configuración, con un botón para verla antes de probarla (se pega a menudo con un
// espacio de más). Lo que se escribe y lo que se envía no cambian.
function CampoClave({ id, value, onChange, placeholder, readOnly }: {
  id: string
  value: string
  onChange: (v: string) => void
  placeholder: string
  readOnly?: boolean
}) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="setup-con-ojo">
      <input id={id} className="form-input setup-pr-ojo" type={visible ? 'text' : 'password'} value={value}
        onChange={e => onChange(e.target.value)} placeholder={placeholder} readOnly={readOnly} autoComplete="off" spellCheck={false} />
      <button type="button" className="setup-ojo" onClick={() => setVisible(v => !v)}
        aria-label={visible ? t('Ocultar la key') : t('Mostrar la key')} aria-pressed={visible}>
        <IconoOjo tachado={visible} size={16} />
      </button>
    </div>
  )
}

// Volver al paso anterior sin perder lo escrito: lo guardado se vuelve a guardar al continuar.
function BotonAtras({ onClick, disabled }: { onClick: () => void; disabled?: boolean }) {
  return <button type="button" className="btn btn-secondary" onClick={onClick} disabled={disabled}>{t('Atrás')}</button>
}

interface SetupWizardProps {
  setupStatus: SetupStatusResponse
  onComplete: () => void
}

interface InstanceDraft {
  id: number
  type: 'radarr' | 'sonarr'
  name: string
  url: string
  api_key: string
  is_4k: boolean
  is_anime: boolean
}

// The icon of the matching Configuración card (Cuenta, TMDb, qBittorrent, the video and image providers). The other
// steps (bienvenida, tracker, instancias, completado) have no card there, so no icon.
function StepTitleIcon({ step, tracker }: { step: string; tracker: { id: string; name: string } }) {
  if (step === 'admin') {
    // Same person shape (and colour) as the Configuración > Cuenta card's own
    // icon (pages/ajustes/config/AccountCard.tsx) — this step IS that same card (creating/
    // naming the admin account), so it should read as the same thing, not
    // as the general Configuración gear.
    // IconoUsuario solo admite el color como objeto de estilo.
    return <IconoUsuario size={20} style={{ color: 'var(--text-accent)' }} />
  }
  if (step === 'emu') return <LogoTracker tracker={tracker.id} nombre={tracker.name} size={20} />
  if (step === 'instances') {
    return (
      <span className="setup-iconos-par">
        <ServiceIcon type="radarr" size={20} />
        <ServiceIcon type="sonarr" size={20} />
      </span>
    )
  }
  if (step === 'tmdb') return <ServiceIcon type="tmdb" size={20} />
  if (step === 'qbit') return <ServiceIcon type="qbittorrent" size={20} />
  if (step === 'imagehosts') return <ServiceIcon type="imghost" size={20} />
  if (step === 'providers') {
    return (
      <svg width={20} height={20} viewBox="0 0 24 24" fill="none" aria-hidden>
        <rect x="2.5" y="5" width="19" height="14" rx="2.5" stroke="#8b5cf6" strokeWidth="1.6" />
        <path d="M10 9.2v5.6l4.5-2.8z" fill="#8b5cf6" />
      </svg>
    )
  }
  return null
}

// One-line "eMuwarr es una aplicación que:" cards on the welcome
// step — icon + a single line of text each, replacing the old plain bullet
// list so the page reads at a glance instead of as a wall of text.
function FeatureCard({ icon, text }: { icon: React.ReactNode; text: string }) {
  return (
    <div className="wizard-feature-card">
      <div className="wizard-feature-icon">{icon}</div>
      <div className="wizard-feature-text">{text}</div>
    </div>
  )
}

const FEATURE_ICONS = {
  sync: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M21 2v6h-6" /><path d="M3 12a9 9 0 0 1 15-6.7L21 8" />
      <path d="M3 22v-6h6" /><path d="M21 12a9 9 0 0 1-15 6.7L3 16" />
    </svg>
  ),
  upload: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 19V6M6 12l6-6 6 6" /><path d="M5 21h14" />
    </svg>
  ),
  audio: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M3 10v4M7 6v12M11 3v18M15 6v12M19 10v4" />
    </svg>
  ),
  parallel: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M13 2 3 14h7l-1 8 10-12h-7l1-8z" />
    </svg>
  ),
  unique: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 2l2.4 7.2H22l-6 4.6 2.3 7.2-6.3-4.6-6.3 4.6 2.3-7.2-6-4.6h7.6z" />
    </svg>
  ),
  requests: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M8 6h13M8 12h13M8 18h13" /><path d="M3 6h.01M3 12h.01M3 18h.01" />
    </svg>
  ),
  recommendUpload: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7" /><path d="M16 6l-4-4-4 4" /><path d="M12 2v14" />
    </svg>
  ),
  recommendRequest: (
    <svg viewBox="0 0 24 24" fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12 5v14M5 12h14" />
    </svg>
  ),
}

function StepsBar({ current, steps }: { current: string; steps: readonly string[] }) {
  const currentIdx = steps.indexOf(current)
  return (
    <div
      className="wizard-steps-bar"
      role="progressbar"
      aria-label={t('Progreso del asistente')}
      aria-valuemin={1}
      aria-valuemax={steps.length}
      aria-valuenow={currentIdx + 1}
      aria-valuetext={t('Paso {n} de {total}: {label}', { n: currentIdx + 1, total: steps.length, label: SETUP_STEP_LABELS[current as SetupStep] })}
    >
      {steps.map((s, i) => (
        <HoverTitle
          key={s}
          className={`wizard-step-dot${i < currentIdx ? ' done' : i === currentIdx ? ' active' : ''}`}
          tip={SETUP_STEP_LABELS[s as SetupStep]}
        >
          {null}
        </HoverTitle>
      ))}
    </div>
  )
}

export function SetupWizard({ setupStatus, onComplete }: SetupWizardProps) {
  const initialStep: SetupStep = !setupStatus.admin_configured
    ? 'welcome'
    : (setupStatus.next_step as SetupStep) ?? 'complete'

  const [step, setStep] = useState<SetupStep>(initialStep)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [adminCreated, setAdminCreated] = useState(false)

  // Admin step state
  const [adminUser, setAdminUser] = useState('')
  const [adminPass, setAdminPass] = useState('')
  const [adminPass2, setAdminPass2] = useState('')

  // TMDb step state — no skip option: a validated key is mandatory to
  // finish setup (see tmdbCanContinue below), same as the tracker's.
  const [tmdbKey, setTmdbKey] = useState('')
  const [tmdbRegion, setTmdbRegion] = useState('ES')

  // Tracker step state — no skip option: without any tracker the app has
  // nowhere to upload, so one validated key is mandatory to finish setup (see
  // trackerCanContinue below). Any tracker will do; eMuwarez comes chosen.
  const trackers = setupStatus.trackers?.length ? setupStatus.trackers : [{ id: 'emu', name: 'eMuwarez', url: EMU_URL }]
  const [trackerId, setTrackerId] = useState('emu')
  const tracker = trackers.find(x => x.id === trackerId) ?? trackers[0]
  const isEmu = tracker.id === 'emu'
  const [trackerKey, setTrackerKey] = useState('')
  const [emuUsername, setEmuUsername] = useState('')

  // qBittorrent step state
  const [qbitUrl, setQbitUrl] = useState('')
  const [qbitTag, setQbitTag] = useState('')
  const [qbitUser, setQbitUser] = useState('')
  const [qbitPass, setQbitPass] = useState('')
  const [qbitTestResult, setQbitTestResult] = useState<IntegrationTestResult | null>(null)
  const [qbitTesting, setQbitTesting] = useState(false)

  async function handleTestQbit() {
    setQbitTesting(true); setQbitTestResult(null)
    try {
      setQbitTestResult(await testQbitConnection({
        url: qbitUrl.trim() || undefined,
        username: qbitUser.trim() || undefined, password: qbitPass.trim() || undefined,
      }))
    } catch {
      setQbitTestResult({ ok: false, service: 'qbittorrent', status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally { setQbitTesting(false) }
  }

  // Image hosts step state
  const [imgAvailable, setImgAvailable] = useState<{ id: string; label: string; needs_key: boolean; url?: string; favicon?: string | null }[]>([])
  const [imgEnabled, setImgEnabled] = useState<string[]>([])
  const [imgKeys, setImgKeys] = useState<Record<string, string>>({})
  const [imgTest, setImgTest] = useState<Record<string, IntegrationTestResult>>({})
  const [imgTesting, setImgTesting] = useState<string | null>(null)
  // «Continuar» guarda imgEnabled tal cual: hasta tener la lista de verdad, guardaría una vacía sin que nadie la
  // vaciara. Se espera a la carga, y si falla se puede reintentar.
  const [imgCarga, setImgCarga] = useState<'cargando' | 'lista' | 'error'>('cargando')
  const [imgIntento, setImgIntento] = useState(0)

  useEffect(() => {
    if (step !== 'imagehosts' || imgCarga === 'lista') return
    let activo = true
    setImgCarga('cargando')
    // Con la lista que ya hay (en una instalación nueva, Pixhost): el usuario la cambia o la deja.
    fetchSettings().then(s => {
      if (!activo) return
      setImgAvailable(s.image_hosts_available)
      setImgEnabled(s.image_hosts_enabled ?? [])
      setImgCarga('lista')
    }).catch(() => { if (activo) setImgCarga('error') })
    return () => { activo = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- imgCarga solo decide si hay que cargar
  }, [step, imgIntento])

  // Providers step: load the same real, persisted order Configuración
  // reads (falls back to the backend's own default when nothing was ever
  // saved) instead of a separately hand-typed copy of that default here,
  // which could silently drift out of sync.
  //
  // The fetch is async and races with the user: if they start dragging
  // before it resolves, applying its result afterwards would silently
  // overwrite their in-progress reorder (visually: the item jumps, then
  // "snaps back" to the fetched order). nomOrderTouchedRef blocks that.
  const nomOrderTouchedRef = useRef(false)
  // Until the saved order arrives (or a drag), Continue leaves it as it is: the one on screen is the built-in default.
  const nomOrderReadRef = useRef(false)
  useEffect(() => {
    if (step !== 'providers') return  // by then there is a session: asked at mount, the first run got a 401
    fetchSettings().then(s => {
      nomOrderReadRef.current = true
      if (!nomOrderTouchedRef.current && s.provider_priority_order?.length) setNomProviderOrder(s.provider_priority_order)
    }).catch(() => { /* keep the built-in default */ })
  }, [step])
  function handleNomProviderOrderChange(next: string[]) {
    nomOrderTouchedRef.current = true
    setNomProviderOrder(next)
  }

  async function handleTestImghost(hostId: string) {
    setImgTesting(hostId)
    try {
      const r = await testImghostConnection(hostId, imgKeys[hostId]?.trim() || undefined)
      setImgTest(p => ({ ...p, [hostId]: r }))
    } catch {
      setImgTest(p => ({ ...p, [hostId]: { ok: false, service: 'imghost', status: 'connection_error', message: t('Error') } }))
    } finally { setImgTesting(null) }
  }

  // Instances step state
  const [instances, setInstances] = useState<InstanceDraft[]>([])
  // Las ya guardadas salen del borrador, pero siguen contando para la sincronización final
  // (las de antes de recargar, en setupStatus).
  const [instancesGuardadas, setInstancesGuardadas] = useState(0)
  const [instDraft, setInstDraft] = useState<Partial<InstanceDraft>>({ type: 'radarr', is_4k: false, is_anime: false })
  const [instError, setInstError] = useState<string | null>(null)
  // Los errores de cada campo, en su propio campo (los mismos que en Instancias).
  const [instErrores, setInstErrores] = useState<ErroresDeCampo>({})
  const [instAckSkip, setInstAckSkip] = useState(false)
  const [instPathAckSkip, setInstPathAckSkip] = useState(false)

  // Upload tag — set on the tracker step (see handleTracker). Until it is typed, eMuwarez's own, and none elsewhere.
  // A group typed stays on changing tracker (it is the user's); an emptied one goes back to the default.
  const [typedTag, setTypedTag] = useState<string | null>(null)
  const nomTag = typedTag ?? (isEmu ? 'EMUWAREZ' : '')
  // Providers step state. Same default as the backend's provider_priority_order
  // setting (web/api/settings.py::_DEFAULT_PRIORITY) — offered here too so it's
  // configured from the start instead of only reachable via Settings later.
  const [nomProviderOrder, setNomProviderOrder] = useState<string[]>(['AMZN', 'NF', 'DSNP', 'MAX', 'ATVP'])

  // Connection test state
  const [tmdbTestResult, setTmdbTestResult] = useState<IntegrationTestResult | null>(null)
  const [tmdbTesting, setTmdbTesting] = useState(false)
  const [trackerTestResult, setTrackerTestResult] = useState<IntegrationTestResult | null>(null)
  const [trackerTesting, setTrackerTesting] = useState(false)
  const [instTestResult, setInstTestResult] = useState<IntegrationTestResult | null>(null)
  const [instTesting, setInstTesting] = useState(false)

  function wrap(fn: () => Promise<void>) {
    return async () => {
      setError(null)
      setLoading(true)
      try {
        await fn()
      } catch (err) {
        setError(err instanceof Error ? err.message : t('Error inesperado'))
      } finally {
        setLoading(false)
      }
    }
  }

  async function handleTestTmdb() {
    setTmdbTesting(true)
    setTmdbTestResult(null)
    try {
      const r = await testTmdbConnection({ api_key: tmdbKey || undefined, region: tmdbRegion || undefined })
      setTmdbTestResult(r)
    } catch {
      setTmdbTestResult({ ok: false, service: 'tmdb', status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setTmdbTesting(false)
    }
  }

  async function handleTestTracker() {
    setTrackerTesting(true)
    setTrackerTestResult(null)
    try {
      const key = trackerKey || undefined
      setTrackerTestResult(await (isEmu ? testEmuwarezConnection({ api_key: key }) : testTrackerConnection(tracker.id, key)))
    } catch {
      setTrackerTestResult({ ok: false, service: tracker.id, status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setTrackerTesting(false)
    }
  }

  async function handleTestInst() {
    if (!instDraft.url?.trim() || !instDraft.api_key?.trim()) {
      setInstTestResult({ ok: false, service: 'arr', status: 'not_configured', message: t('Introduce URL y API key antes de probar') })
      return
    }
    setInstTesting(true)
    setInstTestResult(null)
    try {
      const r = await testArrConnection({
        kind: instDraft.type ?? 'radarr',
        base_url: instDraft.url!.trim(),
        api_key: instDraft.api_key!.trim(),
      })
      setInstTestResult(r)
    } catch {
      setInstTestResult({ ok: false, service: instDraft.type ?? 'arr', status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setInstTesting(false)
    }
  }

  const handleAdmin = wrap(async () => {
    if (adminPass !== adminPass2) throw new Error(t('Las contraseñas no coinciden'))
    await setupAdmin(adminUser.trim(), adminPass)
    // Auto-login after admin creation
    await login(adminUser.trim(), adminPass)
    setAdminCreated(true)
    setStep('emu')
  })

  const handleTracker = wrap(async () => {
    // Before the key: a saved key makes a reload skip this step, and the group chosen here would be lost.
    await updateSettings({
      // The other trackers' user is read with their key.
      emu_username: (isEmu && emuUsername.trim()) || undefined,
      // Emptied for eMuwarez it is its own group, which the field shows, not one saved before.
      default_release_tag: nomTag.trim() || (isEmu ? 'EMUWAREZ' : undefined),
      // Elsewhere an empty group means none: the setting's default is eMuwarez's own.
      upload_sin_grupo: !isEmu && !nomTag.trim(),
    })
    // Empty only when the test passed with the key already saved (back to this step, tracker changed and changed back).
    if (trackerKey.trim()) await setupTracker(trackerKey, tracker.id)
    setStep('instances')
  })

  async function addInstance() {
    setInstError(null)
    const errores = validarInstancia(instDraft, true)
    setInstErrores(errores)
    if (Object.keys(errores).length > 0) { enfocarPrimerError('.setup-caja'); return }
    // Always re-test right before adding (not just when "Probar conexión" was
    // clicked separately) — otherwise a well-formed but unreachable/wrong
    // instance got added silently, only failing much later when a sync ran.
    setInstTesting(true)
    setInstTestResult(null)
    let result: IntegrationTestResult
    try {
      result = await testArrConnection({
        kind: instDraft.type ?? 'radarr',
        base_url: instDraft.url!.trim(),
        api_key: instDraft.api_key!.trim(),
      })
    } catch {
      result = { ok: false, service: instDraft.type ?? 'arr', status: 'connection_error', message: t('Error al contactar con el servidor') }
    }
    setInstTestResult(result)
    setInstTesting(false)
    if (!result.ok) {
      setInstError(result.message || t('No se pudo conectar con la instancia.'))
      return
    }
    setInstances(prev => [...prev, {
      id: Date.now(),
      type: instDraft.type ?? 'radarr',
      name: instDraft.name!.trim(),
      url: instDraft.url!.trim(),
      api_key: instDraft.api_key!.trim(),
      is_4k: instDraft.is_4k ?? false,
      is_anime: instDraft.is_anime ?? false,
    }])
    setInstDraft({ type: 'radarr', is_4k: false, is_anime: false })
    setInstTestResult(null)
  }

  const handleInstances = wrap(async () => {
    // Una a una, y cada una sale del borrador al guardarse: si la segunda
    // falla, reintentar no vuelve a mandar la primera (ya existe).
    for (const i of instances) {
      await setupInstance({
        type: i.type, name: i.name, url: i.url, api_key: i.api_key,
        is_4k: i.is_4k, is_anime: i.is_anime,
      })
      setInstances(prev => prev.filter(x => x.id !== i.id))
      setInstancesGuardadas(n => n + 1)
    }
    setStep('tmdb')
  })

  const handleTmdb = wrap(async () => {
    // No skip path: the "Continuar" button is disabled unless tmdbCanContinue
    // (a passing live test), so tmdbKey is always non-empty and valid here.
    await setupTmdb(tmdbKey, tmdbRegion)
    setStep('qbit')
  })

  const handleQbit = wrap(async () => {
    // Opcional: sin URL no se configura nada, pero el servidor apunta igual
    // que el paso está hecho, para retomar después de él al recargar.
    if (qbitUrl.trim() && !isValidHttpUrl(qbitUrl)) {
      throw new Error(t('La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido'))
    }
    await setupQbit(qbitUrl.trim(), qbitUser.trim(), qbitPass, qbitTag.trim())
    setStep('providers')
  })

  const handleProviders = wrap(async () => {
    if (nomOrderReadRef.current || nomOrderTouchedRef.current) await updateSettings({ provider_priority_order: nomProviderOrder })
    // El servidor apunta que este paso está hecho: sin ello, recargar en el de imágenes volvía a este.
    await setupProviders()
    setStep('imagehosts')
  })

  const handleImghosts = wrap(async () => {
    const keys = Object.fromEntries(Object.entries(imgKeys).filter(([, v]) => v.trim()))
    await setupImghosts(imgEnabled, keys)
    setStep('complete')
  })

  const handleComplete = wrap(async () => {
    await setupComplete()
    if (instances.length > 0 || instancesGuardadas > 0 || setupStatus.radarr_instances + setupStatus.sonarr_instances > 0) {
      // Fire-and-forget: a full sync can take a while (or even a few
      // minutes on a real library), and awaiting it here used to leave this
      // screen looking frozen — only the button's own label quietly changed
      // to "Inicializando…" with no other feedback. This now flows through
      // the same active/done lifecycle as the manual "sincronizar
      // biblioteca" button (services/library.py::_lib_sync_guard), so once
      // AppShell mounts, SyncContext picks it up on its own and shows it
      // live in the top-bar banner — no need to block finishing setup on it.
      startLibrarySync(true).catch(() => { /* the Dashboard's own sync button covers a failed kick-off */ })
    }
    onComplete()
  })

  const stepIdx = SETUP_STEPS.indexOf(step)
  // On a step change the focus goes to the new step's title, so a screen reader announces it and Tab carries on from
  // the top of the step (the button that moved on is gone). Not on the first render: the page has just opened.
  const tituloPaso = useRef<HTMLHeadingElement>(null)
  // The step the focus was last placed for: compared with the current one (not a first-run flag, which StrictMode's
  // second effect run would take for a step change).
  const pasoAnterior = useRef(step)
  useEffect(() => {
    if (pasoAnterior.current === step) return
    pasoAnterior.current = step
    tituloPaso.current?.focus({ preventScroll: true })
  }, [step])
  // «Atrás» desde el paso siguiente al del tracker: el admin ya está creado y no se deshace. Solo a pasos vistos en esta
  // visita (se avanza de uno en uno desde el inicial): tras recargar, el anterior tendría la prueba de la key sin hacer.
  const anterior = SETUP_STEPS[stepIdx - 1]
  const puedeVolver = stepIdx - 1 >= Math.max(SETUP_STEPS.indexOf(initialStep), SETUP_STEPS.indexOf('emu'))
  const atras = puedeVolver
    ? <BotonAtras onClick={() => { setError(null); setStep(anterior) }} disabled={loading} />
    : <span />
  const adminPasswordValid = PASSWORD_RULES.every(rule => rule.test(adminPass))
  // No skip escape hatch here (unlike TMDb/instances/qBit below) — an
  // unverified or invalid tracker key would let setup finish while everything
  // that needs one (uploads, requests, catalog) silently can't work.
  const trackerCanContinue = Boolean(trackerTestResult?.ok)
  // Las ya guardadas cuentan: al volver atrás a este paso salen del borrador, pero existen.
  const hayInstancias = instances.length > 0 || instancesGuardadas > 0
    || setupStatus.radarr_instances + setupStatus.sonarr_instances > 0
  // El aviso depende solo de si hay instancias: «Entiendo» habilita Continuar, pero
  // el aviso y su casilla se quedan, para poder desmarcarla.
  const instancesCanContinue = hayInstancias || instAckSkip
  const tmdbCanContinue = Boolean(tmdbTestResult?.ok)

  return (
    <div className="setup-wizard-wrap hud-app">
      <div className="setup-wizard">
        <div className="wizard-logo">
          <AppLogo size={40} />
          <h1 className="wizard-logo-title setup-mt-8" translate="no">eMuwarr</h1>
          <div className="wizard-logo-sub">{t('Asistente de configuración inicial')}</div>
        </div>

        <StepsBar current={step} steps={SETUP_STEPS} />

        <div className="wizard-card">
          <h2 className="wizard-step-title setup-titulo-paso" ref={tituloPaso} tabIndex={-1}>
            <StepTitleIcon step={step} tracker={tracker} />
            <span>
              {SETUP_STEP_LABELS[step]}
              <span className="setup-paso-de">{t(' · paso {n} de {total}', { n: stepIdx + 1, total: SETUP_STEPS.length })}</span>
            </span>
          </h2>

          {/* Welcome step */}
          {step === 'welcome' && (
            <>
              <div className="wizard-step-desc setup-mb-12">
                {t('eMuwarr es una aplicación que:')}
              </div>
              <div className="wizard-feature-grid">
                <FeatureCard icon={FEATURE_ICONS.sync} text={t('Gestiona y sincroniza tus bibliotecas de Radarr y Sonarr')} />
                <FeatureCard icon={FEATURE_ICONS.upload} text={t('Prepara y sube contenido siguiendo la nomenclatura de cada tracker')} />
                <FeatureCard icon={FEATURE_ICONS.audio} text={t('Reordena y renombra las pistas de vídeo, audio y subtítulos adecuadamente')} />
                <FeatureCard icon={FEATURE_ICONS.parallel} text={t('Cualquier subida se puede ejecutar en paralelo')} />
                <FeatureCard icon={FEATURE_ICONS.unique} text={t('Muestra el contenido único que aún no está en eMuwarez')} />
                <FeatureCard icon={FEATURE_ICONS.requests} text={t('Se conecta con tus trackers para listar las peticiones actuales')} />
                <FeatureCard icon={FEATURE_ICONS.recommendUpload} text={t('Recomienda subir contenido compatible con una petición existente')} />
                <FeatureCard icon={FEATURE_ICONS.recommendRequest} text={t('Te recomienda crear una petición si tienes contenido faltante nuevo')} />
              </div>
              <div className="wizard-actions">
                <span />
                <button className="btn btn-primary" onClick={() => setStep('admin')}>
                  {t('Empezar')}
                </button>
              </div>
            </>
          )}

          {/* Admin step */}
          {step === 'admin' && (
            <>
              <div className="wizard-step-desc">
                {t('Crea la cuenta de administrador local. La contraseña debe tener al menos 12 caracteres, una mayúscula, una minúscula, un número y un símbolo.')}
              </div>
              {adminCreated && <div className="alert alert-success setup-mb-14">{t('Admin creado. Iniciando sesión…')}</div>}
              <div className="wizard-fields">
                <div className="form-group">
                  <label htmlFor="setup-campo-1" className="form-label">{t('Usuario')}</label>
                  <input id="setup-campo-1" className="form-input" placeholder="admin" autoComplete="username" autoCapitalize="none" spellCheck={false} value={adminUser} onChange={e => setAdminUser(e.target.value)} />
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-2" className="form-label">{t('Contraseña')}</label>
                  <input id="setup-campo-2" className="form-input" type="password" placeholder={t('Mínimo 12 caracteres')} autoComplete="new-password" value={adminPass} onChange={e => setAdminPass(e.target.value)} />
                  <PasswordChecklist password={adminPass} />
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-3" className="form-label">{t('Confirmar contraseña')}</label>
                  <input id="setup-campo-3" className="form-input" type="password" placeholder={t('Repite la contraseña')} autoComplete="new-password" value={adminPass2} onChange={e => setAdminPass2(e.target.value)} />
                  {adminPass2 && (
                    <span className={adminPass === adminPass2 ? 'setup-coinciden setup-coinciden-ok' : 'setup-coinciden'}>
                      {adminPass === adminPass2 ? t('✓ Las contraseñas coinciden') : t('✗ Las contraseñas no coinciden')}
                    </span>
                  )}
                </div>
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="wizard-actions">
                <span />
                <button className="btn btn-primary" onClick={handleAdmin} disabled={loading || !adminUser || !adminPasswordValid || adminPass !== adminPass2}>
                  {loading ? t('Creando…') : t('Crear admin')}
                </button>
              </div>
            </>
          )}

          {/* Tracker step */}
          {step === 'emu' && (
            <>
              <div className="wizard-step-desc">{t('El primer tracker al que subirás. Los demás se añaden después en Configuración.')}</div>
              <div className="wizard-fields">
                {trackers.length > 1 && (
                  <div className="form-group">
                    <label htmlFor="setup-tracker" className="form-label">{t('Tracker')}</label>
                    <select id="setup-tracker" className="form-input form-select" value={tracker.id} disabled={trackerTesting || loading}
                      onChange={e => { setTrackerId(e.target.value); setTrackerKey(''); setTrackerTestResult(null); setError(null); setTypedTag(v => v?.trim() || null) }}>
                      {trackers.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
                    </select>
                  </div>
                )}
                <div className="form-group">
                  <label htmlFor="setup-campo-4" className="form-label setup-label-enlace">
                    {t('API key de {name}', { name: tracker.name })}
                    <a
                      href={tracker.url}
                      target="_blank" rel="noreferrer" className="hover-link setup-enlace-icono"
                      title={t('Abrir {name}', { name: tracker.name })}
                    >
                      <ExternalLinkButtonIcon />
                    </a>
                  </label>
                  <CampoClave id="setup-campo-4" value={trackerKey} onChange={v => { setTrackerKey(v); setTrackerTestResult(null) }} placeholder={t('API key de {name}', { name: tracker.name })} readOnly={trackerTesting} />
                </div>
                {isEmu && (
                  <div className="form-group">
                    <label htmlFor="setup-campo-5" className="form-label">{t('Mi usuario de eMuwarez')}</label>
                    <input id="setup-campo-5" className="form-input" autoComplete="off" spellCheck={false} value={emuUsername} onChange={e => setEmuUsername(e.target.value)} placeholder={t('Tu nombre de usuario en eMuwarez')} />
                    <span className="form-hint">{t('Se usa para reconocer cuáles de todas las peticiones descargadas las has creado tú.')}</span>
                  </div>
                )}
                <div className="form-group">
                  <label htmlFor="setup-campo-6" className="form-label">{t('Tag del grupo de subida')}</label>
                  <input id="setup-campo-6" className="form-input" autoComplete="off" autoCapitalize="characters" spellCheck={false} value={nomTag} onChange={e => setTypedTag(e.target.value)} placeholder={isEmu ? 'EMUWAREZ' : t('Sin grupo')} />
                  <span className="form-hint">{t('El tag que va tras el último «-» en el nombre del torrent (tu grupo/usuario).')}</span>
                </div>
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="setup-fila-prueba">
                <button className="btn btn-secondary btn-sm" onClick={handleTestTracker} disabled={trackerTesting || loading} type="button">
                  {trackerTesting ? t('Probando…') : t('Probar conexión')}
                </button>
                <ResultadoPrueba resultado={trackerTestResult} />
              </div>
              {/* Antes de probar es una indicación, no un error: el usuario aún no ha hecho nada mal. Probar con la
                  key vacía tampoco lo es: el resultado ya dice «Sin configurar» en ámbar. */}
              {!trackerCanContinue && (trackerTestResult?.ok === false && trackerTestResult.status !== 'not_configured' ? (
                <div role="alert" className="alert alert-error setup-mt-10">
                  {t('La key no ha pasado la prueba. Sin una key válida no se puede continuar: revísala y vuelve a pulsar «Probar conexión».')}
                </div>
              ) : (
                <p className="form-hint setup-mt-10">
                  {t('Pulsa «Probar conexión»: hace falta una key válida para seguir.')}
                </p>
              ))}
              <div className="wizard-actions">
                <span />
                <button className="btn btn-primary" onClick={handleTracker} disabled={loading || !trackerCanContinue}>
                  {loading ? t('Guardando…') : t('Continuar')}
                </button>
              </div>
            </>
          )}

          {/* Instances step */}
          {step === 'instances' && (
            <>
              <div className="wizard-step-desc">{t('Añade tus instancias Radarr y/o Sonarr.')}</div>
              {instances.length > 0 && (
                <div className="setup-mb-14">
                  {instances.map(inst => (
                    <div key={inst.id} className="wizard-instance">
                      <div className="instance-card-info">
                        <ServiceIcon type={inst.type} size={22} />
                        <div>
                          <div className="instance-card-name">{inst.name}</div>
                          <div className="instance-card-url">{inst.url}</div>
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        aria-label={t('Quitar {name}', { name: inst.name })}
                        onClick={() => setInstances(prev => prev.filter(i => i.id !== inst.id))}
                      ><IconoCerrar size={14} /></button>
                    </div>
                  ))}
                </div>
              )}
              <div className="wizard-fields setup-caja">
                <div className="setup-caja-titulo">
                  {t('Añadir instancia')}
                </div>
                <div className="setup-dos-col setup-mb-12" role="radiogroup" aria-label={t('Tipo de instancia')}>
                  {(['radarr', 'sonarr'] as const).map(kind => (
                    <button
                      key={kind}
                      type="button"
                      role="radio"
                      aria-checked={instDraft.type === kind}
                      onClick={() => setInstDraft(p => ({ ...p, type: kind }))}
                      className={instDraft.type === kind ? 'setup-tipo setup-tipo-activo' : 'setup-tipo'}
                    >
                      <ServiceIcon type={kind} size={24} />
                      <span>
                        <span className="setup-tipo-nombre">{kind === 'radarr' ? 'Radarr' : 'Sonarr'}</span>
                        <span className="setup-tipo-sub">{kind === 'radarr' ? t('Películas') : t('Series')}</span>
                      </span>
                    </button>
                  ))}
                </div>
                <div className="setup-dos-col">
                  <Campo id="setup-campo-7" etiqueta={t('Nombre')} error={instErrores.name}>
                    {c => <input {...c} className="form-input" autoComplete="off" placeholder={instDraft.type === 'sonarr' ? t('Sonarr principal') : t('Radarr principal')} value={instDraft.name ?? ''} onChange={e => setInstDraft(p => ({ ...p, name: e.target.value }))} />}
                  </Campo>
                  <Campo id="setup-campo-8" etiqueta="URL" error={instErrores.url}>
                    {c => <input {...c} className="form-input" type="url" inputMode="url" autoComplete="off" spellCheck={false} placeholder={instDraft.type === 'sonarr' ? 'http://192.168.1.100:8989' : 'http://192.168.1.100:7878'} value={instDraft.url ?? ''} onChange={e => setInstDraft(p => ({ ...p, url: e.target.value }))} />}
                  </Campo>
                  <Campo id="setup-campo-9" etiqueta="API key" error={instErrores.api_key}>
                    {c => <input {...c} className="form-input" type="password" autoComplete="off" placeholder="API key" value={instDraft.api_key ?? ''} onChange={e => setInstDraft(p => ({ ...p, api_key: e.target.value }))} />}
                  </Campo>
                </div>
                <div className="setup-checks">
                  <label className="checkbox-label">
                    <input type="checkbox" checked={instDraft.is_4k ?? false} onChange={e => setInstDraft(p => ({ ...p, is_4k: e.target.checked }))} /> 4K
                  </label>
                  <label className="checkbox-label">
                    <input type="checkbox" checked={instDraft.is_anime ?? false} onChange={e => setInstDraft(p => ({ ...p, is_anime: e.target.checked }))} /> Anime
                  </label>
                </div>
                {instError && <div role="alert" className="form-error setup-mt-8">{instError}</div>}
                <div className="setup-fila-acciones">
                  <button className="btn btn-secondary btn-sm" onClick={addInstance} disabled={instTesting} type="button">
                    {instTesting ? t('Comprobando…') : t('+ Añadir instancia')}
                  </button>
                  <button className="btn btn-secondary btn-sm" onClick={handleTestInst} disabled={instTesting} type="button">
                    {instTesting ? t('Probando…') : t('Probar conexión')}
                  </button>
                  <ResultadoPrueba resultado={instTestResult} />
                </div>
                {instTestResult?.ok && instTestResult.details?.content_visible === false && (
                  <div role="alert" className="alert alert-error setup-mt-10">
                    <IconoAviso /> {tj('La conexión funciona, pero eMuwarr {bold} de esta instancia: sus carpetas raíz no están accesibles desde aquí (probablemente el volumen de medios no está montado igual que en Radarr/Sonarr).', { bold: <strong>{t('no puede ver el contenido')}</strong> })}
                    {Array.isArray(instTestResult.details?.root_folders) && (
                      <ul className="setup-raices">
                        {(instTestResult.details.root_folders as { path: string; exists: boolean }[]).map((r, i) => (
                          <li key={i} className={r.exists ? 'setup-raiz-ok' : 'setup-raiz-falta'}>
                            {r.exists ? '✓' : '✗'} {r.path}
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="setup-mt-6">{t('Sin acceso a los ficheros no se podrá leer el mediainfo ni subir.')}</div>
                    <label className="checkbox-label setup-bloque">
                      <input type="checkbox" checked={instPathAckSkip} onChange={e => setInstPathAckSkip(e.target.checked)} /> {t('Entiendo, continuar igualmente')}
                    </label>
                  </div>
                )}
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              {!hayInstancias && (
                <div className="alert alert-warning setup-mt-10">
                  {t('Todavía no has añadido ninguna instancia. Si continúas sin añadir ninguna, la biblioteca no tendrá contenido que cruzar hasta que la corrijas más tarde en Configuración.')}
                  <label className="checkbox-label setup-bloque">
                    <input type="checkbox" checked={instAckSkip} onChange={e => setInstAckSkip(e.target.checked)} /> {t('Entiendo, continuar sin añadir instancias')}
                  </label>
                </div>
              )}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleInstances} disabled={loading || !instancesCanContinue}>
                  {loading ? t('Guardando…') : t('Continuar')}
                </button>
              </div>
            </>
          )}

          {/* TMDb step */}
          {step === 'tmdb' && (
            <>
              <div className="wizard-step-desc">{t('Los títulos y pósters vienen de Radarr/Sonarr, no de aquí. La API key de TMDb se usa para tres cosas concretas:')}</div>
              <div className="alert setup-nota">
                <div className="setup-mb-6">
                  {tj('{title} según la guía de eMuwarez, si el título existe en español debe usarse en español. Sonarr toma los títulos de TVDB, a menudo en inglés («Los Serrano» → «The Serrano»); con la key se traducen, como ya hace Radarr con las películas.', { title: <strong>{t('1. Traducir títulos de series al español:')}</strong> })}
                </div>
                <div className="setup-mb-6">
                  {tj('{title} si se detecta que el Source es {source} sin proveedor, se consulta en TMDb (según la región) y se propone el de mayor prioridad.', { title: <strong>{t('2. Detectar el proveedor al subir:')}</strong>, source: <strong>WEB-DL</strong> })}
                </div>
                <div>
                  {tj('{title} es necesaria para completar los metadatos de la ficha en eMuwarez durante la subida.', { title: <strong>{t('3. La necesita Uploadrr:')}</strong> })}
                </div>
              </div>
              <div className="wizard-fields">
                <div className="form-group">
                  <label htmlFor="setup-campo-10" className="form-label setup-label-enlace">
                    {t('API key TMDb')}
                    <a
                      href="https://www.themoviedb.org/settings/api"
                      target="_blank" rel="noreferrer" className="hover-link setup-enlace-icono"
                      title={t('Abrir la página de API de TMDb')}
                    >
                      <ExternalLinkButtonIcon />
                    </a>
                  </label>
                  <CampoClave id="setup-campo-10" value={tmdbKey} onChange={v => { setTmdbKey(v); setTmdbTestResult(null) }} placeholder={t('API key de TMDb')} />
                  <div className="setup-enlace-fila">
                    <a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noreferrer" className="hover-link setup-t115">
                      {t('Cómo obtener una API key en TMDb')}
                    </a>
                    <InfoIcon text={t("1. Crea una cuenta gratuita en themoviedb.org. 2. Ve a Configuración → API (el enlace de arriba). 3. Solicita una key de tipo 'Developer' rellenando el formulario (uso personal/no comercial). 4. Copia la 'Clave de API (v3 auth)' y pégala aquí.")} />
                  </div>
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-11" className="form-label">{t('Región')}</label>
                  <select id="setup-campo-11" className="form-input form-select" value={tmdbRegion} onChange={e => setTmdbRegion(e.target.value)}>
                    {REGION_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label} ({o.value})</option>)}
                  </select>
                  <div className="setup-pie setup-muted">
                    {t('Región usada para detectar en qué plataforma (proveedor) está disponible cada título.')}
                  </div>
                </div>
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="setup-fila-prueba">
                <button className="btn btn-secondary btn-sm" onClick={handleTestTmdb} disabled={tmdbTesting || loading} type="button">
                  {tmdbTesting ? t('Probando…') : t('Probar conexión')}
                </button>
                <ResultadoPrueba resultado={tmdbTestResult} />
              </div>
              {!tmdbCanContinue && (tmdbTestResult?.ok === false && tmdbTestResult.status !== 'not_configured' ? (
                <div role="alert" className="alert alert-error setup-mt-10">
                  {t('La key no ha pasado la prueba. TMDb es obligatorio, así que este paso no se puede saltar: revísala y vuelve a pulsar «Probar conexión».')}
                </div>
              ) : (
                <p className="form-hint setup-mt-10">
                  {t('Pulsa «Probar conexión»: hace falta una key de TMDb válida para seguir. Este paso no se puede saltar.')}
                </p>
              ))}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleTmdb} disabled={loading || !tmdbCanContinue}>
                  {loading ? t('Guardando…') : t('Continuar')}
                </button>
              </div>
            </>
          )}

          {/* qBittorrent step */}
          {step === 'qbit' && (
            <>
              <div className="wizard-step-desc">
                {t('Cliente qBittorrent que usará Uploadrr para añadir el .torrent tras subir.')}
              </div>
              <div className="wizard-fields">
                <div className="form-group">
                  <label htmlFor="setup-campo-12" className="form-label">{t('URL del WebUI')}</label>
                  <input id="setup-campo-12" className="form-input" type="url" inputMode="url" autoComplete="off" spellCheck={false} value={qbitUrl} onChange={e => setQbitUrl(e.target.value)} placeholder="http://127.0.0.1:8080" />
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-13" className="form-label">{t('Tag')}</label>
                  <input id="setup-campo-13" className="form-input" autoComplete="off" spellCheck={false} value={qbitTag} onChange={e => setQbitTag(e.target.value)} placeholder={t('Subidas')} />
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-14" className="form-label">{t('Usuario')}</label>
                  <input id="setup-campo-14" className="form-input" value={qbitUser} onChange={e => setQbitUser(e.target.value)} placeholder="admin" autoComplete="off" autoCapitalize="none" spellCheck={false} />
                </div>
                <div className="form-group">
                  <label htmlFor="setup-campo-15" className="form-label">{t('Contraseña')}</label>
                  <input id="setup-campo-15" type="password" className="form-input" value={qbitPass} onChange={e => setQbitPass(e.target.value)} placeholder={t('Contraseña del WebUI')} autoComplete="new-password" />
                </div>
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="setup-fila-prueba">
                <button className="btn btn-secondary btn-sm" onClick={handleTestQbit} disabled={qbitTesting || loading || !qbitUrl.trim()} type="button">
                  {qbitTesting ? t('Probando…') : t('Probar conexión')}
                </button>
                <ResultadoPrueba resultado={qbitTestResult} />
              </div>
              {!qbitUrl.trim() && (
                <div className="alert alert-warning setup-mt-10">
                  {t('Sin qBittorrent configurado, los torrents no se añadirán automáticamente a su cola tras subir: tendrás que hacerlo a mano. Podrás configurarlo más tarde en Configuración.')}
                </div>
              )}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleQbit} disabled={loading}>
                  {loading ? t('Guardando…') : qbitUrl.trim() ? t('Continuar') : t('Omitir')}
                </button>
              </div>
            </>
          )}

          {/* Video providers step */}
          {step === 'providers' && (
            <>
              <div className="wizard-step-desc">
                {tj('Cuando el mismo contenido está disponible en varias plataformas de streaming (Amazon, Netflix, Disney+...), esta prioridad decide cuál recomendar automáticamente para la subida. {hint} los de arriba tienen preferencia. Cada proveedor tiene su propio icono para reconocerlo de un vistazo.', {
                  hint: <PistaReordenar raton={t('Arrastra para reordenar (o usa las flechas desde el asa de cada fila):')} dedo={t('Reordena con las flechas de cada fila:')} />,
                })}
              </div>
              <ProviderPriorityPicker order={nomProviderOrder} onChange={handleNomProviderOrderChange} linkIcons={false} />
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleProviders} disabled={loading}>
                  {loading ? t('Guardando…') : t('Continuar')}
                </button>
              </div>
            </>
          )}

          {/* Image hosts step */}
          {step === 'imagehosts' && (() => {
            const activos = imgEnabled.filter(id => imgAvailable.some(h => h.id === id))
            const resto = imgAvailable.filter(h => !activos.includes(h.id))
            const fila = (id: string, asa?: DragHandleProps, botones?: React.ReactNode) => {
              const h = imgAvailable.find(x => x.id === id); if (!h) return null
              const enabled = imgEnabled.includes(h.id)
              const prueba = imgTest[h.id]
              return (
                <div className="setup-host">
                  <div className="setup-host-fila">
                    {asa ? (
                      <HoverTitle
                        as="span"
                        tip={t('Arrastra para reordenar, o usa las flechas del teclado')}
                        {...asa}
                        className="drag-handle setup-asa"
                        style={asa.style}
                      ><DragHandleIcon /></HoverTitle>
                    ) : <span className="setup-hueco" />}
                    {botones}
                    {/* Casilla, icono y nombre en una etiqueta: tocar el nombre marca la casilla. */}
                    <label className="setup-host-etiqueta">
                      <input type="checkbox" aria-label={t('Usar {name}', { name: h.label })} checked={enabled}
                        onChange={() => setImgEnabled(p => p.includes(h.id) ? p.filter(x => x !== h.id) : [h.id, ...p])} />
                      <Favicon domain={domainOf(h.url)} size={14} background="var(--overlay-light)" fallback={<ServiceIcon type="imghost" size={14} />} />
                      <span className="setup-t13">{h.label}</span>
                    </label>
                    {h.needs_key && <span className="badge nom-na">API key</span>}
                    {enabled && (
                      <button className="btn btn-secondary btn-sm setup-probar"
                        onClick={() => handleTestImghost(h.id)} disabled={imgTesting === h.id} type="button">
                        {imgTesting === h.id ? t('Probando…') : t('Probar')}
                      </button>
                    )}
                  </div>
                  {h.needs_key && enabled && (
                    <input type="password" className="form-input setup-mt-6" autoComplete="new-password"
                      value={imgKeys[h.id] ?? ''} onChange={e => setImgKeys(p => ({ ...p, [h.id]: e.target.value }))}
                      placeholder={t('API key de {name}', { name: h.label })} />
                  )}
                  {prueba && <div className="setup-pie"><ResultadoPrueba resultado={prueba} /></div>}
                </div>
              )
            }
            return (
            <>
              <div className="wizard-step-desc">
                {tj('Dónde suben las capturas que acompañan al torrent. Se prueban en este orden: {hint} De entrada va {host}, que no pide key; puedes quitarlo o añadir otros.', {
                  hint: <PistaReordenar raton={t('arrastra los activos para reordenarlos, o usa las flechas desde su asa.')} dedo={t('reordena los activos con las flechas de cada fila.')} />,
                  host: <strong>Pixhost</strong>,
                })}
              </div>
              <div className="wizard-fields setup-gap-8">
                <SortableList etiqueta={id => imgAvailable.find(h => h.id === id)?.label ?? id} ids={activos} onChange={setImgEnabled} gap={8}
                  renderRow={(id, _idx, { handleProps, botones }) => fila(id, handleProps, botones)} />
                {resto.map(h => <div key={h.id}>{fila(h.id)}</div>)}
              </div>
              {imgCarga === 'lista' && activos.length === 0 && (
                <div role="status" className="alert alert-warning setup-mt-10">
                  {t('Sin proveedores: añade al menos uno o las subidas no podrán arrancar.')}
                </div>
              )}
              {imgCarga === 'cargando' && <p className="setup-t13 text-muted" role="status">{t('Cargando los proveedores…')}</p>}
              {imgCarga === 'error' && (
                <div role="alert" className="alert alert-error setup-mt-14">
                  {t('No se pudieron cargar los proveedores de imágenes.')}{' '}
                  <button className="btn btn-secondary btn-sm" type="button" onClick={() => setImgIntento(n => n + 1)}>{t('Reintentar')}</button>
                </div>
              )}
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleImghosts} disabled={loading || imgCarga !== 'lista'}>
                  {loading ? t('Guardando…') : t('Continuar')}
                </button>
              </div>
            </>
            )
          })()}

          {/* Complete step */}
          {step === 'complete' && (
            <>
              <div className="wizard-step-desc">
                {t('Haz clic en Completar para inicializar la aplicación y entrar al dashboard.')}
              </div>
              <div className="alert alert-info">
                {t('Cualquier paso que hayas saltado (Instancias, qBittorrent, proveedores…) se puede configurar más tarde desde Configuración. Si has añadido instancias Radarr/Sonarr, la primera sincronización se ejecutará desde el dashboard.')}
              </div>
              {error && <div role="alert" className="alert alert-error setup-mt-14">{error}</div>}
              <div className="wizard-actions">
                {atras}
                <button className="btn btn-primary" onClick={handleComplete} disabled={loading}>
                  {loading ? t('Inicializando…') : t('Completar setup')}
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
