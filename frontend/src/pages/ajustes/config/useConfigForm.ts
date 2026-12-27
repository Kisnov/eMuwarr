import { useState, useEffect } from 'react'
import { useUnsavedGuard } from '../../../utils/unsavedGuard'
import { fetchSettings, updateSettings, type MarcasTracker, type SettingsData } from '../../../api/settings'
import { usePerfilEmu } from '../../../context/PerfilEmuContext'
import { isValidHttpUrl, isValidPublicUrl } from '../../../utils/validation'
import { MODO_PISTAS_POR_DEFECTO, normalizarModo, type ModoPistas } from '../../../utils/modoPistas'
import { useSettingsMessageAdapter } from '../mensajes'
import { enfocarPrimerError } from '../Campo'
import { adoptLanguage, asLanguage, language, t, type Language } from '../../../i18n'

// El estado del formulario de la pestaña Configuración, compartido por todas sus tarjetas: se carga, se
// compara con lo cargado para saber cuántos campos han cambiado y se guarda de una vez desde la barra de
// guardado. Lo que solo toca una tarjeta (pruebas de conexión, el modal de claves) vive en esa tarjeta.

// Los valores del formulario, uno por campo, serializados para comparar el estado actual con el cargado.
function configSignature(v: {
  tags: string[]; gruposPR: string[]; gruposAnon: string[]; providerOrder: string[]; region: string
  emuUsername: string; ignoreSpecials: boolean; addLogo: boolean; sinGrupo: boolean; excludeGroups: boolean; excludedGroups: string; capturasPorCapitulo: boolean; templateSignature: boolean; plantillaDescripcion: string; modoDePistas: ModoPistas; sinCopiasReflink: boolean; sincronizarAlVolver: boolean
  recentLimit: number; uiLanguage: Language; uploadMaxConcurrent: number; qbitUrl: string; qbitPublicUrl: string; qbitTag: string; qbitUser: string
  imgEnabled: string[]; allowedRoots: string; libraryRoots: string; marcasTrackers: Record<string, MarcasTracker>; pausedTrackers: string[]; principalTracker: string
  newKey?: string; trackerKeys?: Record<string, string>; clearTrackerKeys?: Record<string, boolean>; qbitPass?: string; qbitQui?: string; quitarQui?: boolean; quitarQbitPass?: boolean
}): Record<string, string> {
  const campos: Record<string, unknown> = {
    tags: v.tags, gruposPR: v.gruposPR, gruposAnon: v.gruposAnon, providerOrder: v.providerOrder, region: v.region, emuUsername: v.emuUsername,
    ignoreSpecials: v.ignoreSpecials, addLogo: v.addLogo, sinGrupo: v.sinGrupo, excludeGroups: v.excludeGroups, excludedGroups: v.excludedGroups, capturasPorCapitulo: v.capturasPorCapitulo, templateSignature: v.templateSignature, plantillaDescripcion: v.plantillaDescripcion, modoDePistas: v.modoDePistas, sinCopiasReflink: v.sinCopiasReflink, sincronizarAlVolver: v.sincronizarAlVolver, recentLimit: v.recentLimit, uiLanguage: v.uiLanguage, uploadMaxConcurrent: v.uploadMaxConcurrent, qbitUrl: v.qbitUrl, qbitPublicUrl: v.qbitPublicUrl, qbitTag: v.qbitTag, qbitUser: v.qbitUser, imgEnabled: v.imgEnabled, allowedRoots: v.allowedRoots, libraryRoots: v.libraryRoots, marcasTrackers: v.marcasTrackers, principalTracker: v.principalTracker,
    newKey: v.newKey ?? '', qbitPass: v.qbitPass ?? '', qbitQui: v.qbitQui ?? '', quitarQui: v.quitarQui ?? false, quitarQbitPass: v.quitarQbitPass ?? false,
    // One field per tracker key and per removal, so two keys typed count as two changes.
    ...Object.fromEntries(Object.entries(onlySet(v.trackerKeys)).map(([id, k]) => [`trackerKey:${id}`, k])),
    ...Object.fromEntries(Object.entries(onlySet(v.clearTrackerKeys)).map(([id, q]) => [`clearTrackerKey:${id}`, q])),
    ...Object.fromEntries(v.pausedTrackers.map(id => [`pausedTracker:${id}`, true])),
  }
  return Object.fromEntries(Object.entries(campos).map(([k, x]) => [k, JSON.stringify(x)]))
}

// Without the empty keys and the unticked removals: typing a key and deleting it again changes nothing.
const onlySet = <T,>(x: Record<string, T> = {}) => Object.fromEntries(Object.entries(x).filter(([, v]) => v))

const ERROR_URL_QBIT = t('La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido')
const ERROR_URL_PUBLICA = t('La URL pública debe empezar por http:// o https://, incluir un host válido y no llevar usuario ni contraseña')
const ERROR_URL_QUI = t('La URL del proxy de qui debe empezar por http:// o https:// e incluir un host válido')

// Los grupos de `tags` marcados en `marcados`, con su escritura actual: el backend compara sin distinguir mayúsculas.
export const marcadosEn = (marcados: string[], tags: string[]) =>
  tags.filter(tag => marcados.some(g => g.trim().toLowerCase() === tag.trim().toLowerCase()))

// Las marcas guardadas de los grupos que existen, igual que las compara el formulario (ver prAGuardar).
function marcasDe(s: SettingsData, cual: 'pr' | 'anon'): string[] {
  const tags = s.upload_tags?.length ? s.upload_tags : [s.default_release_tag]
  const marcados = (cual === 'pr' ? s.upload_tags_personal_release : s.upload_tags_anonimos) ?? []
  return marcadosEn(marcados, tags)
}

// Marca o desmarca un grupo en una lista de marcas.
export const alternar = (lista: string[], tag: string, si: boolean) => (si ? [...lista.filter(g => g !== tag), tag] : lista.filter(g => g !== tag))

// Las marcas de cada otro tracker, solo de los grupos que existen (como marcasDe).
function marcasTrackersDe(s: SettingsData, tags: string[]): Record<string, MarcasTracker> {
  return Object.fromEntries((s.other_trackers ?? []).map(({ id }) => {
    const m = s.marcas_por_tracker?.[id]
    return [id, m ? { personal_release: marcadosEn(m.personal_release, tags), anonimos: marcadosEn(m.anonimos, tags) } : null]
  }))
}

export interface TrackerRow { id: string; nombre: string; configured: boolean; masked?: string | null; ids_checked: boolean }

// Every tracker alike. The API keeps eMuwarez's key apart from the rest (`emu_api_key`): only here and in the save.
export function allTrackers(s: SettingsData | null | undefined): TrackerRow[] {
  if (!s) return []
  const emu = { id: 'emu', nombre: 'eMuwarez', configured: !!s.emu_api_key_configured, masked: s.emu_api_key_masked, ids_checked: true }
  return [emu, ...(s.other_trackers ?? [])]
}

// Whether some tracker that can be uploaded to has its key, paused or not: an upload asks for its own tracker's.
export function anyTrackerHasKey(s: SettingsData | null | undefined): boolean {
  return allTrackers(s).some(o => o.configured && o.ids_checked && !isClosed(s, o.id))
}

// Paused in the saved settings (the form's own switch may be ahead of them).
export const isPaused = (s: SettingsData | null | undefined, id: string) => !!s?.paused_trackers?.includes(id)

// Its site is gone: nothing calls it, and its saved key can only be removed.
export const isClosed = (s: SettingsData | null | undefined, id: string) => !!s?.closed_trackers?.includes(id)

// The one chosen as the principal. "": none, so the first that can be uploaded to is («Automático» in the form).
const principalOf = (s: SettingsData) => s.principal_tracker ?? ''

export interface PrincipalOption { id: string; nombre: string; state: string | null }

// The trackers that can be the principal: those with a key, paused or not. The chosen one stays on the list, saying why
// it can't be used now, until another is chosen.
export function principalOptions(s: SettingsData | null | undefined): PrincipalOption[] {
  if (!s) return []
  return allTrackers(s).map(o => ({
    id: o.id, nombre: o.nombre, usable: o.configured && !!o.ids_checked && !isClosed(s, o.id),
    state: isClosed(s, o.id) ? t('Cerrado') : !o.configured ? t('Sin clave') : isPaused(s, o.id) ? t('En pausa') : null,
  })).filter(o => o.usable || o.id === s.principal_tracker).map(({ id, nombre, state }) => ({ id, nombre, state }))
}

// The name of the one in use as the principal; null when no tracker can be uploaded to now.
export const principalInUse = (s: SettingsData | null | undefined): string | null =>
  principalOptions(s).find(o => o.id === s?.principal_in_use && !o.state)?.nombre ?? null

// The chosen principal while it can't be used, with the one standing in for it, if there is one; null if it can, or once
// the form (`picked`) has another one chosen.
export function principalOnHold(s: SettingsData | null | undefined, picked?: string): { chosen: PrincipalOption; inUse: string | null } | null {
  if (picked !== undefined && picked !== s?.principal_tracker) return null
  const chosen = principalOptions(s).find(o => o.id === s?.principal_tracker)
  return chosen?.state ? { chosen, inUse: principalInUse(s) } : null
}

// The row marked «Principal»: the one in use by the saved settings or, once another is picked in the form, that one.
// None when there is nothing to choose, or when the server is yet to say which one is the automatic.
export function principalMark(s: SettingsData | null | undefined, picked: string): string | null {
  const options = principalOptions(s)
  if (!s || options.length < 2) return null
  const id = picked === principalOf(s) ? s.principal_in_use : picked
  return options.find(o => o.id === id && !o.state)?.id ?? null
}

// «Automático (eMuwarez)»: what the form offers while none is chosen, saying which one that is now.
export const automaticPrincipal = (s: SettingsData | null | undefined): string => {
  // With one chosen, the automatic one isn't known here: it is the server's order that says it.
  const inUse = s?.principal_tracker ? null : principalInUse(s)
  return inUse ? t('Automático ({tracker})', { tracker: inUse }) : t('Automático')
}

// A key on one side only counts too: a paused tracker that is resumed is no longer in the form's signature.
const changedKeys = (base: Record<string, string>, actual: Record<string, string>) =>
  [...new Set([...Object.keys(base), ...Object.keys(actual)])].filter(k => actual[k] !== base[k])

// Cuántos campos difieren de lo cargado.
function contarCambios(base: Record<string, string>, actual: Record<string, string>): number {
  return changedKeys(base, actual).length
}

export function useConfigForm() {
  const [settings, setSettings] = useState<SettingsData | null>(null)
  const [loading, setLoading] = useState(true)
  // Si la carga falla no se guarda: el formulario tiene valores por defecto, no los ajustes reales.
  const [errorCarga, setErrorCarga] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)
  const [saving, setSaving] = useState(false)
  // True from a reload after a restore until the restored settings arrive: a save meanwhile would write the old copy.
  const [reloading, setReloading] = useState(false)
  const setMsg = useSettingsMessageAdapter()
  const { actualizar: actualizarPerfilEmu } = usePerfilEmu()

  // Form state
  // Grupos de subida: el primero es el que sale por defecto al subir.
  const [tags, setTags] = useState<string[]>([])
  const [nuevoTag, setNuevoTag] = useState('')
  // Los grupos cuyas subidas van como Personal release / anónimas.
  const [gruposPR, setGruposPR] = useState<string[]>([])
  const [gruposAnon, setGruposAnon] = useState<string[]>([])
  const [providerOrder, setProviderOrder] = useState<string[]>([])
  const [region, setRegion] = useState('')
  const [newKey, setNewKey] = useState('')
  // The trackers' keys, by id: like the rest they are not loaded; removing one is asked apart.
  const [trackerKeys, setTrackerKeys] = useState<Record<string, string>>({})
  const [clearTrackerKeys, setClearTrackerKeys] = useState<Record<string, boolean>>({})
  // The paused trackers' ids («Pausar»).
  const [pausedTrackers, setPausedTrackers] = useState<string[]>([])
  const [principalTracker, setPrincipalTracker] = useState('')
  const [emuUsername, setEmuUsername] = useState('')
  const [ignoreSpecials, setIgnoreSpecials] = useState(true)
  // El logo del contenido en la descripción: se sube por defecto.
  const [addLogo, setAddLogo] = useState(true)
  // Sin grupo de release en el archivo: se sube sin el tag de Ajustes (por defecto, con él).
  const [sinGrupo, setSinGrupo] = useState(false)
  // Requests: copies from other trackers' groups that forbid re-uploading are not «ready to upload». On by default.
  const [excludeGroups, setExcludeGroups] = useState(true)
  const [excludedGroups, setExcludedGroups] = useState('')
  // Capturas de un pack: solo del primer capítulo por defecto.
  const [capturasPorCapitulo, setCapturasPorCapitulo] = useState(false)
  // La descripción con la que empieza el Resumen de cada subida (BBCode).
  const [templateSignature, setTemplateSignature] = useState(false)
  const [plantillaDescripcion, setPlantillaDescripcion] = useState('')
  // Reordenar pistas: apagado por defecto, reescribe el contenedor entero.
  const [modoDePistas, setModoDePistas] = useState<ModoPistas>(MODO_PISTAS_POR_DEFECTO)
  // Copias por reflink de un archivo compartido: se hacen por defecto.
  const [sinCopiasReflink, setSinCopiasReflink] = useState(false)
  // Sincronizar una instancia en cuanto vuelve a responder: activado por defecto.
  const [sincronizarAlVolver, setSincronizarAlVolver] = useState(true)
  const [recentLimit, setRecentLimit] = useState(100)
  const [uiLanguage, setUiLanguage] = useState<Language>(language)
  const [uploadMaxConcurrent, setUploadMaxConcurrent] = useState(1)
  const [qbitUrl, setQbitUrl] = useState('')
  // Cómo abre el usuario la WebUI en su navegador (opcional): solo sirve para el enlace «Abrir en qBittorrent».
  const [qbitPublicUrl, setQbitPublicUrl] = useState('')
  const [qbitTag, setQbitTag] = useState('')
  const [qbitUser, setQbitUser] = useState('')
  const [qbitPass, setQbitPass] = useState('')
  const [quitarQbitPass, setQuitarQbitPass] = useState(false)
  // El proxy de qui es un secreto como la contraseña: no se carga, y quitarlo se pide aparte.
  const [qbitQui, setQbitQui] = useState('')
  const [quitarQui, setQuitarQui] = useState(false)
  // Image hosts
  const [imgEnabled, setImgEnabled] = useState<string[]>([])
  // Uploadrr sandboxing: folder(s) where THIS container reaches the media,
  // comma-separated. Empty means real uploads fail closed until it's set.
  const [libraryRoots, setLibraryRoots] = useState('')
  const [allowedRoots, setAllowedRoots] = useState('')
  // The group marks of each tracker with its own (null: the general ones; eMuwarez always uses those).
  const [marcasTrackers, setMarcasTrackers] = useState<Record<string, MarcasTracker>>({})

  // Unsaved-changes tracking: compare current form values to the loaded ones.
  const [baseline, setBaseline] = useState<Record<string, string> | null>(null)
  // Un grupo escrito sin pulsar «Añadir» también se guarda.
  const borrador = nuevoTag.trim()
  const tagsAGuardar = borrador && !tags.includes(borrador) ? [...tags, borrador] : tags
  // Solo los de grupos que siguen en la lista: quitar un grupo quita también sus marcas.
  const prAGuardar = marcadosEn(gruposPR, tags)
  const anonAGuardar = marcadosEn(gruposAnon, tags)
  const marcasAGuardar = Object.fromEntries(Object.entries(marcasTrackers).map(([id, m]) => [id, m && {
    personal_release: marcadosEn(m.personal_release, tags), anonimos: marcadosEn(m.anonimos, tags),
  }]))
  const currentSig = configSignature({
    tags: tagsAGuardar, gruposPR: prAGuardar, gruposAnon: anonAGuardar, providerOrder, region, emuUsername,
    ignoreSpecials, addLogo, sinGrupo, excludeGroups, excludedGroups, capturasPorCapitulo, templateSignature, plantillaDescripcion, modoDePistas, sinCopiasReflink, sincronizarAlVolver, recentLimit, uiLanguage, uploadMaxConcurrent, qbitUrl, qbitPublicUrl, qbitTag, qbitUser, imgEnabled, allowedRoots, libraryRoots, marcasTrackers: marcasAGuardar, pausedTrackers, principalTracker,
    newKey, trackerKeys, clearTrackerKeys, qbitPass, qbitQui, quitarQui, quitarQbitPass,
  })
  const cambios = baseline ? contarCambios(baseline, currentSig) : 0
  // The fields that differ, by their signature key: the overview marks the areas that hold them.
  const changedFields = baseline ? changedKeys(baseline, currentSig) : []
  // Validación en el sitio: un campo con una URL mal escrita lo dice al salir de él o al intentar guardar.
  const [tocados, setTocados] = useState<ReadonlySet<'qbitUrl' | 'qbitQui' | 'qbitPublicUrl'>>(new Set())
  const marcarTocado = (campo: 'qbitUrl' | 'qbitQui' | 'qbitPublicUrl') => setTocados(prev => (prev.has(campo) ? prev : new Set(prev).add(campo)))
  const errores = {
    qbitUrl: tocados.has('qbitUrl') && qbitUrl.trim() && !isValidHttpUrl(qbitUrl) ? ERROR_URL_QBIT : null,
    qbitPublicUrl: tocados.has('qbitPublicUrl') && qbitPublicUrl.trim() && !isValidPublicUrl(qbitPublicUrl) ? ERROR_URL_PUBLICA : null,
    qbitQui: tocados.has('qbitQui') && qbitQui.trim() && !isValidHttpUrl(qbitQui) ? ERROR_URL_QUI : null,
  }
  const dirty = cambios > 0
  useUnsavedGuard('config', dirty)

  useEffect(() => {
    let activo = true
    fetchSettings()
      .then(s => {
        if (!activo) return
        setSettings(s)
        setTags(s.upload_tags?.length ? s.upload_tags : [s.default_release_tag])
        setGruposPR(s.upload_tags_personal_release ?? [])
        setGruposAnon(s.upload_tags_anonimos ?? [])
        setProviderOrder(s.provider_priority_order)
        setRegion(s.tmdb_watch_region)
        setEmuUsername(s.emu_username ?? '')
        setIgnoreSpecials(s.series_ignore_specials ?? true)
        setAddLogo(s.emu_add_logo ?? true)
        setSinGrupo(s.upload_sin_grupo ?? false)
        setExcludeGroups(s.requests_exclude_groups ?? true)
        setExcludedGroups(s.requests_excluded_groups ?? '')
        setCapturasPorCapitulo(s.emu_per_episode_screens ?? false)
        setTemplateSignature(s.template_personal_signature ?? false)
        setPlantillaDescripcion(s.descripcion_plantilla ?? '')
        setModoDePistas(normalizarModo(s.remux_track_mode))
        setSinCopiasReflink(s.remux_no_reflink_copies ?? false)
        setSincronizarAlVolver(s.sincronizar_al_volver_instancia ?? true)
        setRecentLimit(s.recent_activity_limit ?? 100)
        setUiLanguage(asLanguage(s.ui_language) ?? 'es')
        setUploadMaxConcurrent(s.upload_max_concurrent ?? 1)
        setQbitUrl(s.qbit_url ?? '')
        setQbitPublicUrl(s.qbit_public_url ?? '')
        setQbitTag(s.qbit_tag ?? '')
        setQbitUser(s.qbit_username ?? '')
        setImgEnabled(s.image_hosts_enabled ?? [])
        setAllowedRoots((s.uploadrr_allowed_roots ?? []).join(', '))
        setLibraryRoots((s.library_additional_roots ?? []).join('\n'))
        setPausedTrackers(s.paused_trackers ?? [])
        setPrincipalTracker(principalOf(s))
        setMarcasTrackers(marcasTrackersDe(s, s.upload_tags?.length ? s.upload_tags : [s.default_release_tag]))
        setBaseline(configSignature({
          tags: s.upload_tags?.length ? s.upload_tags : [s.default_release_tag],
          gruposPR: marcasDe(s, 'pr'), gruposAnon: marcasDe(s, 'anon'), providerOrder: s.provider_priority_order,
          region: s.tmdb_watch_region,
          emuUsername: s.emu_username ?? '',
          ignoreSpecials: s.series_ignore_specials ?? true, addLogo: s.emu_add_logo ?? true, sinGrupo: s.upload_sin_grupo ?? false, excludeGroups: s.requests_exclude_groups ?? true, excludedGroups: s.requests_excluded_groups ?? '', capturasPorCapitulo: s.emu_per_episode_screens ?? false, templateSignature: s.template_personal_signature ?? false, plantillaDescripcion: s.descripcion_plantilla ?? '', modoDePistas: normalizarModo(s.remux_track_mode), sinCopiasReflink: s.remux_no_reflink_copies ?? false, sincronizarAlVolver: s.sincronizar_al_volver_instancia ?? true,
          recentLimit: s.recent_activity_limit ?? 100,
          uiLanguage: asLanguage(s.ui_language) ?? 'es',
          uploadMaxConcurrent: s.upload_max_concurrent ?? 1,
          qbitUrl: s.qbit_url ?? '', qbitPublicUrl: s.qbit_public_url ?? '', qbitTag: s.qbit_tag ?? '', qbitUser: s.qbit_username ?? '',
          imgEnabled: s.image_hosts_enabled ?? [],
          allowedRoots: (s.uploadrr_allowed_roots ?? []).join(', '),
          libraryRoots: (s.library_additional_roots ?? []).join('\n'),
          marcasTrackers: marcasTrackersDe(s, s.upload_tags?.length ? s.upload_tags : [s.default_release_tag]),
          pausedTrackers: s.paused_trackers ?? [], principalTracker: principalOf(s),
        }))
      })
      .catch((e: unknown) => {
        if (!activo) return
        // Una carga anterior buena no se queda: Guardar enviaría valores que ya no son los del servidor.
        setSettings(null)
        setErrorCarga((e instanceof Error ? e.message : String(e)) || t('error desconocido'))
      })
      .finally(() => { if (activo) { setLoading(false); setReloading(false) } })
    // Una lectura que llega tarde no pisa a la más reciente.
    return () => { activo = false }
  }, [intento])

  // Vuelve a lo guardado: se lee otra vez, sin pasar por la pantalla de carga para no desmontar el formulario.
  function descartar() {
    setTocados(new Set())
    setNuevoTag('')
    setNewKey('')
    setTrackerKeys({})
    setClearTrackerKeys({})
    setQbitPass('')
    setQuitarQbitPass(false)
    setQbitQui('')
    setQuitarQui(false)
    setIntento(n => n + 1)
  }

  function reintentar() {
    setErrorCarga(null)
    setLoading(true)
    setIntento(n => n + 1)
  }

  /** After a restore: read the settings again and refuse to save until they arrive. */
  function reloadAfterRestore() {
    setReloading(true)
    if (errorCarga) reintentar()
    else descartar()
  }

  /** Checks the form before a save: false (with the error shown and focused) if a field is wrong. The page's one
   *  «Guardar» asks this before saving anything else, so a wrong field saves nothing at all. */
  function validate(): boolean {
    const urlMala = qbitUrl.trim() && !isValidHttpUrl(qbitUrl)
    const publicaMala = qbitPublicUrl.trim() && !isValidPublicUrl(qbitPublicUrl)
    const quiMala = qbitQui.trim() && !isValidHttpUrl(qbitQui)
    if (!urlMala && !publicaMala && !quiMala) return true
    setTocados(new Set(['qbitUrl', 'qbitPublicUrl', 'qbitQui']))
    setMsg({ ok: false, text: urlMala ? ERROR_URL_QBIT : publicaMala ? ERROR_URL_PUBLICA : ERROR_URL_QUI })
    enfocarPrimerError('.aj-config')
    return false
  }

  /** Saves the form. `notificationsSaved`: the page's «Guardar» already saved the notifications just before, so the
   *  message speaks for both and a failure here doesn't hide that they were saved. */
  async function handleSave({ notificationsSaved = false }: { notificationsSaved?: boolean } = {}) {
    if (!settings || reloading || !validate()) return
    setSaving(true)
    setMsg(null)
    try {
      const enviado = borrador
      const payload: Parameters<typeof updateSettings>[0] = {
        default_release_tag: tags[0],
        upload_tags: tagsAGuardar,
        upload_tags_personal_release: prAGuardar,
        upload_tags_anonimos: anonAGuardar,
        provider_priority_order: providerOrder,
        tmdb_watch_region: region.trim(),
        // No longer a user-facing toggle — always on.
        tmdb_localize_series_titles: true,
        emu_username: emuUsername.trim(),
        series_ignore_specials: ignoreSpecials,
        emu_add_logo: addLogo,
        upload_sin_grupo: sinGrupo,
        requests_exclude_groups: excludeGroups,
        requests_excluded_groups: excludedGroups.trim(),
        emu_per_episode_screens: capturasPorCapitulo,
        descripcion_plantilla: plantillaDescripcion,
        template_personal_signature: templateSignature,
        remux_track_mode: modoDePistas,
        remux_no_reflink_copies: sinCopiasReflink,
        sincronizar_al_volver_instancia: sincronizarAlVolver,
        recent_activity_limit: recentLimit,
        ui_language: uiLanguage,
        upload_max_concurrent: uploadMaxConcurrent,
        qbit_url: qbitUrl.trim(),
        qbit_public_url: qbitPublicUrl.trim(),
        qbit_tag: qbitTag.trim(),
        qbit_username: qbitUser.trim(),
        image_hosts_enabled: imgEnabled,
        marcas_por_tracker: marcasAGuardar,
      }
      // Saving an unrelated field must not restore a folder removed in another tab.
      if (changedFields.includes('libraryRoots')) {
        payload.library_additional_roots = libraryRoots.split('\n').map(r => r.trim()).filter(Boolean)
      }
      if (changedFields.includes('allowedRoots')) payload.uploadrr_allowed_roots = allowedRoots
      // Only the switches changed here: a tab opened before another one's pause must not resume that tracker.
      const switched = changedFields.filter(k => k.startsWith('pausedTracker:')).map(k => k.slice('pausedTracker:'.length))
      if (switched.length) payload.tracker_paused = Object.fromEntries(switched.map(id => [id, pausedTrackers.includes(id)]))
      const newPrincipal = changedFields.includes('principalTracker')
      if (newPrincipal) payload.principal_tracker = principalTracker
      if (newKey.trim()) payload.tmdb_api_key = newKey.trim()
      const keys: Record<string, string> = Object.fromEntries(Object.entries(trackerKeys).map(([id, k]) => [id, k.trim()]).filter(([, k]) => k))
      const { emu: emuKey, ...otherKeys } = keys
      if (emuKey) payload.emu_api_key = emuKey
      if (Object.keys(otherKeys).length) payload.tracker_api_keys = otherKeys
      const quitar: string[] = []
      if (qbitPass.trim()) payload.qbit_password = qbitPass.trim()
      else if (quitarQbitPass) quitar.push('qbit_password')
      for (const [id, q] of Object.entries(clearTrackerKeys)) if (q && !keys[id]) quitar.push(`${id}_api_key`)
      if (quitar.length) payload.clear = quitar
      if (quitarQui) payload.qbit_qui_proxy_clear = true
      else if (qbitQui.trim()) payload.qbit_qui_proxy_url = qbitQui.trim()
      // Las API keys de imágenes ya NO viajan aquí: cada una se guarda desde
      // su propia tarjeta, en el momento, sin depender del Guardar global.
      const updated = await updateSettings(payload)
      // Con otra clave (o sin la de otro tracker, or with one paused or resumed), el servidor descarta el perfil guardado y lo pide ya: el
      // Panel no espera a la hora.
      if (payload.emu_api_key || payload.tracker_api_keys || quitar.some(k => k.endsWith('_api_key'))
        || switched.length || newPrincipal) {
        actualizarPerfilEmu().catch(() => { /* lo intenta la próxima lectura */ })
      }
      setSettings(updated)
      setTags(updated.upload_tags?.length ? updated.upload_tags : [updated.default_release_tag])
      setGruposPR(updated.upload_tags_personal_release ?? [])
      setGruposAnon(updated.upload_tags_anonimos ?? [])
      // Solo el borrador que se envió: lo escrito mientras guardaba se queda.
      setNuevoTag(n => (n.trim() === enviado ? '' : n))
      setProviderOrder(updated.provider_priority_order)
      setRegion(updated.tmdb_watch_region)
      setEmuUsername(updated.emu_username ?? '')
      setIgnoreSpecials(updated.series_ignore_specials ?? true)
      // Every saved field comes back as the server stored it (it trims texts, such as the template's trailing
      // newline): the form takes it, or it would stay one change apart from the new baseline for ever. Only where the
      // field still holds what was sent: an edit made while saving stays, and stays a pending change.
      const adopt = <T,>(sent: T, saved: T) => (now: T) => (now === sent ? saved : now)
      setAddLogo(adopt(addLogo, updated.emu_add_logo ?? true))
      setSinGrupo(adopt(sinGrupo, updated.upload_sin_grupo ?? false))
      setExcludeGroups(adopt(excludeGroups, updated.requests_exclude_groups ?? true))
      setCapturasPorCapitulo(adopt(capturasPorCapitulo, updated.emu_per_episode_screens ?? false))
      setTemplateSignature(adopt(templateSignature, updated.template_personal_signature ?? false))
      setPlantillaDescripcion(adopt(plantillaDescripcion, updated.descripcion_plantilla ?? ''))
      setModoDePistas(adopt(modoDePistas, normalizarModo(updated.remux_track_mode)))
      setSinCopiasReflink(adopt(sinCopiasReflink, updated.remux_no_reflink_copies ?? false))
      setSincronizarAlVolver(adopt(sincronizarAlVolver, updated.sincronizar_al_volver_instancia ?? true))
      setRecentLimit(updated.recent_activity_limit ?? 100)
      setUiLanguage(asLanguage(updated.ui_language) ?? 'es')
      setUploadMaxConcurrent(updated.upload_max_concurrent ?? 1)
      setQbitUrl(updated.qbit_url ?? '')
      setQbitPublicUrl(updated.qbit_public_url ?? '')
      setQbitTag(updated.qbit_tag ?? '')
      setQbitUser(updated.qbit_username ?? '')
      setQbitPass('')
      setQuitarQbitPass(false)
      setQbitQui('')
      setQuitarQui(false)
      setImgEnabled(updated.image_hosts_enabled ?? [])
      setNewKey('')
      setTrackerKeys({})
      setClearTrackerKeys({})
      setAllowedRoots(now => now === allowedRoots ? (updated.uploadrr_allowed_roots ?? []).join(', ') : now)
      setLibraryRoots(now => now === libraryRoots ? (updated.library_additional_roots ?? []).join('\n') : now)
      // An emptied list comes back as the default one; an edit made while saving stays.
      setExcludedGroups(now => (now.trim() === excludedGroups.trim() ? updated.requests_excluded_groups ?? '' : now))
      setPausedTrackers(adopt(pausedTrackers, updated.paused_trackers ?? []))
      setPrincipalTracker(adopt(principalTracker, principalOf(updated)))
      setMarcasTrackers(marcasTrackersDe(updated, updated.upload_tags?.length ? updated.upload_tags : [updated.default_release_tag]))
      setBaseline(configSignature({
        tags: updated.upload_tags?.length ? updated.upload_tags : [updated.default_release_tag],
        gruposPR: marcasDe(updated, 'pr'), gruposAnon: marcasDe(updated, 'anon'), providerOrder: updated.provider_priority_order,
        region: updated.tmdb_watch_region,
        emuUsername: updated.emu_username ?? '',
        ignoreSpecials: updated.series_ignore_specials ?? true, addLogo: updated.emu_add_logo ?? true, sinGrupo: updated.upload_sin_grupo ?? false, excludeGroups: updated.requests_exclude_groups ?? true, excludedGroups: updated.requests_excluded_groups ?? '', capturasPorCapitulo: updated.emu_per_episode_screens ?? false, templateSignature: updated.template_personal_signature ?? false, plantillaDescripcion: updated.descripcion_plantilla ?? '', modoDePistas: normalizarModo(updated.remux_track_mode), sinCopiasReflink: updated.remux_no_reflink_copies ?? false, sincronizarAlVolver: updated.sincronizar_al_volver_instancia ?? true,
        recentLimit: updated.recent_activity_limit ?? 100,
        uiLanguage: asLanguage(updated.ui_language) ?? 'es',
        uploadMaxConcurrent: updated.upload_max_concurrent ?? 1,
        qbitUrl: updated.qbit_url ?? '', qbitPublicUrl: updated.qbit_public_url ?? '', qbitTag: updated.qbit_tag ?? '', qbitUser: updated.qbit_username ?? '',
        imgEnabled: updated.image_hosts_enabled ?? [],
        allowedRoots: (updated.uploadrr_allowed_roots ?? []).join(', '),
        libraryRoots: (updated.library_additional_roots ?? []).join('\n'),
        marcasTrackers: marcasTrackersDe(updated, updated.upload_tags?.length ? updated.upload_tags : [updated.default_release_tag]),
        pausedTrackers: updated.paused_trackers ?? [], principalTracker: principalOf(updated),
      }))
      // A new language needs a reload: module-level texts were built in the old one.
      if (adoptLanguage(updated.ui_language)) window.location.reload()
      setMsg({ ok: true, text: notificationsSaved ? t('✓ Configuración y notificaciones guardadas') : t('✓ Configuración guardada') })
    } catch (e: unknown) {
      const error = e instanceof Error ? e.message : String(e)
      setMsg({
        ok: false,
        text: notificationsSaved ? t('✗ Las notificaciones se han guardado, la configuración no: {error}', { error }) : `✗ ${error}`,
      })
    } finally {
      setSaving(false)
    }
  }
  return {
    settings, setSettings, loading, errorCarga, reintentar, descartar, reloadAfterRestore, reloading, saving, validate, handleSave, cambios, changedFields, errores, marcarTocado,
    tags, setTags, nuevoTag, setNuevoTag, borrador, gruposPR, setGruposPR, gruposAnon, setGruposAnon,
    providerOrder, setProviderOrder, region, setRegion,
    newKey, setNewKey, emuUsername, setEmuUsername,
    trackerKeys, setTrackerKeys, clearTrackerKeys, setClearTrackerKeys, pausedTrackers, setPausedTrackers, principalTracker, setPrincipalTracker,
    ignoreSpecials, setIgnoreSpecials, addLogo, setAddLogo, sinGrupo, setSinGrupo,
    excludeGroups, setExcludeGroups, excludedGroups, setExcludedGroups,
    capturasPorCapitulo, setCapturasPorCapitulo, plantillaDescripcion, setPlantillaDescripcion, templateSignature, setTemplateSignature, modoDePistas, setModoDePistas,
    sinCopiasReflink, setSinCopiasReflink, sincronizarAlVolver, setSincronizarAlVolver, recentLimit, setRecentLimit,
    uiLanguage, setUiLanguage, uploadMaxConcurrent, setUploadMaxConcurrent,
    qbitUrl, setQbitUrl, qbitPublicUrl, setQbitPublicUrl, qbitTag, setQbitTag, qbitUser, setQbitUser, qbitPass, setQbitPass,
    quitarQbitPass, setQuitarQbitPass, qbitQui, setQbitQui, quitarQui, setQuitarQui,
    imgEnabled, setImgEnabled, allowedRoots, setAllowedRoots, libraryRoots, setLibraryRoots,
    marcasTrackers, setMarcasTrackers,
  }
}

export type ConfigForm = ReturnType<typeof useConfigForm>
