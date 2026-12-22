"""The backend's English and Catalan dictionaries (emuwarez_uploadrr/i18n): every key used has an entry in each and
every entry is used."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from emuwarez_uploadrr import i18n
from emuwarez_uploadrr.i18n import N_, set_language, t
from emuwarez_uploadrr.i18n.ca import CA, CA_PARTS
from emuwarez_uploadrr.i18n.en import EN, EN_PARTS

PACKAGE = Path(i18n.__file__).parent.parent


def _keys() -> tuple[set[str], list[str]]:
    """The literal keys of every `t()`/`N_()` call, and where an `N_()` takes something else."""
    keys: set[str] = set()
    not_literal: list[str] = []
    for path in PACKAGE.rglob("*.py"):
        if i18n.__file__ and Path(i18n.__file__).parent in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            # `t(...)` and `i18n.t(...)` alike.
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in ("t", "N_"):
                continue
            arg = node.args[0] if node.args else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
            elif name == "N_":
                not_literal.append(f"{path.name}:{node.lineno}")
    return keys, not_literal


KEYS, NOT_LITERAL = _keys()


def test_n_takes_a_string_literal():
    assert NOT_LITERAL == []


def test_unexpected_errors_mark_what_failed():
    """`error_inesperado(exc, que)` translates `que` when it writes the message: a bare literal has no English entry
    and shows up in Spanish inside the English sentence (Instances, when a Radarr/Sonarr is down)."""
    bare = []
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = isinstance(node, ast.Call) and (getattr(node.func, "id", None) or getattr(node.func, "attr", None))
            if name != "error_inesperado":
                continue
            what = node.args[1:2] + [k.value for k in node.keywords if k.arg == "que"]
            if any(isinstance(arg, ast.Constant) for arg in what):
                bare.append(f"{path.name}:{node.lineno}")
    assert bare == []


def test_every_key_has_an_english_entry():
    assert sorted(KEYS - EN.keys()) == []


def test_every_entry_is_still_used():
    assert sorted(EN.keys() - KEYS) == []


def test_a_key_shared_by_two_areas_has_the_same_english():
    first: dict[str, str] = {}
    clashes = [es for part in EN_PARTS.values() for es, en in part.items() if first.setdefault(es, en) != en]
    assert clashes == []


def test_english_keeps_the_same_placeholders():
    def names(s: str) -> list[str]:
        return sorted(re.findall(r"\{\w+\}", s))

    assert [es for es, en in EN.items() if names(es) != names(en)] == []


def test_catalan_mirrors_english_area_by_area():
    """ca/ has the same modules as en/ with the same keys, so a new text needs both translations."""
    assert sorted(CA_PARTS) == sorted(EN_PARTS)
    diff = {area: sorted(EN_PARTS[area].keys() ^ CA_PARTS[area].keys()) for area in EN_PARTS}
    assert {area: keys for area, keys in diff.items() if keys} == {}


def test_catalan_keeps_the_same_placeholders_and_is_not_empty():
    def names(s: str) -> list[str]:
        return sorted(re.findall(r"\{\w+\}", s))

    assert [es for es, ca in CA.items() if names(es) != names(ca) or not ca.strip()] == []


def test_a_key_shared_by_two_areas_has_the_same_catalan():
    first: dict[str, str] = {}
    clashes = [es for part in CA_PARTS.values() for es, ca in part.items() if first.setdefault(es, ca) != ca]
    assert clashes == []


def test_catalan_from_the_setting(client, auth_headers):
    es, ca = next(iter(CA.items()))
    client.put("/api/settings", json={"ui_language": "ca"}, headers=auth_headers)
    assert t(es) == ca
    assert t("Sin traducir") == "Sin traducir"
    client.put("/api/settings", json={"ui_language": "es"}, headers=auth_headers)
    assert t(es) == _spanish(es)


def test_spanish_by_default_with_placeholders_filled():
    assert t("Hola {nombre}", nombre="Ana") == "Hola Ana"
    assert t("Hola {nombre}") == "Hola {nombre}"
    assert t("Subida|estado") == "Subida"
    assert N_("Subida") == "Subida"


def test_english_falls_back_to_spanish_and_unknown_means_spanish():
    es, en = next(iter(EN.items()))
    set_language("en")
    assert t(es) == en
    assert t("Sin traducir") == "Sin traducir"
    set_language("fr")
    assert t(es) == _spanish(es)


def _spanish(es: str) -> str:
    return re.sub(r"\|[a-z]+$", "", es)


def test_saving_the_setting_switches_the_backend(client, auth_headers):
    es, en = next(iter(EN.items()))
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)
    assert t(es) == en
    client.put("/api/settings", json={"ui_language": "es"}, headers=auth_headers)
    assert t(es) == _spanish(es)


def test_the_tasks_page_in_english(client, auth_headers):
    client.put("/api/settings", json={"ui_language": "en"}, headers=auth_headers)
    tasks = {task["task_key"]: task for task in client.get("/api/tasks/scheduled", headers=auth_headers).json()}
    assert tasks["mantenimiento"]["name"] == "Maintenance"
    assert tasks["backup-config"]["opciones"][0]["etiqueta"] == "Automatic backups kept"
    resp = client.put("/api/tasks/scheduled/nope", json={"interval_minutes": 60}, headers=auth_headers)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Unknown task: nope")


def test_restoring_a_backup_takes_its_language(isolated_db, tmp_path):
    from emuwarez_uploadrr.database import db, preparar_base
    from emuwarez_uploadrr.i18n import language
    from emuwarez_uploadrr.services.backup_service import (
        RESTORE_CONFIRMATION,
        create_config_backup,
        restore_config_backup,
    )
    from emuwarez_uploadrr.services.settings import escribir_ajuste

    preparar_base()
    with db() as conn:
        escribir_ajuste(conn, "ui_language", "en")
        conn.commit()
    copia = create_config_backup(output_dir=tmp_path / "copias")["archive_path"]
    with db() as conn:
        escribir_ajuste(conn, "ui_language", "es")
        conn.commit()

    assert restore_config_backup(copia, dry_run=False, apply=True, confirmation=RESTORE_CONFIRMATION)["ok"]
    assert language() == "en"


def test_an_english_duplicate_still_stops_only_its_own_item():
    from emuwarez_uploadrr.services.batches import failure_reason
    from emuwarez_uploadrr.services.uploadrr_events import failure_message
    set_language("en")
    message = failure_message({"codigo": "duplicado"}, "N.O.B.S", "NOBS")
    assert message == "There is already a matching torrent on N.O.B.S (Potential duplicate on NOBS)"
    assert failure_reason(message) is None
    assert failure_reason(failure_message({"codigo": "sin_respuesta"}, "N.O.B.S", "NOBS")) is not None


def test_the_english_qbittorrent_line_still_marks_the_torrent_as_sent():
    from emuwarez_uploadrr.services.upload_execution.comun import QBIT_AÑADIDO
    from emuwarez_uploadrr.services.upload_execution.registro import _marca_torrent_subido
    set_language("en")
    assert _marca_torrent_subido("qBittorrent: torrent added successfully.")
    assert not _marca_torrent_subido("qBittorrent: adding the torrent failed (wrong credentials).")
    assert t(QBIT_AÑADIDO) == "qBittorrent: torrent added successfully."


def test_the_catalan_qbittorrent_line_still_marks_the_torrent_as_sent():
    from emuwarez_uploadrr.services.upload_execution.comun import QBIT_AÑADIDO
    from emuwarez_uploadrr.services.upload_execution.registro import _marca_torrent_subido
    set_language("ca")
    added = t(QBIT_AÑADIDO)
    assert added == CA[QBIT_AÑADIDO] and added != QBIT_AÑADIDO
    assert _marca_torrent_subido(added)


def test_a_catalan_per_item_failure_skips_the_brake():
    from emuwarez_uploadrr.services.batches import failure_reason
    set_language("ca")
    gone = i18n.t("El elemento ya no existe en la biblioteca.")
    assert gone == CA["El elemento ya no existe en la biblioteca."] and "biblioteca" in gone
    assert failure_reason(gone) is None


def test_the_upload_steps_in_english():
    from emuwarez_uploadrr.services.upload_steps import steps_for_upload
    set_language("en")
    steps = steps_for_upload("completed", None, None, tracker="N.O.B.S")
    assert [s["nombre"] for s in steps] == [
        "Check and set the name", "Prepare the files", "Verify before uploading", "Upload with Uploadrr"]
    assert [s["nombre"] for s in steps[-1]["subpasos"]] == ["Screenshots", "Torrent", "Upload to N.O.B.S"]


def test_the_batch_brake_markers_match_the_translated_messages():
    """A per-item failure written in English or Catalan must still skip the brake: wherever a Spanish key has the
    marker, its English and Catalan have their markers."""
    from emuwarez_uploadrr.services.batches import _APP_MARKERS
    for es, en, ca in _APP_MARKERS:
        for key, english in EN.items():
            if es.casefold() in key.casefold():
                assert en.casefold() in english.casefold(), f"«{key}» → «{english}» lacks «{en}»"
                assert ca.casefold() in CA[key].casefold(), f"«{key}» → «{CA[key]}» lacks «{ca}»"


def test_an_english_preparation_failure_still_counts_per_item():
    from emuwarez_uploadrr.services.batches import failure_reason
    set_language("en")
    gone = i18n.t("El elemento ya no existe en la biblioteca.")
    interrupted = i18n.t("Interrumpido al pararse la aplicación. {next}", next=i18n.t("Puedes reintentar la subida."))
    assert gone == "The item is no longer in the library."
    assert interrupted == "Interrupted when the application stopped. You can retry the upload."
    assert failure_reason(gone) is None
    assert failure_reason(interrupted) is None


def test_a_down_instance_in_english(isolated_db, monkeypatch):
    """Instances shows these when a Radarr/Sonarr doesn't answer: no Spanish left in them."""
    from emuwarez_uploadrr.database import connect, init_db
    from emuwarez_uploadrr.services import arr_health
    conn = connect(isolated_db / "emuwarez_uploadrr.db")
    init_db(conn)
    conn.execute("INSERT INTO instances (id, type, name, url, api_key) VALUES (1, 'radarr', 'Radarr', 'http://r', 'k')")
    conn.commit()
    set_language("en")
    monkeypatch.setattr(arr_health, "radarr_test_connection", lambda inst: {"ok": False})
    assert arr_health.collect_instance_health(1, conn)["error"] == "connection failed"

    def boom(inst):
        raise RuntimeError("sql")

    monkeypatch.setattr(arr_health, "radarr_test_connection", boom)
    assert arr_health.collect_instance_health(1, conn)["error"] == (
        "Could not query the instance: unexpected error (the details are in the logs)")
    assert arr_health.collect_instance_health(2, conn)["error"] == "Instance not found"
    conn.close()


def test_one_synced_instance_is_singular():
    from emuwarez_uploadrr.web.api.library import _sync_message
    set_language("en")
    assert _sync_message({"instances": 1, "imported": 3, "missing": 0}) == "Synced 1 instance: 3 items, 0 not available"
    assert _sync_message({"instances": 2, "imported": 3, "missing": 1}) == "Synced 2 instances: 3 items, 1 not available"
