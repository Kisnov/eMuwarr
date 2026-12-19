"""Los trackers a los que sube eMuwarr (fase A del plan multitracker, `docs/PLAN.md`).

Cada fila que es de un tracker (una subida, una petición, el catálogo, «Tus subidas», el historial del perfil) lleva
su id en la columna `tracker`. Hoy solo hay uno, eMuwarez (`emu`), y es el valor por defecto de esa columna: quien solo
usa eMuwarez no ve ningún cambio. Un tracker nuevo se añade aquí y con su adaptador.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..constants import DEFAULT_UPLOADRR_PATH, EMU_BASE_URL
from ..i18n import t
from . import tracker_definition


@dataclass(frozen=True)
class Tracker:
    id: str               # lo que se guarda en la columna `tracker`; corto y para siempre
    nombre: str           # lo que ve el usuario
    url: str              # origen fijo: si el tracker cambia de dominio, se cambia aquí
    plataforma: str       # "unit3d": habla con integrations/cliente_unit3d.py
    prefijo_ajustes: str  # espacio de nombres de sus ajustes: `emu` → emu.api_key, emu.username…
    uploadrr: str         # su nombre en Uploadrr: `-tk`, TRACKERS.<uploadrr> y src/trackers/<uploadrr>.py
    hosts_imagen: tuple[str, ...] = ()  # los `allowed_imghosts` de su clase en Uploadrr; vacío: cualquiera
    # What it refuses besides the language (tracker_rules.rules_for_upload): release groups, series, low resolutions.
    banned_groups: tuple[str, ...] = ()
    movies_only: bool = False
    min_resolution: int = 0  # lowest video height it takes (1080 → 1080p/1080i and up); 0: any
    # Which language rules apply (services/tracker_rules.py): EMU_RULES, SPANISH_RULES, ENGLISH_RULES or LATIN_RULES.
    language_rules: str = "spanish"
    accepts_catalan: bool = False  # Catalan (or Valencian) audio is enough, without Castilian
    latino_category: bool = False  # Latin American Spanish without Castilian goes to its own categories (`latino`)
    accepts_vose: bool = True  # Spanish subtitles alone are enough; False: Castilian or Latino audio is required
    # The upload's name on the tracker: NAMING_EMU, eMuwarez's (sent as `-mt`), or NAMING_UPLOADRR, the one Uploadrr
    # makes (its tracker class's `edit_name`, or the standard English name). The uploads-folder file keeps eMuwarez's.
    naming: str = "emu"
    # Upload types (Uploadrr's `-t`) that must carry a release group on this tracker: without one the app refuses them.
    group_required_types: tuple[str, ...] = ()
    # Its ids were read from its upload form (docs/trackers-ids.md). False: they weren't, so nothing is uploaded there
    # (para_subir, motivo_para_no_subir) until they are checked; its key, catalog and profile still work.
    ids_checked: bool = True
    # Its UNIT3D serves /api/requests/filter. False (OnlyEncodes+ answers 404 «route not found»): the requests sync skips it.
    has_requests_api: bool = True

    def clave(self, nombre: str) -> str:
        """La clave en la tabla `settings` del ajuste `nombre` de este tracker: `api_key` → `emu.api_key`."""
        return f"{self.prefijo_ajustes}.{nombre}"


EMU_RULES, SPANISH_RULES, ENGLISH_RULES, LATIN_RULES = tracker_definition.LANGUAGE_RULES
NAMING_EMU, NAMING_UPLOADRR = tracker_definition.NAMING_STYLES


def definitions_dir() -> Path:
    """Where the tracker files are, Uploadrr's `data/trackers`: the image's or, in a checkout, the repo's."""
    candidates = [Path(root) / "data" / "trackers"
                  for root in (DEFAULT_UPLOADRR_PATH, Path(__file__).resolve().parents[2] / "uploadrr")]
    return next((c for c in candidates if (c / "EMU.json").is_file()), candidates[0])


def from_definition(definition: dict) -> Tracker:
    """The row of a tracker file (services/tracker_definition.py), already validated."""
    site, rules = definition["site"], definition["rules"]
    return Tracker(
        id=site["id"], nombre=site["name"], url=site["url"], plataforma=site["platform"],
        prefijo_ajustes=site["id"], uploadrr=definition["tracker"], hosts_imagen=definition["image_hosts"],
        banned_groups=rules["banned_groups"], movies_only=rules["movies_only"],
        min_resolution=rules["min_resolution"], language_rules=rules["language"],
        accepts_catalan=rules["accepts_catalan"], latino_category=rules["latino_category"],
        accepts_vose=rules["accepts_vose"], naming=definition["naming"]["style"],
        group_required_types=rules["group_required_types"], ids_checked=site["ids_checked"],
        has_requests_api=site["requests_api"])


def load_trackers(directory: Path | None = None) -> dict[str, Tracker]:
    """Every tracker with a file, by id and in the order they are listed everywhere. Without eMuwarez, or with two
    trackers under one Uploadrr name, nothing works: an error that says so, never a half-read list."""
    directory = directory or definitions_dir()
    trackers = [from_definition(d) for d in tracker_definition.load_all(directory)]
    if EMU_RULES not in {t.id for t in trackers}:  # eMuwarez's id is also the name of its rules
        raise tracker_definition.DefinitionError(f"No eMuwarez tracker file (EMU.json) in {directory}")
    return {t.id: t for t in trackers}

EMU = Tracker(id="emu", nombre="eMuwarez", url=EMU_BASE_URL, plataforma="unit3d", prefijo_ajustes="emu",
              uploadrr="EMU", language_rules=EMU_RULES)
# Fase B: dos UNIT3D más, con la clave en sus propios ajustes. Se sube a ellos solo si se elige a mano (y con su clave).
NOBS = Tracker(id="nobs", nombre="N.O.B.S", url="https://nobs.rawsmoke.net", plataforma="unit3d",
               prefijo_ajustes="nobs", uploadrr="NOBS")
MNV = Tracker(id="mnv", nombre="Milnueve", url="https://tracker.milnueve.cc", plataforma="unit3d",
              prefijo_ajustes="mnv", uploadrr="MNV", accepts_catalan=True, latino_category=True)

TTR = Tracker(id="ttr", nombre="Torrenteros", url="https://torrenteros.org", plataforma="unit3d",
              prefijo_ajustes="ttr", uploadrr="TTR", accepts_vose=False)

# English-speaking trackers: an English original with its English audio (ENGLISH_RULES), named by Uploadrr.
# DarkPeers' banned groups (its pages/9). EVO (allowed for WEB-DL only) and HDT (automated remuxes) are left out: the
# exceptions are not modelled.
_DARK_BANNED = (
    "ARCADE", "aXXo", "BANDOLEROS", "BlackTV", "BONE", "BRrip", "CM8", "CrEwSaDe", "CTFOH", "dAV1nci", "DNL",
    "eranger2", "FaNGDiNG0", "FGT", "FiSTER", "flower", "GalaxyTV", "Goki", "H4XO", "HD2DVD", "HDTime",
    "HorribleSubs", "iHYTECH", "ION10", "iPlanet", "KiNGDOM", "LAMA", "MeGusta", "mHD", "mSD", "NaNi", "NhaNc3",
    "nHD", "nikt0", "nSD", "OFT", "PiTBULL", "PRODJi", "PSA", "RARBG", "Rifftrax", "ROCKETRACCOON", "RTBYTES",
    "SANTi", "SARTRE", "SasukeducK", "SEEDSTER", "ShAaNiG", "SHOWTiME", "Sicario", "STUTTERSHIT", "Subsplease",
    "SyncUp", "TAoE", "TGALAXY", "TGx", "TORRENTGALAXY", "ToVaR", "Trix", "TSP", "TSPxL", "TWA", "TWASERiES",
    "ViSION", "VXT", "WAF", "WKS", "X0r", "XDMovies", "YIFY", "YTS",
)
DARK = Tracker(id="dark", nombre="DarkPeers", url="https://darkpeers.org", plataforma="unit3d", prefijo_ajustes="dark",
               uploadrr="DARK", language_rules=ENGLISH_RULES, naming=NAMING_UPLOADRR, banned_groups=_DARK_BANNED)
# OnlyEncodes+'s banned groups (its wikis/1, read 2026-12-11). EVO (allowed for WEB-DL only) and iVy (allowed while
# no other encode is on the site) are left out: the exceptions are not modelled. No WEBRip or HDTV type, and its guide forbids Imgur, Postimg and PixHost.
_OE_BANNED = (
    "0neshot", "3LT0N", "4K4U", "4yEo", "$andra", "[Oj]", "AFG", "AkihitoSubs", "Alcaide_Kira", "AniHLS",
    "Anime Time", "AnimeRG", "AniURL", "AOC", "AR", "AROMA", "ASW", "aXXo", "BakedFish", "BiTOR", "BRrip", "bonkai",
    "Cleo", "CM8", "C4K", "CrEwSaDe", "core", "d3g", "DDR", "DE3PM", "DeadFish", "DeeJayAhmed", "DNL", "ELiTE",
    "EMBER", "eSc", "EZTV", "FaNGDiNG0", "FGT", "fenix", "FUM", "FRDS", "FROZEN", "GalaxyTV", "GalaxyRG",
    "GalaxyRG265", "GERMini", "Grym", "GrymLegacy", "HAiKU", "HD2DVD", "HDTime", "Hi10", "HiDt", "HiQVE", "ION10", "iPlanet",
    "INFINITY", "JacobSwaggedUp", "JIVE", "Judas", "KiNGDOM", "KONTRAST", "LAMA", "Leffe", "LiGaS", "LOAD", "Lootera",
    "LycanHD", "MeGusta",
    "MezRips", "mHD", "Mr.Deadpool", "mSD", "NemDiggers", "neoHEVC", "NeXus", "NhaNc3", "nHD", "nikt0", "nSD",
    "NOIVTC", "pahe.in", "PlaySD", "playXD", "PRODJi", "ProRes", "project-gxs", "PSA", "QaS", "Ranger", "RAPiDCOWS",
    "RARBG", "Raze", "RCDiVX", "RDN", "Reaktor", "REsuRRecTioN", "RMTeam", "ROBOTS", "rubix", "SANTi", "SHUTTERSHIT",
    "SM737", "SpaceFish", "SPASM", "SSA", "TBS", "Telly", "Tenrai-Sensei", "TERMiNAL", "TGx", "TM", "topaz", "ToVaR",
    "TSP", "TSPxL", "UnKn0wn", "URANiME", "UTOPIA", "UTR", "VipapkSudios", "ViSION", "WAF", "Wardevil", "XM7X7", "x0r", "xRed", "XS",
    "YAWNTiC", "YAWNiX", "YakuboEncodes", "YIFY", "YTS", "YuiSubs", "ZKBL", "ZmN", "ZMNT",
)
OE = Tracker(id="oe", nombre="OnlyEncodes+", url="https://onlyencodes.cc", plataforma="unit3d", prefijo_ajustes="oe",
             uploadrr="OE", language_rules=ENGLISH_RULES, naming=NAMING_UPLOADRR,
             hosts_imagen=("imgbox", "fastpic", "imgbb", "lensdump", "ptscreens", "onlyimage", "imghost"),
             banned_groups=_OE_BANNED, group_required_types=("encode",), has_requests_api=False)  # NOGRP only with the staff's permission
RF = Tracker(id="rf", nombre="ReelFliX", url="https://reelflix.cc", plataforma="unit3d", prefijo_ajustes="rf",
             uploadrr="RF", language_rules=ENGLISH_RULES, naming=NAMING_UPLOADRR, movies_only=True)
# InfinityHD's banned groups (its wikis/5, read 2026-12-11). EVO (allowed for WEB-DL only) and MT/MTeam (allowed for
# Full Disc only) are left out: the exceptions are not modelled.
_IHD_BANNED = (
    "24xHD", "41RGB", "4K4U", "afm72", "AOC", "AROMA", "aXXo", "AZAZE", "BARC0DE", "BAUCKLEY", "BdC", "beAst",
    "BEN THE MEN", "Ben The-Men", "BHDStudio", "BONE", "BRiNK", "BTM", "C1NEM4", "C4K", "CDDHD", "Celdra", "CHAOS",
    "CHD", "CHX", "CiNE", "COLLECTiVE", "CREATiVE24", "CrEwSaDe", "CTFOH", "d3g", "DDR", "DepraveD", "DNL", "DRX",
    "EPiC", "EuReKA", "FaNGDiNG0", "Feranki1980", "FGT", "flower", "FMD", "FRDS", "FreetheFish", "FZHD", "GalaxyRG",
    "GalaxyTV", "Garshasp", "GHD", "GHOSTS", "GPTHD", "HDHUB4U", "HDS", "HDT", "HDTime", "HDWinG", "HiQVE", "iNTENSO",
    "iPlanet", "ION10", "iVy", "jennaortegaUHD", "JFF", "Joy", "KC", "KiNGDOM", "KIRA", "L0SERNIGHT", "LAMA", "Leffe",
    "Liber8", "LiGaS", "LUCY", "MarkII", "MeGusta", "Mesc", "mHD", "mSD", "MySiLU", "NaNi", "NhaNc3", "nHD", "nikt0",
    "nSD", "OFT", "Pahe", "PATOMiEL", "PRODJi", "PSA", "PTNK", "QxR", "r00t", "RARBG", "RDN", "RU4HD", "SANTi",
    "SARTRE", "SasukeducK", "SHD", "ShieldBearer", "Silence", "STUTTERSHIT", "SUNSCREEN", "TBS", "TEKNO3D", "TG",
    "TGx", "Tigole", "TIKO", "TORRENTGALAXY", "VIDEOHOLE", "VISIONPLUSHDR", "VISIONPLUSHDR-X", "VISIONPLUSHDR1000",
    "VXT", "WAF", "WiKi", "WKS", "worldmkv", "x0r", "XLF", "YIFY", "YTS", "YTS.MX", "Zero00", "Zeus",
)
IHD = Tracker(id="ihd", nombre="InfinityHD", url="https://infinityhd.net", plataforma="unit3d", prefijo_ajustes="ihd",
              uploadrr="IHD", language_rules=ENGLISH_RULES, naming=NAMING_UPLOADRR, min_resolution=1080,
              banned_groups=_IHD_BANNED)

# Lat-Team: Latino-speaking, the original audio plus the Latino dub (LATIN_RULES).
LT = Tracker(id="lt", nombre="Lat-Team", url="https://lat-team.com", plataforma="unit3d", prefijo_ajustes="lt",
             uploadrr="LT", language_rules=LATIN_RULES, naming=NAMING_UPLOADRR, banned_groups=("EVO", "BTM", "ZAX"),
             ids_checked=False)  # read from its search filters: its upload form answered 403

TRACKERS: dict[str, Tracker] = {t.id: t for t in (EMU, NOBS, MNV, TTR, LT, DARK, OE, RF, IHD)}

# El de las filas de antes de que hubiera varios, y el de toda llamada que aún no dice cuál.
POR_DEFECTO = EMU.id


def obtener(tracker_id: str) -> Tracker:
    """El tracker con ese id; un id desconocido es un error de programación, no un dato que se pueda callar."""
    try:
        return TRACKERS[tracker_id]
    except KeyError:
        raise ValueError(f"Tracker desconocido: {tracker_id!r}") from None


def nombre_de(uploadrr: str) -> str:
    """El nombre que ve el usuario del tracker con ese nombre en Uploadrr (EMU, NOBS…); si no se conoce, el
    mismo código."""
    return next((t.nombre for t in TRACKERS.values() if t.uploadrr == uploadrr), uploadrr)


def tiene_clave(conn, tracker: Tracker) -> bool:
    """Si su clave de API está puesta en Configuración (`<prefijo>.api_key`)."""
    from .settings import ajuste_de_tracker  # settings importa este módulo: aquí, no arriba
    return bool((ajuste_de_tracker(conn, "api_key", tracker.id) or "").strip())


def with_key(conn) -> list[Tracker]:
    """The trackers whose account the app can read: eMuwarez always, the others with their key set. Unlike para_subir,
    a tracker whose ids are not checked yet is here, so its existing uploads keep being read."""
    return [t for t in TRACKERS.values() if t is EMU or tiene_clave(conn, t)]


def para_subir(conn) -> list[Tracker]:
    """Los trackers a los que se puede subir ahora: eMuwarez siempre (sin su clave, la subida lo dice como siempre) y
    los demás solo con su clave puesta y sus ids comprobados (`ids_checked`)."""
    return [t for t in with_key(conn) if t.ids_checked]


def motivo_para_no_subir(conn, tracker_id: str) -> str | None:
    """None si se puede crear una subida a ese tracker; si no, por qué (para el usuario)."""
    tracker = TRACKERS.get(tracker_id)
    if tracker is None:
        return t("Tracker desconocido: {tracker}.", tracker=repr(tracker_id))
    if not tracker.ids_checked:
        return t("Todavía no se sube a {nombre}: faltan por comprobar los ids de su formulario de subida.",
                 nombre=tracker.nombre)
    if tracker is not EMU and not tiene_clave(conn, tracker):
        return t("Falta la clave de API de {nombre}: ponla en Configuración → Otros trackers.", nombre=tracker.nombre)
    return None


__all__ = ["Tracker", "EMU_RULES", "SPANISH_RULES", "ENGLISH_RULES", "LATIN_RULES", "NAMING_EMU", "NAMING_UPLOADRR", "EMU", "NOBS", "MNV", "TTR", "LT", "DARK", "OE", "RF", "IHD", "TRACKERS", "POR_DEFECTO", "obtener", "tiene_clave", "with_key", "para_subir",
           "motivo_para_no_subir"]
