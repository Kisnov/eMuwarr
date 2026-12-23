"""Pydantic request/response schemas for the web API."""
from __future__ import annotations

import re
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

from ..i18n import N_, t
from ..integrations.qbittorrent import puerto_valido
from ..services.trackers import TRACKERS, TrackerValidation
from ..services.batches import MAX_BATCH_ITEMS, MAX_RUN_ITEMS, BATCH_ID_PATTERN


# ---------------------------------------------------------------------------
# Health / Runtime
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    database: str
    initialized: bool


class DiagnosticCheck(BaseModel):
    name: str
    status: str
    message: str
    details: dict = {}


class RuntimeDiagnosticsResponse(BaseModel):
    ok: bool
    checks: list[DiagnosticCheck]
    warnings: list[str]
    errors: list[str]


# ---------------------------------------------------------------------------
# Setup status
# ---------------------------------------------------------------------------

class SetupStatusResponse(BaseModel):
    initialized: bool
    admin_configured: bool
    tmdb_configured: bool
    emu_configured: bool
    radarr_instances: int
    sonarr_instances: int
    next_step: Optional[str] = None
    # Public so the login and setup screens already use it.
    language: str = "es"


# ---------------------------------------------------------------------------
# Auth requests / responses
# ---------------------------------------------------------------------------

class CreateAdminRequest(BaseModel):
    username: str
    password: str

    @field_validator("username")
    @classmethod
    def username_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(t("El nombre de usuario no puede estar vacío"))
        if len(v) < 3:
            raise ValueError(t("El nombre de usuario debe tener al menos 3 caracteres"))
        return v

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        from .security import validate_password_strength
        err = validate_password_strength(v)
        if err:
            raise ValueError(err)
        return v


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    token: str
    username: str
    role: str
    message: str = "Sesión iniciada correctamente"


class CurrentUserResponse(BaseModel):
    id: int
    username: str
    role: str
    created_at: str
    last_login_at: Optional[str] = None


class LogoutResponse(BaseModel):
    message: str = "Sesión cerrada correctamente"


class SessionInfo(BaseModel):
    id: int
    current: bool
    created_at: str
    last_used_at: str
    user_agent: Optional[str] = None
    ip_address: Optional[str] = None


class SessionsResponse(BaseModel):
    sessions: list[SessionInfo]
    inactive_days: int


class CloseOtherSessionsResponse(BaseModel):
    closed: int


class ChangeCredentialsRequest(BaseModel):
    current_password: str
    new_username: Optional[str] = None
    new_password: Optional[str] = None

    @field_validator("new_username")
    @classmethod
    def username_valid(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            return None
        if len(v) < 3:
            raise ValueError(t("El nombre de usuario debe tener al menos 3 caracteres"))
        return v

    @field_validator("new_password")
    @classmethod
    def password_valid(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        from .security import validate_password_strength
        err = validate_password_strength(v)
        if err:
            raise ValueError(err)
        return v


class ChangeCredentialsResponse(BaseModel):
    username: str
    message: str = "Credenciales actualizadas correctamente"


# ---------------------------------------------------------------------------
# System stats (sidebar gauges)
# ---------------------------------------------------------------------------

class GpuStatsResponse(BaseModel):
    name: str
    percent: float
    vram_used_gb: float
    vram_total_gb: float
    vram_percent: float


class SystemStatsResponse(BaseModel):
    cpu_percent: float
    cpu_name: str
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    disk_path: str
    disk_used_gb: float
    disk_total_gb: float
    disk_percent: float
    net_down_bps: float
    net_up_bps: float
    gpu: Optional[GpuStatsResponse] = None


class UploadConcurrencyEstimateResponse(BaseModel):
    recommended: int
    ram_limited_to: int
    cpu_limited_to: int
    available_ram_gb: float
    cpu_cores: float
    assumed_ram_gb_per_slot: float
    assumed_cpu_cores_per_slot: float


# ---------------------------------------------------------------------------
# Setup POST requests
# ---------------------------------------------------------------------------

class SetupTmdbRequest(BaseModel):
    api_key: str
    region: Optional[str] = "ES"
    # Replace Sonarr/TVDB series titles (often English) with TMDb localized ones.
    localize_series_titles: Optional[bool] = True

    @field_validator("api_key")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError(t("La API key de TMDb no puede estar vacía"))
        return v.strip()


class SetupQbitRequest(BaseModel):
    # El puerto va dentro de la url (http://host:8080), ya no es campo aparte.
    url: str
    username: Optional[str] = ""
    password: Optional[str] = ""
    # Etiqueta que qBittorrent pone al torrent para distinguir tus subidas.
    tag: Optional[str] = ""

    @field_validator("url")
    @classmethod
    def valid_url(cls, v: str) -> str:
        v = (v or "").strip()
        # Empty = skip qBittorrent setup; otherwise it must be a real http(s) URL.
        if v and not re.match(r"^https?://[^\s/]+", v):
            raise ValueError(t("La URL de qBittorrent debe empezar por http:// o https:// e incluir un host válido"))
        return v


class SetupImghostsRequest(BaseModel):
    # None: el paso se salta y se queda la lista que hay (en una instalación nueva, Pixhost).
    enabled: Optional[list[str]] = None
    keys: dict = {}  # {host_id: api_key}


class SetupEmuRequest(BaseModel):
    api_key: str

    @field_validator("api_key")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError(t("La API key de eMuwarez no puede estar vacía"))
        return v.strip()


class SetupInstanceRequest(BaseModel):
    type: str
    name: str
    url: str
    api_key: str
    is_4k: bool = False
    is_anime: bool = False

    @field_validator("type")
    @classmethod
    def valid_type(cls, v: str) -> str:
        if v not in ("radarr", "sonarr"):
            raise ValueError(t("El tipo debe ser 'radarr' o 'sonarr'"))
        return v

    @field_validator("url")
    @classmethod
    def url_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(t("La URL no puede estar vacía"))
        if not re.match(r"^https?://[^\s/]+", v):
            raise ValueError(t("La URL debe empezar por http:// o https:// e incluir un host válido"))
        return v

    @field_validator("api_key")
    @classmethod
    def api_key_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError(t("La API key no puede estar vacía"))
        return v.strip()


# ---------------------------------------------------------------------------
# Settings / secrets
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Instance response
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Instances
# ---------------------------------------------------------------------------

class InstanceLastSync(BaseModel):
    """How the instance's last library sync ended: `error` set means it failed, or with `partial` was read in part.
    `held`: titles it no longer lists (videos a manual folder can't see), kept until the user confirms their removal.
    `held_set`: which videos those are (a manual folder's only); the confirmation sends it back (`accepted_set`)."""
    at: str
    imported: int = 0
    missing: int = 0
    error: Optional[str] = None
    partial: bool = False
    held: int = 0
    held_set: Optional[str] = None


class BackgroundRun(BaseModel):
    """Work that outlives its request (services/background_runs.py). `result` is what the endpoint used to answer when
    it waited for it; `error`, why it didn't get that far."""
    id: str
    running: bool
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    finished_at: Optional[str] = None  # UTC, ISO


class RunStartedResponse(BaseModel):
    ok: bool = True
    status: str = "started"
    run: BackgroundRun


class InstanceSafeResponse(BaseModel):
    id: int
    type: str
    name: str
    url: str
    api_key_masked: str
    enabled: bool
    is_4k: bool = False
    is_anime: bool = False
    last_test_status: Optional[str] = None
    last_test_at: Optional[str] = None
    created_at: str
    updated_at: Optional[str] = None
    warning: Optional[str] = None  # solo al editar: lo que se ha guardado y conviene mirar
    # Only in the list: the titles it brings to the library, and how its last library sync ended.
    item_count: Optional[int] = None
    last_sync: Optional[InstanceLastSync] = None
    # Only in the list: its last sync started from Instancias (`result`: a SyncResponse).
    sync_run: Optional[BackgroundRun] = None


class IntakeRules(BaseModel):
    """A manual folder's intake rules (services/intake_folder.py)."""
    enabled: bool = False
    trackers: list[str] = Field(default_factory=list, max_length=20)
    tag: str = Field("", max_length=64)
    anonymous: bool = False
    auto_upload: bool = False


class IntakeTracker(BaseModel):
    id: str
    name: str


class IntakeRulesResponse(IntakeRules):
    # The trackers to choose from: the ones it can upload to now (with their key and checked ids) and any chosen before
    # that it no longer can (its key was removed), so it can be unticked.
    available_trackers: list[IntakeTracker] = Field(default_factory=list)


class InstanceTestResponse(BaseModel):
    ok: bool
    instance_id: Optional[int] = None
    instance_name: Optional[str] = None
    version: Optional[str] = None
    username: Optional[str] = None
    error: Optional[str] = None
    message: Optional[str] = None  # carpeta manual: cuántos vídeos tiene
    warning: Optional[str] = None  # carpeta manual: lo que conviene mirar (no se puede escribir, fuera de las rutas)


_VALID_INSTANCE_TYPES = ("radarr", "sonarr", "carpeta")
_RE_URL_ARR = r"^https?://[^\s/]+"
_ERROR_URL_ARR = N_("La URL debe empezar por http:// o https:// e incluir un host válido")


class AddInstanceRequest(BaseModel):
    type: str
    name: str
    url: str
    api_key: str
    is_4k: bool = False
    is_anime: bool = False

    @field_validator("type")
    @classmethod
    def valid_type(cls, v: str) -> str:
        if v not in _VALID_INSTANCE_TYPES:
            raise ValueError(t("El tipo debe ser uno de: {tipos}", tipos=", ".join(_VALID_INSTANCE_TYPES)))
        return v

    @field_validator("name")
    @classmethod
    def valid_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(t("El nombre no puede estar vacío"))
        if len(v) > 15:
            raise ValueError(t("El nombre no puede superar los 15 caracteres"))
        return v

    @field_validator("url")
    @classmethod
    def url_not_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError(t("La URL no puede estar vacía"))
        return v

    @field_validator("api_key")
    @classmethod
    def api_key_strip(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def target_by_kind(self) -> "AddInstanceRequest":
        # Una carpeta manual no tiene URL ni clave: `url` es su ruta.
        if self.type == "carpeta":
            if not self.url.startswith("/"):
                raise ValueError(t("La ruta de la carpeta debe ser absoluta (empieza por /)"))
            return self
        if not re.match(_RE_URL_ARR, self.url):
            raise ValueError(t(_ERROR_URL_ARR))
        if not self.api_key:
            raise ValueError(t("La API key no puede estar vacía"))
        return self


class UpdateInstanceRequest(BaseModel):
    """Phase 11B — partial update; only provided fields are changed.
    Mirrors services/instances.py::update_instance's signature."""
    name: Optional[str] = None
    url: Optional[str] = None
    api_key: Optional[str] = None
    enabled: Optional[bool] = None
    is_4k: Optional[bool] = None
    is_anime: Optional[bool] = None

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError(t("El nombre no puede estar vacío"))
        return v

    @field_validator("url")
    @classmethod
    def url_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError(t("La URL no puede estar vacía"))
        # La ruta de una carpeta manual también; qué vale para cada tipo lo mira services/instances.update_instance.
        if not (re.match(_RE_URL_ARR, v) or v.startswith("/")):
            raise ValueError(t(_ERROR_URL_ARR))
        return v

    @field_validator("api_key")
    @classmethod
    def api_key_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not v.strip():
            raise ValueError(t("La API key no puede estar vacía"))
        return v


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

class SyncRequest(BaseModel):
    include_episodes: bool = True


class SyncResponse(BaseModel):
    ok: bool = True
    imported: int = 0
    missing: int = 0
    instances: int = 0
    errors: list[str] = []
    message: str = ""


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

class DownInstance(BaseModel):
    id: int
    nombre: str
    tipo: str
    ultima_sincronizacion: Optional[str] = None  # la última vez que la sincronización vio algo de ella
    checked_at: Optional[str] = None  # when the watch saw it fail (UTC ISO)


class LowSpace(BaseModel):
    path: str
    free_bytes: int


class DashboardSummaryResponse(BaseModel):
    library_total: int = 0
    available: int = 0
    missing: int = 0
    uploading: int = 0
    completed: int = 0
    unique_content: int = 0
    unique_movies: int = 0
    unique_seasons: int = 0
    unique_episodes: int = 0
    radarr_items: int = 0
    sonarr_items: int = 0
    last_sync_at: Optional[str] = None
    # Cuándo toca la próxima sincronización programada de la biblioteca (None si la tarea está apagada).
    next_sync_at: Optional[str] = None
    # Las instancias activas que la vigilancia no vio responder en su última mirada.
    instancias_caidas: list[DownInstance] = []
    # Por qué falló la última prueba de TMDb (una por hora); None si respondió.
    tmdb_error: Optional[str] = None
    # The disk of the database and the configuration when it is about to fill up, else None.
    config_low_space: Optional[LowSpace] = None
    # Phase 5B — EMU request stats (optional, default 0 if not yet synced)
    requests_total: int = 0
    requests_compatible: int = 0
    requests_partial: int = 0
    requests_filled: int = 0
    requests_mine: int = 0
    # eMuwarez doesn't expose whether a claim belongs to you specifically —
    # this is every request currently Reclamado on the tracker, not just yours.
    requests_reclaimed: int = 0
    requests_last_sync_at: Optional[str] = None
    # Phase 6D — Upload job counts
    uploads_ready: int = 0
    uploads_running: int = 0
    uploads_completed: int = 0
    uploads_failed: int = 0
    last_upload_at: Optional[str] = None
    # Phase 8A — ARR health and filesystem diagnostics
    arr_health_ok: int = 0
    arr_health_warning: int = 0
    arr_health_error: int = 0
    files_verified: int = 0
    files_missing_on_disk: int = 0
    items_ready_for_nomenclature: int = 0
    items_ready_for_upload: int = 0
    items_waiting_download: int = 0
    items_need_arr_review: int = 0
    # Phase 8B — request readiness counts
    requests_ready_to_upload: int = 0
    requests_need_nomenclature: int = 0
    requests_waiting_download: int = 0
    requests_blocked: int = 0


class DashboardActivityItem(BaseModel):
    id: int
    name: str
    status: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    summary: Optional[str] = None


class DashboardActivityResponse(BaseModel):
    items: list[DashboardActivityItem] = []


class DashboardRecommendationItem(BaseModel):
    id: int
    rec_group: int  # 1 = compatible request, 2 = unique/upload, 3 = missing/request, 4 = mejora posible
    item_type: str
    title: Optional[str] = None
    content_name: str
    year: Optional[int] = None
    poster_url: Optional[str] = None
    local_status: Optional[str] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    size_bytes: Optional[int] = None
    resolution: Optional[str] = None
    source: Optional[str] = None
    instance_type: Optional[str] = None
    instance_id: Optional[int] = None
    # tmdb_id: needed for the Origen column's Radarr deep link (buildDeepLink()
    # requires it for radarr, title_slug for sonarr) — was missing here even
    # though the underlying query already selects it, so only Sonarr rows in
    # Recomendaciones ever got a clickable Origen (Radarr rows had nothing to
    # build the link from and silently fell back to plain, non-clickable text).
    tmdb_id: Optional[str] = None
    title_slug: Optional[str] = None
    missing_count: Optional[int] = None
    rec_request_id: Optional[int] = None
    # El id del tracker de esa petición (services/trackers.py): al que el asistente propone subir.
    rec_request_tracker: Optional[str] = None
    rec_request_tracker_name: Optional[str] = None
    # La recompensa (points) de la petición del grupo 1; None en los grupos 2 y 3 o si eMuwarez no la dice.
    rec_points: Optional[int] = None
    # Solo grupo 1: la fila de la biblioteca a la que se refiere la petición (la temporada o el capítulo, no la
    # serie que cruzó el emparejador) y sus flags de castellano; resolution/source ya son los de esa fila.
    library_target_id: Optional[int] = None
    has_spanish_audio: Optional[int] = None
    has_spanish_subs: Optional[int] = None
    # La copia que se subiría: su grupo de release (None si no se sabe o si la temporada mezcla varios) y sus idiomas
    # de audio y subtítulos como códigos de eMuwarez, con ESP primero.
    release_group: Optional[str] = None
    # Every group of the copy: a season's lists those of its available episodes (several when they differ).
    release_groups: list[str] = []
    audio_languages: list[str] = []
    subtitle_languages: list[str] = []
    # Solo grupo 4: lo que tu copia aporta frente a lo que ya hay en eMuwarez, [{dim, detail}] (resolucion, source,
    # codec, idioma).
    rec_aportes: list[dict] = []


class DashboardRecommendationsResponse(BaseModel):
    items: list[DashboardRecommendationItem] = []
    # Rows of groups 2, 3 and 4 before `limit` cut them, by group ("2", "3", "4").
    group_totals: dict[str, int] = {}


class EmuProfileResponse(BaseModel):
    """Tu cuenta de eMuwarez: los campos de /api/user de UNIT3D tal cual (subido, ratio... ya vienen formateados). En
    `otros`, la de cada otro tracker con clave."""
    configured: bool = False
    tracker: str = "emu"
    nombre: str = "eMuwarez"
    url: Optional[str] = None
    username: Optional[str] = None
    group: Optional[str] = None
    uploaded: Optional[str] = None
    downloaded: Optional[str] = None
    ratio: Optional[str] = None
    buffer: Optional[str] = None
    seeding: Optional[int] = None
    leeching: Optional[int] = None
    seedbonus: Optional[float] = None
    hit_and_runs: Optional[int] = None
    updated_at: Optional[str] = None
    error: Optional[str] = None
    otros: list["EmuProfileResponse"] = []


class AccountPointResponse(BaseModel):
    """La instantánea de un día de tu cuenta de eMuwarez; lo que no se pudo leer ese día va a None."""
    dia: str
    ratio: Optional[float] = None
    subido_bytes: Optional[int] = None
    bajado_bytes: Optional[int] = None
    bonus: Optional[float] = None
    buffer_bytes: Optional[int] = None
    seeding: Optional[int] = None
    leeching: Optional[int] = None
    hit_and_runs: Optional[int] = None
    grupo: Optional[str] = None


class AccountRatesResponse(BaseModel):
    """Lo que crece tu cuenta, de las instantáneas de los últimos `dias` días; None si aún no hay con qué calcularlo."""
    dias: int
    subido_dia: Optional[int] = None
    bajado_dia: Optional[int] = None
    bonus_hora: Optional[float] = None


class AccountGoal(BaseModel):
    """Un objetivo de tu cuenta. `valor` en TB para el subido, en meses para la antigüedad y en su cifra el resto."""
    tipo: Literal["subido", "ratio", "bonus", "seeding", "antiguedad"]
    valor: float = Field(strict=True, gt=0, le=1e9)   # strict: `true` no cuela como 1.0


class AccountGoals(BaseModel):
    """Tu fecha de alta en eMuwarez (YYYY-MM-DD; la API no la da) y tus objetivos, uno por tipo como mucho."""
    fecha_alta: Optional[str] = None
    objetivos: list[AccountGoal] = Field(default_factory=list)

    @field_validator("fecha_alta")
    @classmethod
    def _date(cls, v: Optional[str]) -> Optional[str]:
        if not v:
            return None
        from datetime import date
        try:
            dia = date.fromisoformat(v)
        except ValueError:
            dia = None
        # fromisoformat también acepta «2021-W01-1»: solo vale la forma YYYY-MM-DD.
        if dia is None or dia.isoformat() != v:
            raise ValueError(t("La fecha de alta debe ser YYYY-MM-DD"))
        if dia > date.today():
            raise ValueError(t("La fecha de alta no puede ser futura"))
        return dia.isoformat()

    @field_validator("objetivos")
    @classmethod
    def _one_per_kind(cls, v: list[AccountGoal]) -> list[AccountGoal]:
        if len({o.tipo for o in v}) != len(v):
            raise ValueError(t("Solo un objetivo de cada tipo"))
        return v


class MyTorrentResponse(BaseModel):
    """Una de tus subidas en eMuwarez, en la última lectura."""
    torrent_id: int
    nombre: str
    tamano: Optional[int] = None
    subido_at: Optional[str] = None
    seeders: Optional[int] = None
    leechers: Optional[int] = None
    completados: Optional[int] = None
    completados_semana: Optional[int] = None
    freeleech: Optional[str] = None
    doble_subida: bool = False


class MyTorrentsTotalsResponse(BaseModel):
    subidas: int
    seeders: int
    leechers: int
    completados: int
    completados_semana: Optional[int] = None
    sin_seeders: int


class MyTorrentsResponse(BaseModel):
    """Tus subidas en un tracker (las no anónimas); `leido_at` es None si aún no se han leído nunca."""
    leido_at: Optional[str] = None
    url: str
    torrents: list[MyTorrentResponse]
    totales: MyTorrentsTotalsResponse


class AccountStatsResponse(BaseModel):
    dias: int
    puntos: list[AccountPointResponse]
    ritmos: AccountRatesResponse


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------

class ItemRequestResponse(BaseModel):
    """Una petición de eMuwarez vista desde la ficha de Biblioteca (services.requests.peticiones_de_la_ficha)."""
    id: int
    title: Optional[str] = None
    # Solo si eMuwarez enseña el autor (author_visible); si no, None.
    author: Optional[str] = None
    is_mine: bool = False
    points: Optional[int] = None
    # La página pública de la petición, sin consulta: nunca una URL de la API con clave.
    url: Optional[str] = None
    emu_status: Optional[str] = None
    created_at: Optional[str] = None
    req_scope: Optional[str] = None
    req_season: Optional[int] = None
    req_episode: Optional[int] = None
    # None si es de la propia fila; «temporada» o «serie» si la cubre la de un antepasado.
    heredada_de: Optional[str] = None
    # El estado guardado en la fila que la tiene (library_items.request_status) y esa fila.
    estado: Optional[str] = None
    library_item_id: Optional[int] = None


class LibraryItemResponse(BaseModel):
    # La petición de la fila (o la que la cubre desde su temporada o serie) y,
    # en una serie o temporada, las de lo que tiene debajo. Solo en la ficha
    # (GET /library/{id}): en la lista serían consultas por fila.
    peticion: Optional[ItemRequestResponse] = None
    peticiones_debajo: Optional[list[ItemRequestResponse]] = None
    # Todos los valores técnicos presentes bajo una serie o temporada
    # ("x264, x265"), solo para enseñar en la ficha. Las columnas de siempre
    # siguen llevando el valor solo cuando coinciden. None para películas y capítulos.
    rollup_all: Optional[dict] = None
    # Los proveedores presentes bajo una serie o temporada, con su etiqueta
    # legible, para pintar uno por cada uno con su icono.
    providers_all: Optional[list] = None
    id: int
    item_type: str
    title: str
    # Canonical "Serie (Año)" / "Serie (Año) - Temporada X" / "Serie (Año) -
    # SxxEyy" display title (services.library.content_display_title) — only
    # populated on the single-item detail response (GET /library/{id}), not
    # on list rows, to avoid an extra parent-walk query per row.
    display_title: Optional[str] = None
    year: Optional[int] = None
    original_title: Optional[str] = None
    instance_type: Optional[str] = None
    instance_name: Optional[str] = None
    instance_id: Optional[int] = None
    external_id: Optional[str] = None
    tmdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    tvmaze_id: Optional[str] = None
    # Resolved from the Fribb/anime-lists table (see services/anime_lists.py)
    # — Radarr/Sonarr never provide this themselves, unlike the 3 IDs above.
    mal_id: Optional[str] = None
    title_slug: Optional[str] = None
    # Series/Season/Episode hierarchy — parent_id points at the containing
    # row's id (episode -> season, season -> series); None for movies/series.
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    parent_id: Optional[int] = None
    path: Optional[str] = None
    # The real current local file once nomenclature has been applied — `path`
    # stays in Radarr/Sonarr's own raw convention and can go stale (e.g. a
    # later sync overwrites it) without ever pointing at a renamed file
    # again; prepared_path is the only field guaranteed current.
    prepared_path: Optional[str] = None
    quality: Optional[str] = None
    resolution: Optional[str] = None
    source: Optional[str] = None
    release_group: Optional[str] = None
    # En una serie o temporada, los grupos de todos sus capítulos (`release_group` solo sale si coinciden todos).
    release_groups: Optional[list[str]] = None
    provider: Optional[str] = None
    provider_label: Optional[str] = None
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    audio_languages: Optional[str] = None
    subtitle_languages: Optional[str] = None
    # Español column: 1 has Castilian audio, 0 does not, None unknown (no
    # MediaInfo yet, or a season/series with nothing held to roll up).
    has_spanish_audio: Optional[int] = None
    # Same shape for subtitles.
    has_spanish_subs: Optional[int] = None
    # The one the upload rules gate on: Castilian present either way (dubbed
    # content needs no subtitles). On a season row, 1 means every held episode
    # satisfies that.
    has_spanish_ok: Optional[int] = None
    size_bytes: Optional[int] = None
    local_status: str
    request_status: str
    # Solo en la lista: una temporada o capítulo sin petición propia que cubre la de su «serie» o «temporada».
    # No cambia request_status ni lo que filtra la columna.
    peticion_heredada: Optional[Literal["serie", "temporada"]] = None
    nomenclature_status: str
    updated_at: Optional[str] = None
    # Phase 8A fields (optional — may not be populated yet)
    file_exists: Optional[bool] = None
    file_verified_at: Optional[str] = None
    diagnostic_status: Optional[str] = None
    diagnostic_summary: Optional[str] = None
    recommended_action: Optional[str] = None
    arr_queue_status: Optional[str] = None
    arr_history_status: Optional[str] = None
    # Phase 11E — poster extracted from Radarr/Sonarr's raw images[] at sync time
    poster_url: Optional[str] = None
    # Fanart/backdrop counterpart to poster_url, same source — used as the
    # dedicated page's hero background.
    backdrop_url: Optional[str] = None
    # eMuwarez catalog comparison — 1 = already on eMuwarez, 0 = not, None = not synced.
    # emu_aportes: list of {dim, detail} describing what your copy would add.
    emu_in_catalog: Optional[int] = None
    emu_aportes: Optional[list] = None
    # Carpeta manual: sin ficha de TMDb confirmada no se sube; la sugerencia (película o serie) la buscó el escaneo.
    por_identificar: bool = False
    sugerencia_tmdb: Optional[dict] = None


class IdentifyRequest(BaseModel):
    tmdb_id: str
    tipo: Optional[Literal["movie", "tv"]] = None

    @field_validator("tmdb_id", mode="before")
    @classmethod
    def tmdb_id_as_text(cls, v: Any) -> str:
        return str(v).strip()


class IdentifySuggestedRequest(BaseModel):
    instance_id: Optional[int] = None


class LibraryListResponse(BaseModel):
    items: list[LibraryItemResponse] = []
    total: int = 0
    # Cuántos archivos de vídeo hay de verdad (películas + capítulos que tienes
    # en disco). NO depende de los filtros ni del nivel que se esté pidiendo,
    # al revés que `total`: contesta "cuánto tengo", no "cuántas filas hay".
    archivos: int = 0
    limit: int = 50
    offset: int = 0


class MissingItemResponse(BaseModel):
    id: int
    item_type: str
    title: str
    year: Optional[int] = None
    instance_type: Optional[str] = None
    instance_name: Optional[str] = None
    tmdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    local_status: str
    request_status: str
    updated_at: Optional[str] = None
    # Phase 8A fields (optional)
    arr_queue_status: Optional[str] = None
    arr_queue_progress: Optional[float] = None
    arr_queue_timeleft: Optional[str] = None
    arr_queue_error: Optional[str] = None
    arr_history_error: Optional[str] = None
    file_exists: Optional[bool] = None
    diagnostic_status: Optional[str] = None
    recommended_action: Optional[str] = None
    recommendation_reasons: Optional[list] = None


class MissingListResponse(BaseModel):
    items: list[MissingItemResponse] = []
    total: int = 0
    limit: int = 50
    offset: int = 0


# ---------------------------------------------------------------------------
# Requests (Phase 5B)
# ---------------------------------------------------------------------------

class RequestMatchResponse(BaseModel):
    id: int
    library_item_id: Optional[int] = None
    # The row this request is really about — the season's own row for a
    # season-scoped request, where library_item_id above is the SERIES (every
    # season shares the series' tmdb_id, so that is what the matcher finds).
    # Links out of a request should follow this one.
    library_target_id: Optional[int] = None
    library_title: Optional[str] = None
    local_status: Optional[str] = None
    local_resolution: Optional[str] = None
    local_source: Optional[str] = None
    local_video_codec: Optional[str] = None
    local_audio_languages: Optional[str] = None
    local_size: Optional[int] = None
    local_release_groups: list[str] = []
    local_tmdb_id: Optional[str] = None
    local_imdb_id: Optional[str] = None
    local_tvdb_id: Optional[str] = None
    local_mal_id: Optional[str] = None
    local_path: Optional[str] = None
    content_name: Optional[str] = None
    nomenclature_status: Optional[str] = None
    status: str
    confidence: float
    resolution_match: Optional[bool] = None
    source_match: Optional[bool] = None
    id_match: bool = False
    reasons: list[str] = []


class RequestItemResponse(BaseModel):
    id: int
    # El tracker de la petición (services/trackers.py): su id y su nombre para enseñarlo.
    tracker: str = "emu"
    tracker_nombre: str = "eMuwarez"
    emu_id: str
    title: str
    category: Optional[str] = None
    content_kind: Optional[Literal["movie", "series"]] = None
    requested_source: Optional[str] = None
    requested_resolution: Optional[str] = None
    emu_status: Optional[str] = None
    points: Optional[int] = None
    comments: Optional[int] = None
    votes: Optional[int] = None
    author: Optional[str] = None
    is_mine: bool = False
    # Quién la tiene reclamada en eMuwarez: "ti", "otro" o "desconocido"; None si no está reclamada.
    reclamada_por: Optional[str] = None
    req_scope: Optional[str] = None
    req_season: Optional[int] = None
    req_episode: Optional[int] = None
    created_at: Optional[str] = None
    tmdb_id: Optional[str] = None
    imdb_id: Optional[str] = None
    tvdb_id: Optional[str] = None
    tvmaze_id: Optional[str] = None
    mal_id: Optional[str] = None
    url: Optional[str] = None
    # author omitted — author_visible=0 by default
    compatibility_status: Optional[str] = None
    compatibility_confidence: Optional[float] = None
    library_item_id: Optional[int] = None
    library_title: Optional[str] = None
    library_year: Optional[int] = None
    # Origen: instancia de Radarr/Sonarr del item cruzado. Todo en None
    # cuando no hay cruce ("No importada").
    instance_type: Optional[str] = None
    instance_name: Optional[str] = None
    instance_id: Optional[int] = None
    title_slug: Optional[str] = None
    library_tmdb_id: Optional[str] = None
    # Canonical "Serie (Año) - SxxEyy"-style title (services.library.
    # content_display_title), using the request's own season/episode scope —
    # only set when matched to a library item; only populated on the single
    # request GET (get_request_detail), not the list.
    display_title: Optional[str] = None
    local_status: Optional[str] = None
    poster_url: Optional[str] = None
    backdrop_url: Optional[str] = None
    reviewed_at: Optional[str] = None
    updated_at: Optional[str] = None
    # Phase 8B — readiness fields (optional, not populated if readiness not yet evaluated)
    readiness_status: Optional[str] = None
    readiness_action: Optional[str] = None
    readiness_best_library_item_id: Optional[int] = None


class RequestDetailResponse(RequestItemResponse):
    # What the requester wrote, as capped plain text (detail only).
    description: Optional[str] = None
    match: Optional[RequestMatchResponse] = None


class RequestListResponse(BaseModel):
    items: list[RequestItemResponse] = []
    total: int = 0
    limit: int = 50
    offset: int = 0


# ---------------------------------------------------------------------------
# Phase 8B — Request Readiness
# ---------------------------------------------------------------------------

class RequestReadinessResponse(BaseModel):
    id: int
    request_item_id: int
    title: Optional[str] = None
    emu_id: Optional[str] = None
    best_library_item_id: Optional[int] = None
    status: str
    recommended_action: Optional[str] = None
    compatibility_score: Optional[float] = None
    upload_readiness_score: Optional[float] = None
    blockers: list[str] = []
    reasons: list[str] = []
    candidate_summary: list[dict] = []
    last_evaluated_at: Optional[str] = None
    updated_at: Optional[str] = None


class RequestReadinessListResponse(BaseModel):
    items: list[RequestReadinessResponse] = []
    total: int = 0
    limit: int = 100
    offset: int = 0


class RequestCandidateResponse(BaseModel):
    id: int
    request_item_id: int
    library_item_id: int
    candidate_rank: int
    match_status: str
    match_score: Optional[float] = None
    compatibility_status: Optional[str] = None
    compatibility_score: Optional[float] = None
    readiness_status: Optional[str] = None
    readiness_score: Optional[float] = None
    blockers: list[str] = []
    reasons: list[str] = []
    lib_title: Optional[str] = None
    local_status: Optional[str] = None
    resolution: Optional[str] = None
    source: Optional[str] = None


class RequestReadinessRefreshBody(BaseModel):
    limit: Optional[int] = None
    force: bool = False


class RequestReadinessEvaluateResponse(BaseModel):
    ok: bool
    request_item_id: int
    title: Optional[str] = None
    status: str
    recommended_action: Optional[str] = None
    compatibility_score: Optional[float] = None
    upload_readiness_score: Optional[float] = None
    best_library_item_id: Optional[int] = None
    blockers: list[str] = []
    reasons: list[str] = []
    candidates_count: int = 0


class RequestSyncStatusResponse(BaseModel):
    last_sync_at: Optional[str] = None
    next_sync_at: Optional[str] = None
    can_sync: bool = True
    wait_seconds: int = 0
    min_interval_seconds: int = 3600


class RequestSyncResponse(BaseModel):
    ok: bool = True
    status: str = "ok"
    imported: int = 0
    matched: int = 0
    wait_seconds: int = 0
    message: str = ""


class RequestSyncBody(BaseModel):
    force: bool = False


# ---------------------------------------------------------------------------
# Generic
# ---------------------------------------------------------------------------

class OkResponse(BaseModel):
    ok: bool = True
    message: str


# Phase 6 (Series/Season/Episode hierarchy) — season pack: one release for
# a whole Temporada, not N independent per-episode jobs.

class SeasonPackEpisodePlan(BaseModel):
    episode_id: int
    title: Optional[str] = None
    episode_number: Optional[int] = None
    source_path: Optional[str] = None
    # El nombre del capítulo dentro de la carpeta del pack, en la de subidas.
    nombre: Optional[str] = None
    proposed_filename: Optional[str] = None


class SeasonPackPlanResponse(BaseModel):
    status: str
    errors: list[str] = []
    warnings: list[str] = []
    season_pack_title: Optional[str] = None
    pack_folder: Optional[str] = None
    episodes: list[SeasonPackEpisodePlan] = []
    # Resolved provider (filename-detected across episodes, or the single
    # TMDb fallback when none revealed one and source is WEB-DL).
    provider: Optional[str] = None
    # De dónde sale ese proveedor: "manual", "file" (nombre del archivo de un
    # capítulo) o "tmdb"; y el texto que lo explica en el asistente.
    provider_source: Optional[str] = None
    provider_source_detail: Optional[str] = None
    # Los proveedores distintos que traen los nombres de los capítulos (bloquea
    # el plan hasta que se elige uno en Proveedor); vacío si no hay conflicto.
    provider_conflict: list[str] = []
    # What the wizard's «Ir a …» offers for a blocked plan ("provider", "incomplete"), whatever the language of `errors`.
    fix: Optional[str] = None
    # Field-by-field breakdown backing the same "these are the fields that
    # will confirm the nomenclature" grid a movie/episode shows — computed
    # from the first episode's own proposal. Source/Proveedor/Tag
    # are editable here too, same as a movie/episode (source_override/
    # provider_override/tag_override applied uniformly across every episode).
    series_title: Optional[str] = None
    # Choices for the Título dropdown: Spanish (the default) and original.
    # A single entry when both are the same string.
    title_options: list[dict] = []
    year: Optional[int] = None
    # Needed by the wizard's live title-preview call (previewSeasonPackFields)
    # — a season opened from its SERIES' own ficha (single or multi-season
    # picker) has no season_number of its own on the wizard's `item` prop
    # (that's the series), so it can't be reconstructed frontend-side.
    season_number: Optional[int] = None
    resolution: Optional[str] = None
    source: Optional[str] = None
    video_codec: Optional[str] = None
    dynamic_range: Optional[str] = None
    audio_summary: Optional[str] = None
    subtitle_summary: Optional[str] = None
    # True cuando los capítulos no traen el mismo audio: el título lleva
    # CUSTOM y lista todas las variantes en vez de una sola.
    custom: bool = False
    release_tag: Optional[str] = None
    # Internal Source Tool comparison (name vs Radarr/Sonarr vs MediaInfo-
    # bitrate) for the representative (first) episode — backs the same
    # blinking "compare source" link/modal a movie/episode's Source field
    # gets. None when the engine couldn't run at all.
    source_comparison: Optional[dict] = None
    # La misma comparación en una frase, cuando MediaInfo apunta a otro source
    # que el nombre o Radarr/Sonarr. Solo avisa.
    source_mismatch_warning: Optional[str] = None
    # Pistas de audio sin idioma en algún capítulo ([{posicion, pista,
    # capitulos, idioma}]), el aviso de las que siguen sin idioma, lo elegido
    # ({posición: código}) y las opciones del selector.
    audio_warning: Optional[str] = None
    pistas_sin_idioma: list[dict] = []
    idiomas_audio: Dict[int, str] = {}
    idiomas_elegibles: list[dict] = []


# ---------------------------------------------------------------------------
# Upload execution (Phase 6C)
# ---------------------------------------------------------------------------

class UploadStartRequest(BaseModel):
    dry_run: bool = True
    start: bool = False
    confirmation: Optional[str] = None


class UploadSubstep(BaseModel):
    clave: str
    nombre: str
    hecho: bool


class UploadStepResponse(BaseModel):
    clave: str
    nombre: str
    # hecho | en_curso | fallido | cancelado | pendiente
    estado: str
    # Solo «Subir con Uploadrr»: lo que Uploadrr ha dado por terminado (capturas, torrent, subida a eMuwarez).
    subpasos: list[UploadSubstep] = []


class DuplicateCandidate(BaseModel):
    nombre: str
    tamaño: int
    # La ficha del torrent en el tracker, sin claves.
    enlace: Optional[str] = None


class UploadJobDetail(BaseModel):
    # Los grupos de release de lo que se sube (el de la copia, o los de todos los capítulos de una temporada).
    release_groups: list[str] = []
    id: Optional[int] = None
    # El tracker al que va (services/trackers.py): su id y su nombre para enseñarlo.
    tracker: str = "emu"
    tracker_nombre: str = "eMuwarez"
    library_item_id: Optional[int] = None
    request_item_id: Optional[int] = None
    status: str
    stage: Optional[str] = None
    title: Optional[str] = None
    source_path: Optional[str] = None
    prepared_path: Optional[str] = None
    using_prepared_path: Optional[bool] = None
    error_message: Optional[str] = None
    exit_code: Optional[int] = None
    process_id: Optional[int] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # Phase 6D fields
    result_url: Optional[str] = None
    result_torrent_id: Optional[str] = None
    result_tracker: Optional[str] = None
    result_category: Optional[str] = None
    duration_seconds: Optional[int] = None
    retry_count: int = 0
    retry_of_job_id: Optional[int] = None
    safe_command_json: Optional[str] = None
    last_success_at: Optional[str] = None
    last_error_at: Optional[str] = None
    last_log_at: Optional[str] = None
    # Phase 10F: progress/runtime surfaced for the UI.
    runtime_type: Optional[str] = None
    command_preview: Optional[str] = None
    progress_phase: Optional[str] = None
    # Los pasos con nombre de la subida y cuál de ellos se paró (services/upload_steps.py).
    pasos: list[UploadStepResponse] = []
    # Desde qué paso reanudaría un reintento (None: empezaría por el principio) y su nombre.
    reintento_desde: Optional[str] = None
    reintento_desde_nombre: Optional[str] = None
    # Lo que un reintento que reanuda no repetiría dentro de Uploadrr (capturas, torrent).
    reintento_reutiliza: list[str] = []
    # Media type (movie/series/…) from the linked library item, for filtering.
    media_type: Optional[str] = None
    # La serie de una temporada o un capítulo: Subidas las pliega bajo ella.
    serie_id: Optional[int] = None
    serie_titulo: Optional[str] = None
    # Poster thumbnail from the linked library item, for the Subidas row.
    poster_url: Optional[str] = None
    # Fanart/backdrop from the linked library item — hero background on the
    # job's own dedicated page.
    backdrop_url: Optional[str] = None
    # Year from the linked library item, shown next to the title (same
    # format Biblioteca's detail page already uses).
    year: Optional[int] = None
    # Canonical "Serie (Año)" / "Serie (Año) - Temporada X" / "Serie (Año) -
    # SxxEyy" display title (services.library.content_display_title), same
    # format as Biblioteca's own dedicated page — only populated on the
    # single-job GET, not the list, to avoid a parent-walk query per row.
    display_title: Optional[str] = None
    # Origen (Radarr/Sonarr instance) and Petición status from the linked
    # library item — same fields Biblioteca already shows per content.
    instance_type: Optional[str] = None
    instance_name: Optional[str] = None
    # instance_id/tmdb_id/title_slug — also from the linked library item,
    # only needed to build the same Origen deep link Biblioteca's own column
    # uses (see buildDeepLink in frontend/src/utils/libraryItem.ts).
    instance_id: Optional[int] = None
    tmdb_id: Optional[str] = None
    title_slug: Optional[str] = None
    request_status: Optional[str] = None
    # La petición que cubrió la subida, tal como era al encolarla (la fila de
    # Peticiones se borra cuando deja de estar abierta). Sin ellas, Subidas
    # cae al request_status de la ficha de biblioteca.
    request_title: Optional[str] = None
    request_url: Optional[str] = None
    # Puesto (desde 1) y total mientras espera plaza en "Subidas en paralelo"
    # (upload_queue.get_queue_positions). None si no está esperando.
    queue_position: Optional[int] = None
    queue_total: Optional[int] = None
    # El lote o tanda al que pertenece y cuántos elementos tiene (services/batches.py). None si es suelta.
    lote_id: Optional[str] = None
    lote_total: Optional[int] = None
    # La comprobación del tráiler al terminar (services/trailer_check.py): 'incluido', 'falta' (eMuwarez lo exige:
    # hay que ponerlo a mano) o 'a_mano' (el usuario dijo que ya lo puso). None: no se comprobó o no se pudo.
    trailer_estado: Optional[str] = None
    trailer_url: Optional[str] = None
    # «Reenviar a qBittorrent» (services/upload_execution/reenvio_qbit.py): 'en_curso', 'ok', 'fallido' o None, cuándo
    # cambió, y si ahora se puede (completada, con id de eMuwarez, con sus ficheros y sin otro reenvío en curso).
    reenvio_qbit_estado: Optional[str] = None
    reenvio_qbit_at: Optional[str] = None
    puede_reenviar_qbit: bool = False
    # Se cortó mientras se enviaba al tracker y no se sabe si entró: reintentarla pide confirmación.
    resultado_incierto: bool = False
    # Its torrent reached the tracker though it failed or was cancelled afterwards: it is not retried (it would upload
    # the same torrent again); «Reenviar a qBittorrent» seeds it instead.
    torrent_subido: bool = False
    # «Subir también a…» (services/also_upload.py): los trackers a los que se puede subir también esta subida
    # completada con el mismo fichero. Solo lo rellena el detalle (GET /uploads/{id}); en la lista va vacío.
    subir_tambien_a: list[UploadTarget] = []
    # Los que no se ofrecen porque su catálogo local ya lo tiene, y los ofrecidos sin catálogo local.
    subir_tambien_avisos: list[str] = []
    # La subida completada a otro tracker cuyo fichero y torrent reutiliza esta («Subir también a…»).
    copia_de_job_id: Optional[int] = None
    # La descripción propia que lleva (BBCode), o None.
    descripcion: Optional[str] = None
    # The YouTube id pasted in the Resumen (it replaces TMDb's trailer), or None.
    trailer: Optional[str] = None
    # Si falló por duplicado: los torrents del tracker con los que chocó, el nombre más parecido primero (vacía si
    # Uploadrr no los dijo). None si no falló por duplicado.
    duplicados: Optional[list[DuplicateCandidate]] = None
    # En su tracker, pendiente de que un moderador la apruebe (services/my_torrents.py, pending_moderation).
    pendiente_moderacion: bool = False
    # A completed upload its tracker doesn't list: `pendiente`, `sin_aparecer` (for days) or `desaparecida` (it was
    # listed before). None: it is listed, or it isn't known (services/upload_followup.py).
    estado_en_tracker: Optional[str] = None
    # Screenshots of this upload the weekly check found dead, out of all it left hosted (services/screenshot_health.py).
    capturas_caidas: int = 0
    capturas_total: int = 0
    # Read-only snapshots taken at apply time — the nomenclature field
    # breakdown and the applied remux track plan, neither of which survive
    # anywhere else once nomenclature.py/mkv_remux.py return. Backs the job
    # detail page's "Nomenclatura"/"Remux aplicado" sections.
    nomenclature_snapshot: Optional[dict] = None
    remux_snapshot: Optional[dict] = None
    # Pre-upload checks ({"checks": [...], "ready": bool}) as computed by the
    # wizard before the user confirmed — backs "Verificación pre-subida".
    checks_snapshot: Optional[dict] = None
    # Real per-phase progress ({"phases": [...], "global_pct": N}), built
    # from uploadrr_progress.py's fixed-weight phase table.
    progress: Optional[dict] = None


class UploadJobLog(BaseModel):
    id: Optional[int] = None
    upload_job_id: int
    level: str
    message: str
    stream: Optional[str] = None
    created_at: str
    sequence: Optional[int] = None


class UploadJobLogsResponse(BaseModel):
    job_id: int
    logs: list[UploadJobLog] = []
    total: int = 0
    limit: int = 500
    offset: int = 0


class UploadStartResult(BaseModel):
    job_id: int
    action: str
    status: str
    stage: Optional[str] = None
    dry_run: bool
    command_preview: Optional[str] = None
    message: Optional[str] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Phase 6D — Artifacts and retry
# ---------------------------------------------------------------------------

class UploadArtifact(BaseModel):
    id: Optional[int] = None
    upload_job_id: int
    artifact_type: str
    name: Optional[str] = None
    path: Optional[str] = None
    url: Optional[str] = None
    value: Optional[str] = None
    created_at: str


class UploadArtifactsResponse(BaseModel):
    job_id: int
    artifacts: list[UploadArtifact] = []


class UploadRetryRequest(BaseModel):
    dry_run: bool = True
    start: bool = False
    confirmation: Optional[str] = None
    confirmar_incierta: bool = False


class UploadDeleteRequest(BaseModel):
    confirmation: Optional[str] = None


# ---------------------------------------------------------------------------
# Phase 7C — Maintenance / Backup / Config Export
# ---------------------------------------------------------------------------

class BackupRequest(BaseModel):
    include_secrets: bool = False
    confirmation: Optional[str] = None


class RestoreRequest(BaseModel):
    backup_name: str
    dry_run: bool = True
    apply: bool = False
    confirmation: Optional[str] = None


class VacuumRequest(BaseModel):
    dry_run: bool = True
    apply: bool = False
    confirmation: Optional[str] = None


# ---------------------------------------------------------------------------
# Phase 10A — Nomenclature fields, Source Assistant, MKV title
# ---------------------------------------------------------------------------

class NomenclatureFieldsPreviewBody(BaseModel):
    fields: dict[str, Any]


class SeasonPackFieldsPreviewBody(BaseModel):
    """Cheap live-preview request for a season pack's title while editing
    Source/Proveedor/Tag — the season's own already-loaded base values plus
    whatever the user is currently editing. See season_pack.py's
    preview_season_pack_title (no DB/disk work at all)."""
    title: Optional[str] = None
    year: Optional[int] = None
    season_number: Optional[int] = None
    resolution: Optional[str] = None
    source: Optional[str] = None
    provider: Optional[str] = None
    video_codec: Optional[str] = None
    dynamic_range: Optional[str] = None
    audio_summary: Optional[str] = None
    subtitle_summary: Optional[str] = None
    custom: bool = False
    tag: Optional[str] = None


class NomenclatureFieldsSaveBody(BaseModel):
    fields: dict[str, Any]


class MkvTitleApplyBody(BaseModel):
    dry_run: bool = True
    apply: bool = False
    confirmation: Optional[str] = None


class TrackRemuxOverride(BaseModel):
    new_name: Optional[str] = None
    default_after: Optional[bool] = None
    # Idioma elegido para una pista de audio sin idioma (mkv_remux.IDIOMAS_ELEGIBLES).
    language: Optional[str] = None


class TrackRemuxApplyBody(BaseModel):
    dry_run: bool = True
    apply: bool = False
    confirmation: Optional[str] = None
    # Keyed by track id (string in JSON — object keys are always strings).
    overrides: Optional[Dict[str, TrackRemuxOverride]] = None


class UploadCheckResultItem(BaseModel):
    id: str
    label: str
    status: str
    message: Optional[str] = None
    fix: Optional[str] = None
    link: Optional[str] = None


class UploadChecksSnapshot(BaseModel):
    checks: list[UploadCheckResultItem] = []
    ready: bool = False


class UploadQueueBody(BaseModel):
    # La petición desde la que se abrió el asistente, si fue así: la subida la
    # cubre, y Subidas lo enseña.
    request_item_id: Optional[int] = None
    # Manual edits the user made in the wizard's "Ver Pistas" card, carried
    # through to the server-side remux step of the queued pipeline.
    remux_overrides: Optional[Dict[str, TrackRemuxOverride]] = None
    # The wizard's already-merged (base plan + remux_overrides) track table —
    # persisted verbatim as remux_snapshot_json at job creation so the detail
    # page shows it immediately instead of "Pendiente" until the pipeline
    # actually runs the remux step (which then overwrites it with the real
    # applied result — this is purely for display continuity in between).
    remux_snapshot: Optional[dict] = None
    # The pre-upload checks result the wizard already computed and showed
    # the user before they confirmed — persisted verbatim on the new job so
    # its detail page's "Verificación pre-subida" section can show exactly
    # what was checked, without re-running anything server-side.
    checks: Optional[UploadChecksSnapshot] = None
    # Season-pack-only: Título/Source/Proveedor/Tag edited by hand in the
    # wizard's now-editable season fields (None for a single movie/episode,
    # whose edits already flow through nomenclature_proposals instead).
    # Applied uniformly across every episode — see season_pack.py's
    # build_season_pack_plan/apply_season_pack overrides.
    source: Optional[str] = None
    provider: Optional[str] = None
    tag: Optional[str] = None
    title: Optional[str] = None
    # Solo pack: el idioma elegido para cada pista de audio sin idioma, por su
    # posición entre las de audio ({"2": "spa"}). Vale para todos los capítulos.
    idiomas: Optional[Dict[str, str]] = None
    # La tanda del asistente a la que pertenece esta subida (12 hex que genera el
    # navegador); Subidas la agrupa como lote. None en una subida suelta.
    lote_id: Optional[str] = Field(None, pattern=BATCH_ID_PATTERN)
    # Las casillas Anónimo / Personal release del Resumen, si el usuario las cambió. None: lo que digan los grupos
    # de Configuración para el tag de esta subida (services/tracker_options.py).
    anonimo: Optional[bool] = None
    personal_release: Optional[bool] = None
    # El id del tracker (services/trackers.py). None: eMuwarez. Para subir a varios, una petición por tracker.
    tracker: Optional[str] = None
    # Descripción propia (BBCode) del Resumen: Uploadrr la añade a la que genera. None o vacía: solo la generada.
    descripcion: Optional[str] = Field(None, max_length=30000)
    personal_signature: bool = False
    # The trailer pasted in the Resumen: a YouTube link or id, stored as the id. None or empty: TMDb's (AniList's).
    trailer: Optional[str] = Field(None, max_length=500)
    # Subir aunque la última subida a ese tracker sea de resultado incierto (sin él, `status` "incierta").
    confirmar_incierta: bool = False
    # The attempt that confirmation is about (the warning's `incierta_job_id`): if another became the latest, it warns
    # again.
    confirmado_job_id: Optional[int] = None
    # Whether the warning confirmed said its torrent IS on the tracker (`ya_subido`), not a send that may have arrived.
    confirmado_ya_subido: bool = False

    @field_validator("trailer")
    @classmethod
    def trailer_is_youtube(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        from ..services.trailer_check import youtube_id
        video = youtube_id(v)
        if not video:
            raise ValueError(t("El tráiler tiene que ser un enlace de YouTube."))
        return video


class UploadTarget(BaseModel):
    """Un tracker al que se puede subir ahora (services/trackers.para_subir)."""
    id: str
    nombre: str
    # Uploadrr names its torrent by that tracker's own rules (Tracker.naming "uploadrr"), not with eMuwarez's name.
    nombre_propio: bool = False


class SummaryTarget(UploadTarget):
    validation: TrackerValidation
    # The screenshots Uploadrr takes by itself (uploadrr_config.automatic_screenshots); None when it isn't known.
    capturas: Optional[int] = None
    # Whether a pack also gets screenshots of each of its episodes (same function): then its total isn't known.
    capturas_por_capitulo: bool = False


class TrackerRulesResponse(BaseModel):
    """Lo que dicen las normas de idioma de un tracker de un elemento (services/tracker_rules.rules_for_upload)."""
    tracker: str
    permitido: bool
    motivo: str
    variante: Optional[str] = None  # la categoría allí (--variante); None, la de siempre


class TrackerEligibility(TrackerRulesResponse):
    """Las normas de un tracker para un elemento, con su nombre para enseñarlo."""
    nombre: str


class EpisodeEligibility(BaseModel):
    item_id: int
    trackers: list[TrackerEligibility]


class UploadEligibilityResponse(BaseModel):
    """Qué trackers con clave admiten un elemento y, de una temporada, cada capítulo
    (services/tracker_rules.py::eligibility)."""
    trackers: list[TrackerEligibility]
    capitulos: list[EpisodeEligibility] = []


class BatchSummary(BaseModel):
    """Cuántos elementos de un lote hay en cada estado (services/batches.batch_summary)."""
    lote_id: str
    total: int
    en_cola: int
    en_marcha: int
    completadas: int
    fallidas: int
    canceladas: int
    creado: Optional[str] = None
    terminado: bool
    puede_cancelar: bool
    puede_reintentar: bool
    # Si lo paró el freno tras varios fallos seguidos: su motivo («Lote parado: …») y cuántas no llegaron a empezar
    # (van también en `canceladas`).
    parado: Optional[str] = None
    paradas: int = 0


class BatchCancelBody(BaseModel):
    # False: también las que ya se preparan o suben (si no, solo las que esperan en la cola).
    solo_pendientes: bool = True


class BatchRetryBody(BaseModel):
    # True: rehacer cada una desde el principio en vez de reanudar desde el paso que falló.
    desde_el_principio: bool = False


class BatchSkipped(BaseModel):
    job_id: int
    title: Optional[str] = None
    errors: list[str] = []


class BatchActionResponse(BaseModel):
    canceladas: int = 0
    intactas: int = 0
    reintentadas: int = 0
    saltadas: list[BatchSkipped] = []
    resumen: Optional[BatchSummary] = None


class BatchDeleteResponse(BaseModel):
    """«Borrar lote» (services/batches.delete_batch)."""
    # Elementos del lote borrados, y cuántas filas eran contando sus reintentos.
    borradas: int = 0
    intentos: int = 0
    # Los que seguían en cola, preparándose o subiendo: no se tocan.
    en_curso: int = 0
    # Lo que queda del lote; None si ya no queda ninguno.
    resumen: Optional[BatchSummary] = None


class UploadBatchItem(BaseModel):
    """Un elemento de «Subir por lotes» (services/batches.enqueue_batch)."""
    item_id: int
    # La petición que cubre (desde el Panel). Sin ella (desde Biblioteca), el servidor enlaza la abierta del elemento si
    # hay una sola (services/requests.peticion_que_enlazar).
    request_item_id: Optional[int] = None
    # Las comprobaciones de contenido que vio el usuario. Sin `ready` el elemento se salta.
    checks: UploadChecksSnapshot
    # Película o capítulo: el juego completo de campos de nomenclatura con el proveedor sugerido (se guarda como
    # «save-fields»). Se ignora en un pack.
    campos: Optional[Dict[str, Any]] = None
    # Solo pack: el proveedor elegido. None = no elegido; "" = «Sin proveedor» a mano.
    provider: Optional[str] = None
    # Los trackers cuyo catálogo local ya lo tiene igual o mejor (lo decide el Resumen): para ellos se salta.
    omitir: list[str] = []


class UploadBatchBody(BaseModel):
    elementos: list[UploadBatchItem] = Field(min_length=1, max_length=MAX_BATCH_ITEMS)
    # A qué trackers, en orden (eMuwarez primero): una subida por elemento y tracker. Las `checks` son las del primero.
    trackers: list[str] = Field(default=["emu"], min_length=1, max_length=len(TRACKERS))
    # Las marcas del Resumen, para todas las subidas del lote. None = la del grupo de cada una.
    anonimo: Optional[bool] = None
    personal_release: Optional[bool] = None


class QuickBatchItem(UploadBatchItem):
    """Un elemento de una tanda del asistente: el de un lote y, si es un pack, lo editado a mano en «Nombre y
    pistas» (como en UploadQueueBody)."""
    source: Optional[str] = None
    tag: Optional[str] = None
    title: Optional[str] = None
    idiomas: Optional[Dict[str, str]] = None


class QuickBatchBody(BaseModel):
    """«Subir todas» del asistente: la tanda entera en una petición, para que encolarla no dependa del navegador."""
    elementos: list[QuickBatchItem] = Field(min_length=1, max_length=MAX_RUN_ITEMS)
    trackers: list[str] = Field(default=["emu"], min_length=1, max_length=len(TRACKERS))
    # Las marcas del Resumen y la descripción propia, para todas las subidas de la tanda (como en UploadQueueBody).
    anonimo: Optional[bool] = None
    personal_release: Optional[bool] = None
    descripcion: Optional[str] = Field(None, max_length=30000)
    personal_signature: bool = False


class UploadBatchResult(BaseModel):
    item_id: int
    tracker: str
    status: str  # "queued" | "blocked"
    job_id: Optional[int] = None
    errors: list[str] = []


class UploadBatchResponse(BaseModel):
    # None si no se encoló ninguno: no queda un lote vacío.
    lote_id: Optional[str] = None
    encolados: int
    saltados: int
    resultados: list[UploadBatchResult]


class AlsoUploadBody(BaseModel):
    """«Subir también a…»: las subidas completadas y los trackers a los que subirlas (una subida por cada par, salvo
    a su propio tracker)."""
    job_ids: list[int] = Field(min_length=1, max_length=MAX_BATCH_ITEMS)
    trackers: list[str] = Field(min_length=1, max_length=len(TRACKERS))
    # El lote de una petición anterior, para seguir en él: la ventana manda más de un lote en varias peticiones.
    lote_id: Optional[str] = Field(None, pattern=BATCH_ID_PATTERN)


class AlsoUploadResult(BaseModel):
    job_id: int  # la subida de origen
    tracker: str
    status: str  # "queued" | "blocked"
    nuevo_job_id: Optional[int] = None
    motivo: Optional[str] = None


class AlsoUploadResponse(BaseModel):
    # None si no se encoló ninguna, o si era una sola (no hace falta lote).
    lote_id: Optional[str] = None
    encolados: int
    saltados: int
    resultados: list[AlsoUploadResult]


class AlsoUploadNote(BaseModel):
    tracker: str
    # "ya_lo_tiene" y "no_admite": por qué no se ofrece. "revisar": se ofrece, pero ya tiene algo que la copia no
    # mejora con claridad.
    tipo: str
    texto: str


class AlsoUploadCandidate(BaseModel):
    job_id: int
    title: Optional[str] = None
    nombre: str  # el del fichero o carpeta en la carpeta de subidas (el del torrent)
    result_url: Optional[str] = None
    finished_at: Optional[str] = None
    origen: UploadTarget  # the tracker it is already on
    trackers: list[UploadTarget]
    notas: list[AlsoUploadNote] = []
    # A season or episode is grouped under its series.
    item_type: Optional[str] = None
    poster_url: Optional[str] = None
    serie_id: Optional[int] = None
    serie_titulo: Optional[str] = None
    # «1080p BluRay»: la del nombre con que se subió.
    calidad: Optional[str] = None


class AlsoUploadCandidates(BaseModel):
    # Los trackers con clave (eMuwarez también) y las subidas que aún no están en alguno de los otros.
    trackers: list[UploadTarget]
    subidas: list[AlsoUploadCandidate]
    # Los trackers sin catálogo local leído: en ellos no se ha mirado si ya está.
    avisos: list[str] = []


class ExternalUploadDestination(BaseModel):
    """Whether an upload made outside eMuwarr could go to one other tracker (services/external_uploads.py)."""
    tracker: str
    # "possible", "review" (could go, but what it has isn't clearly worse), "already", "has_it" (its catalog has the
    # same or better) or "refused" (its rules).
    state: str
    text: Optional[str] = None
    # For one to review: the tracker's own search for the title.
    search_url: Optional[str] = None
    # What there is to review, as codes: they go back with what is ticked.
    doubts: list[str] = []


class ExternalUploadRow(BaseModel):
    source: str  # the tracker it is on
    torrent_id: int
    name: str
    size: Optional[int] = None
    url: str
    # "ready", "nowhere", "no_item", "unreachable", "incomplete", "ambiguous" or "no_torrent".
    state: str
    reason: Optional[str] = None
    hash: Optional[str] = None
    path: Optional[str] = None
    item_id: Optional[int] = None
    item_title: Optional[str] = None
    item_type: Optional[str] = None
    item_year: Optional[int] = None
    poster_url: Optional[str] = None
    # Where the library has it, when it was only matched by size (and name).
    library_path: Optional[str] = None
    match: Optional[str] = None  # what it was matched to, to send back with what is ticked
    destinations: list[ExternalUploadDestination] = []


class ExternalUploadSource(BaseModel):
    tracker: str
    name: str
    read_at: Optional[str] = None
    uploads: int
    made_with_app: int
    in_qbit: int
    matched: int
    ready: int


class ExternalUploadsReport(BaseModel):
    """Your uploads made outside eMuwarr and where each could also go. Read-only."""
    qbit_available: bool
    message: Optional[str] = None
    sources: list[ExternalUploadSource]
    targets: list[UploadTarget]
    ready_by_target: dict[str, int]
    notices: list[str] = []
    rows: list[ExternalUploadRow]


class ExternalUploadPick(BaseModel):
    source: str = Field(max_length=16)  # the tracker it is on
    torrent_id: int = Field(ge=1)
    trackers: dict[str, list[str]] = Field(min_length=1, max_length=len(TRACKERS))  # tracker → doubts shown
    match: str = Field(max_length=64)  # the row's


class ExternalAlsoUploadBody(BaseModel):
    """«Subir también a…» for uploads made outside eMuwarr, chosen in the report, each with its trackers."""
    uploads: list[ExternalUploadPick] = Field(min_length=1, max_length=MAX_BATCH_ITEMS)
    # The batch of an earlier request, to stay in it: the window sends a long selection in several requests.
    lote_id: Optional[str] = Field(None, pattern=BATCH_ID_PATTERN)

    @field_validator("uploads")
    @classmethod
    def each_upload_once(cls, v: list[ExternalUploadPick]) -> list[ExternalUploadPick]:
        if len({(u.source, u.torrent_id) for u in v}) != len(v):
            raise ValueError(t("Hay una subida repetida: envía cada una una sola vez, con todos sus trackers."))
        return v


class ExternalAlsoUploadResult(BaseModel):
    source: str
    torrent_id: int
    tracker: str
    status: str  # "queued" | "blocked"
    job_id: Optional[int] = None  # the completed upload it went from (made with eMuwarr or recorded for this)
    nuevo_job_id: Optional[int] = None
    motivo: Optional[str] = None


class ExternalAlsoUploadResponse(BaseModel):
    lote_id: Optional[str] = None
    encolados: int
    saltados: int
    resultados: list[ExternalAlsoUploadResult]


class UploadQueueResponse(BaseModel):
    status: str
    job: Optional[UploadJobDetail] = None
    errors: list[str] = []
    # With `status` "incierta": the last upload's torrent IS on the tracker (it failed or was cancelled afterwards),
    # rather than a send cut off that may not have arrived; `puede_reenviar_qbit` whether its resend can seed it.
    ya_subido: bool = False
    puede_reenviar_qbit: bool = False
    # With `status` "incierta": the attempt it is about; confirming sends it back as `confirmado_job_id`.
    incierta_job_id: Optional[int] = None


# ---------------------------------------------------------------------------
# Phase 10C — External API connection tests
# ---------------------------------------------------------------------------

class TestTmdbRequest(BaseModel):
    api_key: Optional[str] = None
    language: Optional[str] = None
    region: Optional[str] = None


class TestEmuwarezRequest(BaseModel):
    api_key: Optional[str] = None


class TestTrackerRequest(BaseModel):
    tracker: str  # id de services/trackers.py (emu, nobs…)
    api_key: Optional[str] = None


class TestArrRequest(BaseModel):
    instance_id: Optional[int] = None
    kind: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None


class TestQbitRequest(BaseModel):
    # All optional — omitted fields fall back to the stored qBittorrent config.
    url: Optional[str] = None
    port: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    # "" prueba sin qui aunque esté guardado; sin el campo, se usa el guardado.
    qui_proxy_url: Optional[str] = None

    @field_validator("port")
    @classmethod
    def valid_port(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return v
        try:
            return str(puerto_valido(v))
        except ValueError:
            raise ValueError(t("El puerto debe ser un número entre 1 y 65535")) from None


class TestImghostRequest(BaseModel):
    host: str
    api_key: Optional[str] = None  # omitted → falls back to the stored key


class TestUploadrrRequest(BaseModel):
    """Phase 10F — filesystem-only check, never executes Uploadrr."""
    path: Optional[str] = None
    python_path: Optional[str] = None


class IntegrationTestResult(BaseModel):
    ok: bool
    service: str
    status: str
    message: str
    details: dict = {}


# ---------------------------------------------------------------------------
# Phase 11A — Notifications (Discord webhook / Telegram bot) test-send
# ---------------------------------------------------------------------------

class TestDiscordRequest(BaseModel):
    """If webhook_url is omitted, the stored notify.discord.webhook_url is used."""
    webhook_url: Optional[str] = None


class TestTelegramRequest(BaseModel):
    """If bot_token/chat_id are omitted, the stored values are used."""
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Phase 11D — Automatic tasks scheduler
# ---------------------------------------------------------------------------

class TaskOptionResponse(BaseModel):
    clave: str
    etiqueta: str
    valor: int
    minimo: int
    maximo: int
    nota: str = ""


class ScheduledTaskResponse(BaseModel):
    task_key: str
    name: str
    description: str
    interval_minutes: int
    min_interval_minutes: int
    run_at: Optional[str] = None
    timezone: str = ""
    manual_allowed: bool
    enabled: bool
    last_run_at: Optional[str] = None
    last_status: Optional[str] = None
    last_summary: Optional[str] = None
    next_run_at: Optional[str] = None
    # A run of it started in this server process and hasn't finished (the scheduler's or a manual one).
    running: bool = False
    # Its last «Ejecutar ahora» (`result`: {status, summary, ...}).
    manual_run: Optional[BackgroundRun] = None
    opciones: list[TaskOptionResponse] = []


class UpdateScheduledTaskRequest(BaseModel):
    # `run_at` (HH:MM) = cada día a esa hora; sin ella, cada `interval_minutes`.
    interval_minutes: Optional[int] = Field(None, ge=1, le=525600)  # como mucho, un año
    run_at: Optional[str] = None


class UpdateTaskOptionsRequest(BaseModel):
    valores: dict[str, int]


class RunScheduledTaskResponse(BaseModel):
    task_key: str
    status: str
    run: BackgroundRun


class TaskRunLogEntry(BaseModel):
    id: int
    name: str
    status: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    summary: Optional[str] = None
    details: Optional[str] = None


class TaskRunLogsResponse(BaseModel):
    task_key: str
    logs: list[TaskRunLogEntry] = []
    # La tarea no guarda historial (correría cada pocos minutos): `logs` es solo su última ejecución.
    sin_historial: bool = False


class LatestPublishedVersion(BaseModel):
    commit: Optional[str] = None
    commit_corto: Optional[str] = None
    digest: Optional[str] = None
    publicada: Optional[str] = None
    notas: Optional[str] = None
    version: Optional[str] = None
    # Its highlights in the UI language (from the manifest; empty when it has none).
    novedades: list[dict[str, str]] = []


class VersionResponse(BaseModel):
    """Lo que enseña la tarjeta de Versión en Diagnóstico."""
    version: str
    commit: Optional[str] = None
    commit_corto: Optional[str] = None
    construida: Optional[str] = None
    digest: Optional[str] = None
    # al_dia | hay_novedad | desconocido
    estado: str
    motivo: Optional[str] = None
    ultima: LatestPublishedVersion


class WidgetCounters(BaseModel):
    """GET /api/widget: planos y numéricos, para mapearlos tal cual en el widget customapi de Homepage."""
    peticiones_listas: int
    subidas_hoy: int
    subidas_fallidas: int
    en_cola: int
    subiendo: int


class WidgetKeyStatus(BaseModel):
    configurada: bool


class WidgetKeyGenerated(BaseModel):
    # La única vez que se ve entera: en la base solo queda su hash.
    clave: str


class ManualTrailerBody(BaseModel):
    # False deshace: la subida vuelve a avisar de que le falta el tráiler.
    puesto: bool = True


class ManualTrailerResponse(BaseModel):
    trailer_estado: Optional[str] = None
