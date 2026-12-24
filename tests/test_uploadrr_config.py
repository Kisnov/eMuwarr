"""Los editores de líneas del config.yaml de Uploadrr y el config que se prepara para cada subida.

Cada test trabaja bajo tmp_path: nada toca una instalación real de Uploadrr/.
"""
from __future__ import annotations

import pathlib

import pytest
import yaml

from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key, get_child_inline_mapping, set_block_key, set_child_inline_mapping
from emuwarez_uploadrr.services.uploadrr_config import (
    FIRMA_ACTUAL,
    FIRMA_ANONIMA,
    FIRMAS_ANTERIORES,
    QBIT_CLIENT_KEY,
    SCREENS_API_KEY_HOSTS,
    read_config_lines,
    stage_emu_config,
    stage_firma_actual,
    stage_image_hosts,
    stage_qbittorrent_config,
    stage_tmdb_key,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_read_config_lines_missing_file_returns_empty(tmp_path):
    assert read_config_lines(tmp_path / "config.yaml") == []


def test_stage_tmdb_key_sets_default_tmdb():
    lines = ["DEFAULT:", "  other: 1"]
    staged, message = stage_tmdb_key(lines, "TMDB_REAL_KEY")
    assert "TMDB_REAL_KEY" in "\n".join(staged)
    assert "creado" in message or "actualizado" in message


@pytest.mark.parametrize("written", ["img_size", "'img_size'", '"img_size"'])
def test_a_quoted_key_is_read_and_replaced(written):
    """Written a second time, the old one would win: YAML keeps the last."""
    lines = ["DEFAULT:", f"  {written}: 500", "  img_size_other: 1"]
    assert get_block_key(lines, "DEFAULT", "img_size") == "500"
    set_block_key(lines, "DEFAULT", "img_size", "350")
    assert yaml.safe_load("\n".join(lines)) == {"DEFAULT": {"img_size": 350, "img_size_other": 1}}
    assert len(lines) == 3


@pytest.mark.parametrize("written", ["qbit", '"qbit"'])
def test_a_qbittorrent_entry_with_one_option_per_line_keeps_them(written):
    """It was read as empty and written over: qBittorrent lost its path mapping."""
    text = "\n".join([
        "TORRENT_CLIENTS:", f"  {written}:  # mine", "    torrent_client: qbit", "    qbit_url: http://old  # home",
        "    # the NAS sees another path", "    'local_path': '/data, all'", "    remote_path: /volume1/data#1",
        "    automatic_management_paths:  # folders", "      - /a", "      - '/b'", "    VERIFY_WEBUI_CERTIFICATE: false",
        "    content_layout:", "    qbit_cat:  # none", "  other: {a: 1}"])
    before = yaml.safe_load(text)["TORRENT_CLIENTS"]
    assert get_child_inline_mapping(text.splitlines(), "TORRENT_CLIENTS", "qbit") == {
        k: v for k, v in before["qbit"].items() if v is not None}
    staged, _ = stage_qbittorrent_config(text.splitlines(), url="http://new:8080", username="u", password="p")
    after = yaml.safe_load("\n".join(staged))["TORRENT_CLIENTS"]
    kept = ("local_path", "remote_path", "automatic_management_paths", "VERIFY_WEBUI_CERTIFICATE")
    assert {k: after["qbit"][k] for k in kept} == {k: before["qbit"][k] for k in kept}
    assert after["qbit"]["qbit_url"] == "http://new" and after["other"] == {"a": 1}


def test_a_nested_mapping_in_an_entry_is_not_guessed():
    lines = ["TORRENT_CLIENTS:", "  qbit:", "    a:", "      b: 1"]
    assert get_child_inline_mapping(lines, "TORRENT_CLIENTS", "qbit") == {}


@pytest.mark.parametrize("written", ["client", "'client'", '"client"'])
def test_a_quoted_child_is_read_and_replaced(written):
    lines = ["TORRENT_CLIENTS:", "  other: {a: 1}", f"  {written}: {{url: old}}"]
    assert get_child_inline_mapping(lines, "TORRENT_CLIENTS", "client") == {"url": "old"}
    set_child_inline_mapping(lines, "TORRENT_CLIENTS", "client", {"url": "new"})
    assert yaml.safe_load("\n".join(lines)) == {"TORRENT_CLIENTS": {"other": {"a": 1}, "client": {"url": "new"}}}
    assert len(lines) == 3


def test_stage_tmdb_key_does_not_mutate_original_lines():
    lines = ["DEFAULT:", "  tmdb: 'old'"]
    staged, _ = stage_tmdb_key(lines, "new_key")
    assert lines == ["DEFAULT:", "  tmdb: 'old'"]
    assert "new_key" in "\n".join(staged) and "old" not in "\n".join(staged)


def test_stage_emu_config_sets_api_key_and_anon():
    lines: list[str] = []
    staged, message = stage_emu_config(lines, api_key="EMU_REAL_KEY", anon=True)
    text = "\n".join(staged)
    assert "EMU_REAL_KEY" in text
    assert "anon: True" in text or "anon: true" in text.lower()


def test_stage_image_hosts_sets_ordered_img_hosts_list():
    lines = ["SCREENS:", "  img_hosts: [imgbox]"]
    staged, message = stage_image_hosts(lines, img_hosts=["pixhost", "imgbb", "imgbox"])
    text = "\n".join(staged)
    assert "img_hosts: [pixhost, imgbb, imgbox]" in text
    assert "creado" in message or "actualizado" in message


def test_stage_image_hosts_sets_api_keys_inline_mapping():
    lines: list[str] = []
    staged, _ = stage_image_hosts(lines, api_keys={"imgbb": "IMGBB_REAL_KEY", "lensdump": "LENSDUMP_REAL_KEY"})
    text = "\n".join(staged)
    assert "IMGBB_REAL_KEY" in text
    assert "LENSDUMP_REAL_KEY" in text
    assert "API_KEYS" in text


def test_stage_image_hosts_skips_untouched_sections_when_nothing_given():
    lines = ["SCREENS:", "  img_hosts: [imgbox]"]
    staged, message = stage_image_hosts(lines)
    assert staged == lines
    assert message == "SCREENS sin cambios"


def test_stage_image_hosts_only_stages_hosts_that_take_a_key():
    """imghost.dev estaba excluido suponiendo que su clave iba en otro bloque
    del config del fork. Es un CheveretoTemplate como los demás y lee
    SCREENS.API_KEYS, así que sin ella revienta."""
    assert "imghost" in SCREENS_API_KEY_HOSTS
    # Los que no llevan clave no se cuelan.
    assert "imgbox" not in SCREENS_API_KEY_HOSTS


def test_stage_qbittorrent_config_sets_credentials_and_default_client():
    lines: list[str] = []
    staged, message = stage_qbittorrent_config(
        lines, url="http://192.168.1.10:8080", username="admin", password="secret",
    )
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapping["qbit_url"] == "http://192.168.1.10"
    assert mapping["qbit_port"] == "8080"
    assert mapping["qbit_user"] == "admin"
    assert mapping["qbit_pass"] == "secret"
    assert mapping["torrent_client"] == "qbit"
    text = "\n".join(staged)
    assert "default_torrent_client: 'qbit'" in text
    assert "creado" in message or "actualizado" in message


def test_stage_qbittorrent_config_overrides_stale_default_torrent_client():
    # Confirmed against the fork's own bundled example config.yaml: it ships
    # with "watch", not "qbit" — this is the actual bug that made a job
    # finish "successfully" while silently never touching qBittorrent's API.
    lines = ["DEFAULT:", "  default_torrent_client: watch"]
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")
    text = "\n".join(staged)
    assert "default_torrent_client: watch" not in text
    assert "default_torrent_client: 'qbit'" in text


def test_stage_qbittorrent_config_preserves_unmanaged_existing_keys(tmp_path):
    # torrent_storage_dir/content_layout/enable_search aren't fields we
    # manage — overwriting the whole inline mapping wholesale would silently
    # wipe out whatever the user (or the fork's own template) already had
    # configured there.
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'enable_search': True, 'qbit_url': 'http://old', "
        f"'torrent_storage_dir': '{tmp_path.as_posix()}', 'content_layout': 'Original'}}",
    ]
    staged, _ = stage_qbittorrent_config(lines, url="http://new:9090", username="u2", password="p2")
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapping["qbit_url"] == "http://new"
    assert mapping["enable_search"] is True
    assert mapping["torrent_storage_dir"] == tmp_path.as_posix()
    assert mapping["content_layout"] == "Original"


def test_stage_qbittorrent_config_drops_a_storage_dir_that_does_not_exist():
    """El config de ejemplo del fork trae una ruta de macOS y cada subida
    acababa con "Invalid torrent_storage_dir path" en rojo. Si la carpeta no
    existe no hay .torrent que reutilizar, y buscar en qBittorrent tampoco
    sirve de nada."""
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'enable_search': True, "
        "'torrent_storage_dir': '/Users/example/Library/Application Support/qBittorrent/BT_backup', "
        "'content_layout': 'Original'}",
    ]
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert "torrent_storage_dir" not in mapping
    assert mapping["enable_search"] is False
    assert mapping["content_layout"] == "Original"


def test_stage_qbittorrent_config_resolves_a_relative_storage_dir_against_uploadrr(tmp_path):
    """El fork corre con cwd en su carpeta, así que una ruta relativa se
    comprueba contra ella y no contra la carpeta de la app."""
    (tmp_path / "BT_backup").mkdir()
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'enable_search': True, 'torrent_storage_dir': 'BT_backup'}",
    ]
    staged, _ = stage_qbittorrent_config(
        lines, url="http://x:8080", username="u", password="p", base_dir=str(tmp_path),
    )
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapping["torrent_storage_dir"] == "BT_backup"
    assert mapping["enable_search"] is True


def test_stage_qbittorrent_config_treats_an_unreadable_storage_dir_as_missing(monkeypatch):
    """Si comprobar la carpeta da error (sin permisos), se trata como que no
    está en vez de tumbar el staging entero."""
    llamadas = []

    def sin_permiso(*args, **kwargs):
        llamadas.append(args)
        raise PermissionError("denegado")

    monkeypatch.setattr("os.stat", sin_permiso)
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'enable_search': True, 'torrent_storage_dir': '/protegida/BT_backup'}",
    ]
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert "torrent_storage_dir" not in mapping
    assert mapping["enable_search"] is False
    # Que de verdad se llegó a mirar la carpeta, no que se saltó la comprobación.
    assert llamadas


def test_get_child_inline_mapping_returns_empty_when_absent():
    assert get_child_inline_mapping([], "TORRENT_CLIENTS", "qbit") == {}


def test_never_touches_real_uploadrr_path(tmp_path):
    """Structural guard: config_path is always caller-supplied (tmp_path in
    tests) — nothing in this module hardcodes or defaults to a real
    Uploadrr/ install path."""
    import emuwarez_uploadrr.services.uploadrr_config as mod
    import inspect

    source = inspect.getsource(mod)
    assert "uploadrr_dir(" not in source
    assert "Uploadrr/data/config.yaml" not in source


def test_stage_qbittorrent_splits_the_url_the_way_the_fork_expects():
    """La app guarda una sola url con el puerto dentro; el cliente qBittorrent
    del fork quiere host y puerto en dos claves (src/clients.py:
    host=qbit_url, port=qbit_port)."""
    from emuwarez_uploadrr.services.uploadrr_config import stage_qbittorrent_config
    from emuwarez_uploadrr.services.uploadrr_yaml import get_child_inline_mapping
    lines = ["TORRENT_CLIENTS:", "  qbit: {'torrent_client': 'qbit'}"]
    staged, _ = stage_qbittorrent_config(
        lines, url="http://192.168.0.136:8082", username="u", password="p")
    m = get_child_inline_mapping(staged, "TORRENT_CLIENTS", "qbit")
    assert m["qbit_url"] == "http://192.168.0.136"
    assert m["qbit_port"] == "8082"


def test_stage_qbittorrent_writes_the_tag_the_fork_reads():
    """qbit_tag es la clave que el fork aplica al torrent (clients.py:634)."""
    from emuwarez_uploadrr.services.uploadrr_config import stage_qbittorrent_config
    from emuwarez_uploadrr.services.uploadrr_yaml import get_child_inline_mapping
    lines = ["TORRENT_CLIENTS:", "  qbit: {'torrent_client': 'qbit'}"]
    staged, _ = stage_qbittorrent_config(
        lines, url="http://h:1", username="u", password="p", tag="Subidas")
    assert get_child_inline_mapping(staged, "TORRENT_CLIENTS", "qbit")["qbit_tag"] == "Subidas"


def test_clearing_the_tag_removes_it_from_the_fork_config():
    """Vaciar el campo en Ajustes tiene que quitar la etiqueta de verdad, no
    dejar la anterior puesta para siempre."""
    from emuwarez_uploadrr.services.uploadrr_config import stage_qbittorrent_config
    from emuwarez_uploadrr.services.uploadrr_yaml import get_child_inline_mapping
    lines = ["TORRENT_CLIENTS:", "  qbit: {'torrent_client': 'qbit', 'qbit_tag': 'Vieja'}"]
    for tag in ("", None, "   "):
        staged, _ = stage_qbittorrent_config(
            lines, url="http://h:1", username="u", password="p", tag=tag)
        assert "qbit_tag" not in get_child_inline_mapping(staged, "TORRENT_CLIENTS", "qbit")


def test_stage_add_logo_writes_the_key_the_fork_reads():
    """DEFAULT.add_logo es lo que mira src/utils/descgen.py del fork para
    incrustar el logo en la descripción."""
    from emuwarez_uploadrr.services.uploadrr_config import stage_add_logo
    from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key
    lines = ["DEFAULT:", "  tmdb: xxx", "  add_logo: true"]
    for enabled, expected in ((False, "false"), (True, "true")):
        staged, _ = stage_add_logo(lines, enabled)
        assert get_block_key(staged, "DEFAULT", "add_logo") == expected


def test_stage_add_logo_creates_the_key_when_the_config_lacks_it():
    from emuwarez_uploadrr.services.uploadrr_config import stage_add_logo
    from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key
    staged, _ = stage_add_logo(["DEFAULT:", "  tmdb: xxx"], False)
    assert get_block_key(staged, "DEFAULT", "add_logo") == "false"


def test_stage_per_episode_screens_leaves_only_the_first_episode_by_default():
    """SCREENS.per_episode a 0 es lo que hace que el fork solo capture el primer
    capítulo de un pack; con todos se respeta el valor del config."""
    from emuwarez_uploadrr.services.uploadrr_config import stage_per_episode_screens
    from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key
    lines = ["SCREENS:", "  per_episode: 3 # for tv will take x screens for every episode"]
    staged, _ = stage_per_episode_screens(lines, False)
    assert get_block_key(staged, "SCREENS", "per_episode") == "0"
    staged, _ = stage_per_episode_screens(lines, True)
    assert staged == lines


def test_la_subida_captura_solo_el_primer_capitulo_salvo_que_se_pida(tmp_path, monkeypatch):
    base = "DEFAULT:\n  tmdb: ''\nSCREENS:\n  per_episode: 3\n"
    assert _per_episode(_preparar(tmp_path, monkeypatch, base)) == "0"

    _poner_ajuste("emu.per_episode_screens", "true")
    assert _per_episode(_preparar(tmp_path, monkeypatch, base, job_id=2)) == "3"


@pytest.mark.parametrize("tracker, logo, per_episode, width", [
    ("emu", "true", "3", "500"),
    ("oe", "false", "0", "500"),  # neither the title logo nor the other episodes' screenshots, whatever the settings
    ("dark", "true", "3", "350"),
    ("gone", "true", "3", "500"),  # a tracker without a file keeps the settings
])
def test_the_trackers_description_rules_win_over_the_settings(tmp_path, monkeypatch, tracker, logo, per_episode, width):
    from emuwarez_uploadrr.database import connect, init_db
    conn = connect()
    init_db(conn)
    conn.execute("INSERT INTO upload_jobs (id, title, path, tracker, status) VALUES (1, 'Peli', '/m/a.mkv', ?, 'queued')", (tracker,))
    conn.commit()
    conn.close()
    _poner_ajuste("emu.per_episode_screens", "true")
    lines = read_config_lines(_preparar(
        tmp_path, monkeypatch, "DEFAULT:\n  tmdb: ''\n  img_size: 500\nSCREENS:\n  per_episode: 3\n"))
    assert get_block_key(lines, "DEFAULT", "add_logo") == logo
    assert get_block_key(lines, "SCREENS", "per_episode") == per_episode
    assert get_block_key(lines, "DEFAULT", "img_size") == width


def test_la_subida_no_se_prepara_sin_proveedores_de_imagenes(tmp_path, monkeypatch):
    """Si el usuario quita todos los proveedores entre la comprobación previa y el lanzamiento, Uploadrr no arranca
    con los de su propio config.yaml: el trabajo falla con el motivo y no se escribe nada."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.upload_execution import config as ue
    from emuwarez_uploadrr.services.image_hosts import set_config
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("DEFAULT:\n  tmdb: ''\nSCREENS:\n  img_hosts: [imgbox]\n", encoding="utf-8")
    monkeypatch.setattr(ue, "append_upload_log", lambda *a, **k: None)
    conn = connect()
    init_db(conn)
    set_config(conn, [], {})
    conn.commit()
    conn.close()
    ruta = tmp_path / "subida.yaml"
    with pytest.raises(ue.ConfigNoPreparada, match="proveedor de imágenes"):
        ue.preparar_config_de_la_subida(1, str(tmp_path / "Uploadrr"), ruta)
    assert not ruta.exists()
    assert "img_hosts: [imgbox]" in config.read_text(encoding="utf-8")


def test_every_host_that_needs_a_key_gets_it_staged():
    """La lista de claves que se escriben en el config del fork estaba puesta a
    mano y se quedó en cinco: hamster e imghost.dev también necesitan clave y
    no estaban. Configurabas la suya en Ajustes, se guardaba, y la subida
    fallaba igual porque nunca llegaba allí.

    Derivarla de IMAGE_HOSTS lo arregla; este test es lo que impide que vuelva
    a separarse cuando se añada el octavo proveedor."""
    from emuwarez_uploadrr.services.uploadrr_config import SCREENS_API_KEY_HOSTS
    from emuwarez_uploadrr.services.image_hosts import IMAGE_HOSTS
    esperados = {h["id"] for h in IMAGE_HOSTS if h["needs_key"]}
    assert set(SCREENS_API_KEY_HOSTS) == esperados
    # Y ninguno de los que NO necesitan clave se cuela.
    assert not (set(SCREENS_API_KEY_HOSTS) & {h["id"] for h in IMAGE_HOSTS if not h["needs_key"]})


def test_stage_qbittorrent_config_with_qui_only():
    """Con el proxy de qui no hacen falta url ni credenciales: Uploadrr habla por qui."""
    lines = ["DEFAULT:", "  default_torrent_client: watch"]
    staged, _ = stage_qbittorrent_config(lines, qui_proxy_url=" http://qui:7476/proxy/clave ")
    mapping = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapping["qui_proxy_url"] == "http://qui:7476/proxy/clave"
    assert "qbit_url" not in mapping and "qbit_pass" not in mapping
    assert "default_torrent_client: 'qbit'" in "\n".join(staged)


def test_stage_qbittorrent_config_without_qui_drops_a_previous_one():
    lines = ["TORRENT_CLIENTS:", "  qbit: {'torrent_client': 'qbit', 'qui_proxy_url': 'http://qui/proxy/vieja'}"]
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")
    assert "qui_proxy_url" not in get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)


# --- EJEC-1: contraseñas y claves con caracteres que YAML trata aparte --------

_VALORES_DIFICILES = [
    "a\\b", "\\", "\\\\", "it's \"q\"", "'", "''", "tab\taqui", "con # almohadilla",
    "con: dos puntos", "llaves } { y , comas [ ]", "ñandú", "  con espacios  ", "true", "123",
    "dos\nlineas", "retorno\r\ny tab\t", "control\x01", "\x7f", "nel\x85", "separador\u2028", "mezcla \"q\" \n \\ '",
]


@pytest.mark.parametrize("valor", _VALORES_DIFICILES, ids=repr)
def test_la_contrasena_de_qbittorrent_se_lee_igual_que_se_escribio(valor):
    """repr() de Python escapaba con la barra invertida (que YAML no entiende
    entre comillas simples): una contraseña con ella se leía mal, y con las dos
    comillas el config.yaml no se podía leer."""
    staged, _ = stage_qbittorrent_config([], url="http://x:8080", username=valor, password=valor)

    cargado = yaml.safe_load("\n".join(staged))["TORRENT_CLIENTS"][QBIT_CLIENT_KEY]
    assert cargado["qbit_pass"] == valor
    assert cargado["qbit_user"] == valor
    assert cargado["enable_search"] is False
    mapa = get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapa["qbit_pass"] == valor and mapa["qbit_user"] == valor


@pytest.mark.parametrize("valor", _VALORES_DIFICILES, ids=repr)
def test_la_clave_de_un_host_de_imagenes_se_lee_igual_que_se_escribio(valor):
    staged, _ = stage_image_hosts([], api_keys={"imgbb": valor, "ptpimg": "otra"})

    assert yaml.safe_load("\n".join(staged))["SCREENS"]["API_KEYS"] == {"imgbb": valor, "ptpimg": "otra"}


def test_las_listas_de_un_cliente_sobreviven_al_staging():
    """Uploadrr acepta una lista en automatic_management_paths: perderla (o
    convertirla en una cadena) se llevaba por delante el resto de la entrada."""
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'automatic_management_paths': ['/data/tv', '/data/mo vies', 'it''s'], "
        "'content_layout': 'Original'}",
    ]
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")

    cargado = yaml.safe_load("\n".join(staged))["TORRENT_CLIENTS"][QBIT_CLIENT_KEY]
    assert cargado["automatic_management_paths"] == ["/data/tv", "/data/mo vies", "it's"]
    assert cargado["content_layout"] == "Original"
    assert cargado["qbit_pass"] == "p"
    assert get_child_inline_mapping(staged, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)["automatic_management_paths"] == [
        "/data/tv", "/data/mo vies", "it's"]


def test_las_palabras_booleanas_de_yaml_11_se_leen_como_booleanos():
    """PyYAML (el que lee Uploadrr) toma `no` como False: guardarlo como la
    cadena 'no' dejaba la verificación del certificado activa."""
    lines = ["TORRENT_CLIENTS:", "  qbit: {VERIFY_WEBUI_CERTIFICATE: no, enable_search: Yes, other: off, on: 'no'}"]
    mapa = get_child_inline_mapping(lines, "TORRENT_CLIENTS", QBIT_CLIENT_KEY)
    assert mapa == {"VERIFY_WEBUI_CERTIFICATE": False, "enable_search": True, "other": False, "on": "no"}


def test_lo_que_pyyaml_lee_de_una_entrada_existente_es_lo_que_se_reescribe():
    """Escapes de comillas dobles de YAML que no son los de Python (la barra
    escapada, el guion bajo) y enteros con ceros delante (`08` es una cadena,
    `7` un entero): el valor y su tipo tienen que ser los mismos que ve Uploadrr
    al releer el config."""
    lines = [
        "TORRENT_CLIENTS:",
        '  qbit: {automatic_management_paths: ["\\/data\\/tv", "a\\_b\\Nc", \'/data/it\'\'s\'], '
        "qbit_port: 8080, ceros: [08, 7, 0, -3], decimal: 1.5, texto: 08, nulos: [none, None, null, Null, ~], otra: none}",
    ]
    original = yaml.safe_load("\n".join(lines))["TORRENT_CLIENTS"][QBIT_CLIENT_KEY]

    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")

    cargado = yaml.safe_load("\n".join(staged))["TORRENT_CLIENTS"][QBIT_CLIENT_KEY]
    for clave in ("automatic_management_paths", "ceros", "decimal", "texto", "nulos", "otra"):
        assert cargado[clave] == original[clave], clave
        assert type(cargado[clave]) is type(original[clave]), clave
    assert cargado["ceros"] == ["08", 7, 0, -3]
    assert cargado["nulos"] == ["none", "None", None, None, None]  # `none` es una cadena, no null
    assert cargado["automatic_management_paths"][0] == "/data/tv"


def test_el_config_de_ejemplo_del_fork_se_sigue_leyendo():
    lines = [
        "TORRENT_CLIENTS:",
        "  qbit: {'torrent_client': 'qbit', 'enable_search': True, 'qbit_url': 'http://127.0.0.1', "
        "'qbit_port': '8080', 'content_layout': 'Original', 'VERIFY_WEBUI_CERTIFICATE': False} # un comentario",
    ]
    assert get_child_inline_mapping(lines, "TORRENT_CLIENTS", "qbit") == {
        "torrent_client": "qbit", "enable_search": True, "qbit_url": "http://127.0.0.1",
        "qbit_port": "8080", "content_layout": "Original", "VERIFY_WEBUI_CERTIFICATE": False,
    }


# --- El config de cada subida: preparar_config_de_la_subida ------------------

def _poner_ajuste(clave, valor):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services.settings import set_setting
    conn = connect()
    init_db(conn)
    set_setting(conn, clave, valor)
    conn.commit()
    conn.close()


def _per_episode(config):
    return get_block_key(read_config_lines(config), "SCREENS", "per_episode")


def _preparar(tmp_path, monkeypatch, texto, job_id=1):
    """Prepara el config de una subida con config.yaml = `texto`; devuelve su ruta (el config.yaml no cambia)."""
    from emuwarez_uploadrr.services.upload_execution import config as ue
    config = tmp_path / "Uploadrr" / "data" / "config.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(texto, encoding="utf-8")
    monkeypatch.setattr(ue, "append_upload_log", lambda *a, **k: None)
    ruta = tmp_path / "subida.yaml"
    ue.preparar_config_de_la_subida(job_id, str(tmp_path / "Uploadrr"), ruta)
    assert config.read_text(encoding="utf-8") == texto
    assert [p.name for p in config.parent.iterdir()] == ["config.yaml"]
    return ruta


def test_stage_keep_quiet_off_replaces_a_true_and_creates_a_missing_key():
    from emuwarez_uploadrr.services.uploadrr_config import stage_keep_quiet_off
    from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key
    staged, _ = stage_keep_quiet_off(["AUTO:", "  keep_quiet: true # silencio"])
    assert get_block_key(staged, "AUTO", "keep_quiet") == "false"
    staged, _ = stage_keep_quiet_off(["DEFAULT:", "  tmdb: x"])
    assert get_block_key(staged, "AUTO", "keep_quiet") == "false"


def test_la_subida_fuerza_keep_quiet_off(tmp_path, monkeypatch):
    ruta = _preparar(tmp_path, monkeypatch, "AUTO:\n  keep_quiet: true\n")
    assert get_block_key(read_config_lines(ruta), "AUTO", "keep_quiet") == "false"


@pytest.mark.parametrize("anterior", list(FIRMAS_ANTERIORES))
def test_cada_firma_de_serie_anterior_pasa_a_la_actual_y_una_propia_no_se_toca(anterior):
    actual = FIRMAS_ANTERIORES[anterior]
    template = r'  signature: "\n[center][img=400]{}[/img][/center]"'
    staged, _ = stage_firma_actual(["SIGNATURES:", template.format(anterior)])
    assert actual in staged[1] and anterior not in staged[1]
    assert "[url=https://github.com/Kisnov/eMuwarr]" in staged[1]
    assert stage_firma_actual(staged)[0] == staged


@pytest.mark.parametrize("lines", [
    [],
    ["# Config without descriptions", "DEFAULT:", "  add_logo: false", "TRACKERS:", "  EMU: {}"],
])
def test_signature_job_creates_a_properly_nested_block_if_missing(lines):
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    original = yaml.safe_load("\n".join(lines)) or {}
    for tracker, personal, expected in [
        ("EMU", False, None),
        ("EMU", True, {"_job_signature": {
            "tracker": "EMU", "value": "Uploaded with eMuwarr", "fallback": "Uploaded with eMuwarr",
            "stock": FIRMA_ACTUAL, "legacy_stock": list(FIRMAS_ANTERIORES), "selection": "default",
        }}),
        ("NOBS", False, {"use_global_sigs": None}),
    ]:
        staged = stage_job_signature(lines, tracker, personal=personal)
        parsed = yaml.safe_load("\n".join(staged)) or {}
        assert parsed.pop("SIGNATURES", None) == expected
        assert parsed == original


def test_signature_job_keeps_four_space_indentation_and_ignores_nested_values():
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    old = next(iter(FIRMAS_ANTERIORES))
    footer = f'[img=400]{old}[/img]'
    lines = ["SIGNATURES:", "    # Existing custom indentation", "    use_global_sigs: no",
             f'    signature: "{footer}"', "    other:", f'        signature: "{footer}"',
             "    mode_NOBS: text"]
    staged = stage_job_signature(lines, "NOBS")
    sigs = yaml.safe_load("\n".join(staged))["SIGNATURES"]
    assert FIRMA_ACTUAL in sigs["signature"]
    assert sigs["other"]["signature"] == footer
    assert sigs["use_global_sigs"] is None
    assert sigs["_job_signature"]["selection"] == "false"


def test_legacy_anonymous_signature_keeps_its_existing_migration():
    old = r'  anon_signature: "\n[center][url=https://codeberg.org/CvT/Uploadrr][img=40]https://i.ibb.co/n0jF73x/hacker.png[/img][/url][/center]"'
    staged, _ = stage_firma_actual(["SIGNATURES:", old])
    assert staged[1] == rf'  anon_signature: "\n[center][url=https://github.com/Kisnov/eMuwarr][img=40]{FIRMA_ANONIMA}[/img][/url][/center]"'


def test_custom_signatures_can_reuse_a_stock_image_or_link(tmp_path, monkeypatch):
    old = "https://raw.githubusercontent.com/Kisnov/eMuwarr/59ea09279dad6e04523e1cd7c8de6fa03e681c22/docs/firma/emuwarr-firma-animada.webp"
    custom = [
        f'  signature: "[center]Custom [img=400]{old}[/img][/center]"',
        f'  pr_signature: "[url=https://example.org][img=400]{old}[/img][/url]"',
        '  anon_signature: "[url=https://codeberg.org/CvT/Uploadrr]Custom[/url]"',
        f'  # signature: "[img=400]{old}[/img]"',
    ]
    path = _preparar(tmp_path, monkeypatch, "SIGNATURES:\n" + "\n".join(custom) + "\n")
    assert all(line in read_config_lines(path) for line in custom)
    tracker = ["TRACKERS:", "  EMU:", f'    signature: "[img=400]{old}[/img]"']
    assert stage_firma_actual(tracker)[0] == tracker


def test_las_firmas_de_serie_ya_no_estan_en_imgbb():
    # imgbb va detrás de Cloudflare: en España los bloqueos de LaLiga lo tiran en días de partido.
    for url in (FIRMA_ACTUAL, FIRMA_ANONIMA):
        assert url.startswith("https://raw.githubusercontent.com/Kisnov/eMuwarr/")
        ruta = REPO_ROOT / url.split("/", 6)[6]
        assert ruta.is_file(), ruta
    ejemplo = (REPO_ROOT / "uploadrr" / "data" / "backup" / "example_config.yaml").read_text(encoding="utf-8")
    assert "i.ibb.co" not in ejemplo.split("SIGNATURES:", 1)[1].split("\n\n", 1)[0]
    assert FIRMA_ACTUAL.endswith("/emuwarr-firma-4-destins.webp")
    assert FIRMA_ACTUAL in ejemplo and FIRMA_ANONIMA in ejemplo


def test_al_preparar_la_subida_la_firma_de_serie_queda_al_dia(tmp_path, monkeypatch):
    anterior = next(iter(FIRMAS_ANTERIORES))
    ruta = _preparar(tmp_path, monkeypatch, f'SIGNATURES:\n  signature: "[img=400]{anterior}[/img]"\n')
    texto = ruta.read_text(encoding="utf-8")
    assert FIRMA_ACTUAL in texto and anterior not in texto


@pytest.mark.parametrize(("tracker", "modo"), [("emu", "default"), ("nobs", "null"), ("mnv", "null")])
def test_la_firma_solo_va_en_las_subidas_a_emuwarez(tmp_path, monkeypatch, tracker, modo):
    from emuwarez_uploadrr.database import connect, init_db
    from tests.test_subida_por_tracker import _peli, _trabajo
    conn = connect()
    init_db(conn)
    job_id = _trabajo(conn, _peli(conn, str(tmp_path / "a.mkv")), tracker=tracker)
    conn.close()
    ruta = _preparar(tmp_path, monkeypatch, "SIGNATURES:\n  use_global_sigs: default\n", job_id=job_id)
    assert get_block_key(read_config_lines(ruta), "SIGNATURES", "use_global_sigs") == modo


def test_stage_anon_off_neutralises_the_config_so_only_the_flag_decides():
    from emuwarez_uploadrr.services.uploadrr_config import stage_anon_off
    lines = ["DEFAULT:", "  always_anon: true", "TRACKERS:", "  EMU:", "    api_key: k", "    anon: true"]
    staged, _ = stage_anon_off(lines)
    assert get_block_key(staged, "DEFAULT", "always_anon") == "false"
    assert "    anon: false" in staged and "    anon: true" not in staged
    assert "    api_key: k" in staged
    staged, _ = stage_anon_off(["DEFAULT:", "  tmdb: x"])
    assert get_block_key(staged, "DEFAULT", "always_anon") == "false"
    assert "    anon: false" in staged


def test_la_subida_fuerza_el_anonimato_apagado(tmp_path, monkeypatch):
    ruta = _preparar(tmp_path, monkeypatch,
                     "DEFAULT:\n  always_anon: true\nTRACKERS:\n  EMU:\n    anon: true\n")
    lines = read_config_lines(ruta)
    assert get_block_key(lines, "DEFAULT", "always_anon") == "false"
    assert "    anon: false" in lines and "    anon: true" not in lines


def test_qbit_configurado_es_la_misma_condicion_para_probar_y_stagear():
    from emuwarez_uploadrr.integrations.qbittorrent import qbit_configurado
    assert qbit_configurado("http://qbit:8080", None)
    assert qbit_configurado("", "http://qui/proxy/k")
    assert not qbit_configurado("  ", None)
    assert not qbit_configurado(None, "")


def test_la_subida_pone_qbit_con_solo_la_url(tmp_path, monkeypatch):
    _poner_ajuste("qbit.url", "http://qbit.local:8080")
    ruta = _preparar(tmp_path, monkeypatch, "DEFAULT:\n  default_torrent_client: watch\n")
    assert get_block_key(read_config_lines(ruta), "DEFAULT", "default_torrent_client") == QBIT_CLIENT_KEY


def test_stage_oxipng_on_activa_oxipng_con_nivel_2():
    from emuwarez_uploadrr.services.uploadrr_config import stage_oxipng_on
    from emuwarez_uploadrr.services.uploadrr_yaml import get_block_key
    staged, _ = stage_oxipng_on(["SCREENS:", "  use_oxipng: false", "  oxipng_level: 4"])
    assert get_block_key(staged, "SCREENS", "use_oxipng") == "true"
    assert get_block_key(staged, "SCREENS", "oxipng_level") == "2"
    staged, _ = stage_oxipng_on(["DEFAULT:", "  tmdb: x"])
    assert get_block_key(staged, "SCREENS", "use_oxipng") == "true"
    assert get_block_key(staged, "SCREENS", "oxipng_level") == "2"


def test_la_subida_fuerza_oxipng(tmp_path, monkeypatch):
    ruta = _preparar(tmp_path, monkeypatch, "SCREENS:\n  use_oxipng: false\n")
    lineas = read_config_lines(ruta)
    assert get_block_key(lineas, "SCREENS", "use_oxipng") == "true"
    assert get_block_key(lineas, "SCREENS", "oxipng_level") == "2"




def test_un_comentario_dentro_del_bloque_del_tracker_no_lo_corta():
    import yaml
    from emuwarez_uploadrr.services.uploadrr_yaml import set_tracker_config
    lines = ["TRACKERS:", "  EMU:", "    api_key: old", "  # nota: otros", "    anon: true", "  BLU:", "    useAPI: true"]
    set_tracker_config(lines, "EMU", api_key="nueva", anon=False)
    leido = yaml.safe_load("\n".join(lines))["TRACKERS"]
    assert leido == {"EMU": {"api_key": "nueva", "anon": False}, "BLU": {"useAPI": True}}
    assert "  # nota: otros" in lines


@pytest.mark.parametrize("texto, tracker", [
    ("TRACKERS:\n    EMU:\n        api_key: old\n    BLU:\n        useAPI: true\n", "EMU"),
    ("TRACKERS: {EMU: {api_key: old}, BLU: {useAPI: true}}\n", "EMU"),
    ("TRACKERS:\n  EMU:\n    api_key: old\n  NOBS: {api_key: old, anon: true}\n", "NOBS"),
    ("TRACKERS:\n  EMU:\n      api_key: old\n      anon: true\n", "EMU"),
    ('TRACKERS:\n  "EMU": {api_key: old, anon: true}\n', "EMU"),
    ('TRACKERS:\n    "EMU":\n        api_key: old\n', "EMU"),
], ids=["sangria-de-4", "trackers-en-una-linea", "tracker-en-una-linea", "claves-con-sangria-de-6",
        "entre-comillas-en-una-linea", "entre-comillas-con-sangria-de-4"])
def test_un_bloque_de_tracker_con_otra_forma_falla_en_vez_de_escribir(texto, tracker):
    from emuwarez_uploadrr.services.uploadrr_yaml import set_tracker_config
    lines = texto.splitlines()
    with pytest.raises(ValueError, match=f"TRACKERS.{tracker} del config.yaml"):
        set_tracker_config(lines, tracker, api_key="nueva", anon=False)
    assert lines == texto.splitlines()


def test_a_quoted_tracker_is_written_in_its_own_block():
    from emuwarez_uploadrr.services.uploadrr_yaml import set_tracker_config
    lines = ["TRACKERS:", '  "EMU":', "    api_key: old", "    anon: true", "  BLU:", "    useAPI: true"]
    set_tracker_config(lines, "EMU", api_key="nueva", anon=False)
    assert yaml.safe_load("\n".join(lines))["TRACKERS"] == {
        "EMU": {"api_key": "nueva", "anon": False}, "BLU": {"useAPI": True}}
    assert len(lines) == 6


def test_una_clave_entre_comillas_se_sustituye_en_vez_de_repetirse():
    """`"anon": true` es YAML válido: sin reconocerla quedaba detrás del `anon: false` nuevo, y se lee el último."""
    import yaml
    from emuwarez_uploadrr.services.uploadrr_yaml import set_tracker_config
    lines = ["TRACKERS:", "  EMU:", "    'api_key': old", '    "anon": true']
    set_tracker_config(lines, "EMU", api_key="nueva", anon=False)
    assert yaml.safe_load("\n".join(lines))["TRACKERS"] == {"EMU": {"api_key": "nueva", "anon": False}}
    assert len(lines) == 4


def test_la_subida_no_se_prepara_con_un_bloque_de_tracker_que_no_entiende(tmp_path, monkeypatch):
    from emuwarez_uploadrr.services.upload_execution.config import ConfigNoPreparada
    with pytest.raises(ConfigNoPreparada, match="TRACKERS.EMU del config.yaml"):
        _preparar(tmp_path, monkeypatch, "TRACKERS:\n    EMU:\n        anon: true\n")


def test_un_comentario_tras_un_mapa_en_linea_sigue_fuera_de_el():
    lines = ["TORRENT_CLIENTS:", "  qbit: {torrent_client: qbit, content_layout: Original}", "  # otro: {x: 1}",
             "  watch: {torrent_client: watch}"]
    assert get_child_inline_mapping(lines, "TORRENT_CLIENTS", "qbit") == {
        "torrent_client": "qbit", "content_layout": "Original"}
    staged, _ = stage_qbittorrent_config(lines, url="http://x:8080", username="u", password="p")
    assert "  # otro: {x: 1}" in staged


def test_la_firma_enlaza_a_github_y_no_se_envuelve_dos_veces():
    from emuwarez_uploadrr.services.uploadrr_config import ENLACE_FIRMA, stage_firma_actual
    linea = f'  signature: "[center][img=400]{FIRMA_ACTUAL}[/img][/center]"'
    staged, _ = stage_firma_actual(["SIGNATURES:", linea])
    assert staged[1] == f'  signature: "[center][url={ENLACE_FIRMA}][img=400]{FIRMA_ACTUAL}[/img][/url][/center]"'
    assert stage_firma_actual(staged)[0] == staged


def test_previous_global_defaults_in_job_config(tmp_path, monkeypatch):
    example = (REPO_ROOT / "uploadrr/data/backup/example_config.yaml").read_text(encoding="utf-8")
    old_base = "https://raw.githubusercontent.com/Kisnov/eMuwarr/59ea09279dad6e04523e1cd7c8de6fa03e681c22/docs/firma/"
    assert FIRMA_ANONIMA == old_base + "anonima.png"
    previous = example.replace(FIRMA_ACTUAL, old_base + "emuwarr-firma-animada.webp")
    path = _preparar(tmp_path, monkeypatch, previous)
    for key in ("signature", "pr_signature", "anon_signature", "anon_pr_signature"):
        expected = get_block_key(example.splitlines(), "SIGNATURES", key)
        assert (FIRMA_ANONIMA if key.startswith("anon") else FIRMA_ACTUAL) in expected
        assert get_block_key(read_config_lines(path), "SIGNATURES", key) == expected


def test_signature_modes_are_persistent_and_isolated_per_job(tmp_path, monkeypatch):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import uploadrr_config as config
    from emuwarez_uploadrr.services.upload_execution import config as ue
    from tests.test_subida_por_tracker import _peli, _trabajo

    monkeypatch.setattr(config, "APPROVED_BANNER_URL", "https://example.test/four.webp")
    monkeypatch.setattr(ue, "append_upload_log", lambda *a, **k: None)
    source = tmp_path / "data/config.yaml"
    source.parent.mkdir()
    original = (
        'SIGNATURES:\n  use_global_sigs: default\n  signature: "custom"\n'
        '  mode_NOBS: text\n  mode_MNV: banner\n  mode_LT: none\n'
        'TRACKERS:\n  NOBS:\n    signature: "local"\n'
    )
    source.write_text(original, encoding="utf-8")
    conn = connect()
    init_db(conn)
    item = _peli(conn, str(tmp_path / "movie.mkv"))
    jobs = [(code, _trabajo(conn, item, tracker=code)) for code in ("nobs", "mnv", "lt", "emu", "dark")]
    conn.close()
    expected = {
        "nobs": {"tracker": "NOBS", "value": "Uploaded with eMuwarr"},
        "mnv": {"tracker": "MNV", "value": "[center][img=400]https://example.test/four.webp[/img][/center]"},
    }
    for code, job in jobs + jobs[:1]:
        path = tmp_path / f"{job}.yaml"
        ue.preparar_config_de_la_subida(job, str(tmp_path), path)
        lines = read_config_lines(path)
        decision = get_child_inline_mapping(lines, "SIGNATURES", "_job_signature")
        if code in expected:
            assert decision == {**expected[code], "stock": FIRMA_ACTUAL, "legacy_stock": list(FIRMAS_ANTERIORES), "selection": "default",
                                "fallback": "Uploaded with eMuwarr"}
        else:
            assert not decision
        assert get_block_key(lines, "SIGNATURES", "use_global_sigs") == ("default" if code == "emu" else "null")
        assert '  signature: "custom"' in lines and '    signature: "local"' in lines
        assert source.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("mode", ["none", "typo", "text", "banner"])
def test_signature_prohibitions_and_unavailable_assets_fail_closed(monkeypatch, mode):
    from emuwarez_uploadrr.services import uploadrr_config as config

    lines = ["SIGNATURES:", f"  mode_NOBS: {mode}", "  _job_signature: {tracker: NOBS, value: stale}"]
    monkeypatch.setattr(config, "APPROVED_BANNER_URL", None)
    monkeypatch.setitem(config.PROHIBITED_SIGNATURE_MODES, "NOBS", frozenset({"text"}))
    staged = config.stage_job_signature(lines, "NOBS")
    decision = get_child_inline_mapping(staged, "SIGNATURES", "_job_signature")
    assert not decision.get("value") and not decision.get("fallback")
    assert get_block_key(staged, "SIGNATURES", "use_global_sigs") == "null"
    monkeypatch.setattr(config, "APPROVED_BANNER_URL", "https://example.test/four.webp")
    monkeypatch.setitem(config.PROHIBITED_SIGNATURE_MODES, "NOBS", frozenset({"text", "banner"}))
    blocked = config.stage_job_signature(lines, "NOBS")
    assert not get_child_inline_mapping(blocked, "SIGNATURES", "_job_signature")


@pytest.mark.parametrize("disabled", ["null", "~", "", "NULL"])
@pytest.mark.parametrize("key", ["use_global_sigs", "'use_global_sigs'", '"use_global_sigs"'])
def test_explicit_global_disable_wins_over_tracker_text(disabled, key):
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = ["SIGNATURES:", f"  {key}: {disabled}", "  mode_NOBS: text", "  mode_EMU: text"]
    for tracker in ("NOBS", "EMU"):
        staged = stage_job_signature(lines, tracker, personal=True)
        assert yaml.safe_load("\n".join(staged))["SIGNATURES"]["use_global_sigs"] is None
        assert sum("use_global_sigs" in line for line in staged) == 1
        assert not get_child_inline_mapping(staged, "SIGNATURES", "_job_signature")


@pytest.mark.parametrize("signature_config", [
    '"SIGNATURES":\n  use_global_sigs: null\n  "_job_signature": {tracker: EMU, value: stale}\n'
    '  mode_EMU: text\n  mode_NOBS: banner',
    'SIGNATURES:\n  use_global_sigs: !!null null\n  mode_EMU: text\n  mode_NOBS: banner',
    'SIGNATURES: {use_global_sigs: null, mode_EMU: text, mode_NOBS: banner}',
    'empty: &empty null\nSIGNATURES:\n  use_global_sigs: *empty\n  mode_EMU: text\n  mode_NOBS: banner',
], ids=["quoted-mapping", "typed-null", "flow-mapping", "aliased-null"])
@pytest.mark.parametrize("tracker", ["EMU", "NOBS"])
def test_staging_respects_the_parsed_signature_opt_out(signature_config, tracker):
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    staged = stage_job_signature(signature_config.splitlines(), tracker, personal=True)
    signatures = yaml.safe_load("\n".join(staged))["SIGNATURES"]
    assert signatures["use_global_sigs"] is None
    assert "_job_signature" not in signatures


def test_staging_refuses_an_unremovable_job_override_for_an_opted_out_config():
    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = ["SIGNATURES: {use_global_sigs: null, _job_signature: {tracker: NOBS, value: stale}}"]
    with pytest.raises(ValueError):
        stage_job_signature(lines, "NOBS")


@pytest.mark.parametrize("setting, selection", [
    ("yes", "true"), ("!!bool on", "true"), ('"on"', "default"),
    ("OFF", "false"), ("!!bool false", "false"), ("*disabled", "false"), ("'false'", "default"),
])
@pytest.mark.parametrize("tracker", ["EMU", "NOBS"])
def test_staging_uses_the_effective_yaml_mode_and_selection(setting, selection, tracker):
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = ["SIGNATURES:", f"  use_global_sigs: {setting}", f'  "mode_{tracker}": "text"',
             '  signature: "[custom]"']
    if setting == "*disabled":
        lines.insert(0, "disabled: &disabled false")
    staged = stage_job_signature(lines, tracker)
    signatures = yaml.safe_load("\n".join(staged))["SIGNATURES"]
    assert signatures["signature"] == "[custom]"
    assert signatures["_job_signature"]["value"] == "Uploaded with eMuwarr"
    assert signatures["_job_signature"]["selection"] == selection


@pytest.mark.parametrize("setting, mode, tracker, personal", [
    ("null", ", mode_NOBS: text", "NOBS", True),
    ("true", "", "EMU", False),
])
def test_flow_signatures_stay_unchanged_when_no_staging_is_needed(setting, mode, tracker, personal):
    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = [f'SIGNATURES: {{use_global_sigs: {setting}{mode}, signature: "[custom]"}}']
    assert stage_job_signature(lines, tracker, personal=personal) == lines


@pytest.mark.parametrize("value", ["", "~", "null", "no", "off", "1"])
def test_explicit_non_banner_signature_mode_does_not_restore_default(value):
    import yaml

    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = ["SIGNATURES:", f"  mode_EMU: {value}"]
    staged = yaml.safe_load("\n".join(stage_job_signature(lines, "EMU")))
    assert staged["SIGNATURES"]["_job_signature"]["value"] == ""
    assert staged["SIGNATURES"]["_job_signature"]["fallback"] == ""


@pytest.mark.parametrize("section", [
    "SIGNATURES: {}",
    "SIGNATURES: null",
    "SIGNATURES: &empty",
    "SIGNATURES: &empty {}",
    "SIGNATURES: &empty {}\nother: *empty",
    "other: &empty {}\nSIGNATURES: *empty",
    "other: &empty null\nSIGNATURES: *empty",
    '"SIGNATURES": ~ # keep this comment',
])
@pytest.mark.parametrize("personal", [False, True])
def test_default_off_signature_accepts_empty_flow_and_aliases(section, personal):
    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = section.splitlines()
    assert stage_job_signature(lines, "NOBS", personal=personal) == lines


@pytest.mark.parametrize("section, tracker", [
    ('"SIGNATURES": {use_global_sigs: default, mode_EMU: text, signature: "[custom]"}', "EMU"),
    ('SIGNATURES: {use_global_sigs: default, signature: "[custom]"}', "NOBS"),
])
def test_editing_a_flow_signature_reports_how_to_avoid_a_duplicate_section(section, tracker):
    from emuwarez_uploadrr.services.uploadrr_config import stage_job_signature

    lines = [section]
    with pytest.raises(ValueError, match=r"SIGNATURES.+config\.yaml"):
        stage_job_signature(lines, tracker)
    assert lines == [section]


@pytest.mark.parametrize("mode, signed, no_text, expected", [
    ("banner", False, False, "[center][img=400]https://example.test/four.webp[/img][/center]"),
    ("banner", True, False, "Uploaded with eMuwarr"),
    ("banner", True, True, ""),
    ("text", True, False, "Uploaded with eMuwarr"),
    ("none", True, False, ""),
])
def test_personal_description_per_destination(tmp_path, monkeypatch, mode, signed, no_text, expected):
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import uploadrr_config as config
    from tests.test_subida_por_tracker import _peli, _trabajo

    monkeypatch.setattr(config, "APPROVED_BANNER_URL", "https://example.test/four.webp")
    if no_text:
        monkeypatch.setitem(config.PROHIBITED_SIGNATURE_MODES, "NOBS", frozenset({"text"}))
    content = "[img]cover[/img][comparison=A,B]a b[/comparison]"
    conn = connect()
    init_db(conn)
    job = _trabajo(conn, _peli(conn, str(tmp_path / "a.mkv")), tracker="nobs",
                   descripcion=content, personal_signature=int(signed))
    conn.close()
    path = _preparar(tmp_path, monkeypatch, f"SIGNATURES:\n  mode_NOBS: {mode}\n", job_id=job)
    decision = get_child_inline_mapping(read_config_lines(path), "SIGNATURES", "_job_signature")
    assert decision.get("value", "") == expected
