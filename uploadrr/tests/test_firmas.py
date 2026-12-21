"""Firmas de la descripción (SIGNATURES / use_global_sigs, src/utils/descgen.py).

El fork usa `use_global_sigs: default` con su firma propia en SIGNATURES."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from src.utils.descgen import DescGenerator

GLOBAL = {
    "signature": "[GLOBAL]",
    "anon_signature": "[GLOBAL-ANON]",
    "pr_signature": "[GLOBAL-PR]",
    "anon_pr_signature": "[GLOBAL-ANON-PR]",
}


def _firma(fichero, *, modo="default", tracker_cfg=None, meta=None):
    config = {"SIGNATURES": {"use_global_sigs": modo, **GLOBAL}, "TRACKERS": {"EMU": tracker_cfg or {}}}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, meta or {}, "EMU"))
    return fichero.texto


def test_por_defecto_sale_la_firma_global(fichero):
    assert _firma(fichero) == "\n[GLOBAL]"


def test_por_defecto_la_del_tracker_gana(fichero):
    assert _firma(fichero, tracker_cfg={"signature": "[EMU]"}) == "\n[EMU]"


@pytest.mark.parametrize("meta, esperada", [
    ({"anon": 1}, "[GLOBAL-ANON]"),
    ({"personalrelease": True}, "[GLOBAL-PR]"),
    ({"anon": 1, "personalrelease": True}, "[GLOBAL-ANON-PR]"),
])
def test_anonima_y_personal_release(fichero, meta, esperada):
    assert _firma(fichero, meta=meta) == f"\n{esperada}"


def test_el_tracker_anonimo_usa_la_firma_anonima(fichero):
    assert _firma(fichero, tracker_cfg={"anon": True}) == "\n[GLOBAL-ANON]"


def test_null_no_pone_firma(fichero):
    assert _firma(fichero, modo=None, tracker_cfg={"signature": "[EMU]"}) == ""


@pytest.mark.parametrize("section", [
    "",
    "SIGNATURES: {}",
    "SIGNATURES: null",
    "SIGNATURES: &empty",
    "SIGNATURES: &empty {}",
    "SIGNATURES: &empty {}\nother: *empty",
    "other: &empty {}\nSIGNATURES: *empty",
    "other: &empty null\nSIGNATURES: *empty",
])
@pytest.mark.parametrize("tracker", ["EMU", "NOBS"])
@pytest.mark.parametrize("anon", [False, True])
@pytest.mark.parametrize("custom", [False, True])
def test_empty_signatures_can_only_use_tracker_specific_footers(fichero, section, tracker, anon, custom):
    import yaml

    config = yaml.safe_load(section + "\nTRACKERS: {}")
    if custom:
        config["TRACKERS"][tracker] = {"signature": "[LOCAL]", "anon_signature": "[LOCAL-ANON]"}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {"anon": int(anon)}, tracker))
    expected = "\n[LOCAL-ANON]" if anon else "\n[LOCAL]"
    assert fichero.texto == (expected if custom else "")


def test_la_config_de_ejemplo_lleva_la_firma_del_fork():
    import yaml

    config = yaml.safe_load(Path("data/backup/example_config.yaml").read_text(encoding="utf-8"))
    sigs = config["SIGNATURES"]
    assert sigs["use_global_sigs"] == "default"
    assert "emuwarr-firma-4-destins.webp" in sigs["signature"]
    assert "emuwarr-firma-4-destins.webp" in sigs["pr_signature"]


def test_true_usa_solo_la_global(fichero):
    assert _firma(fichero, modo=True, tracker_cfg={"signature": "[EMU]"}) == "\n[GLOBAL]"


def test_false_usa_la_del_tracker(fichero):
    assert _firma(fichero, modo=False, tracker_cfg={"signature": "[EMU]"}) == "\n[EMU]"


def test_false_sin_firma_del_tracker_no_cae_a_la_global(fichero):
    assert _firma(fichero, modo=False, tracker_cfg={}) == ""


def test_la_firma_anonima_pr_del_tracker_se_respeta(fichero):
    meta = {"anon": 1, "personalrelease": True}
    assert _firma(fichero, tracker_cfg={"anon_pr_signature": "[EMU-ANON-PR]"}, meta=meta) == "\n[EMU-ANON-PR]"


@pytest.mark.parametrize("value", ["Uploaded with eMuwarr", "[center][img=400]https://example.test/four.webp[/img][/center]"])
def test_job_signature_in_final_description(tmp_path, value):
    folder = tmp_path / "tmp" / "movie"
    folder.mkdir(parents=True)
    (folder / "DESCRIPTION.txt").write_text("# USE: signature-only\nMovie", encoding="utf-8")
    config = {
        "SIGNATURES": {"use_global_sigs": None, "_job_signature": {"tracker": "NOBS", "value": value}},
        "TRACKERS": {"NOBS": {}, "MNV": {}},
        "DEFAULT": {},
    }
    generator = DescGenerator(config, tmp_path)

    def render(tracker, **kwargs):
        meta = {"base_dir": str(tmp_path), "uuid": "movie", **kwargs}
        asyncio.run(generator.edit_desc(meta, tracker))
        return (folder / f"[{tracker}]DESCRIPTION.txt").read_text(encoding="utf-8")

    assert render("NOBS") == "Movie\n" + value
    assert render("NOBS", personalrelease=True) == "Movie\n" + value
    assert render("MNV") == "Movie"
    (folder / "DESCRIPTION.txt").write_text("# USE: as-is\n[img]cover[/img]", encoding="utf-8")
    assert render("NOBS") == "[img]cover[/img]"
    (folder / "DESCRIPTION.txt").write_text("# USE: signature-only\nMovie", encoding="utf-8")
    assert render("NOBS", anon=1) == "Movie"
    config["TRACKERS"]["NOBS"]["anon"] = True
    assert render("NOBS") == "Movie"
    config["TRACKERS"]["NOBS"]["anon"] = False
    config["DEFAULT"]["always_anon"] = True
    assert render("NOBS") == "Movie"


@pytest.mark.parametrize("pr, expected", [(False, "[GLOBAL-ANON]"), (True, "[GLOBAL-ANON-PR]")])
def test_emu_keeps_anonymous_signature_with_explicit_job_mode(fichero, pr, expected):
    config = {"SIGNATURES": {**GLOBAL, "_job_signature": {"tracker": "EMU", "value": "Uploaded with eMuwarr"}},
              "TRACKERS": {"EMU": {}}}
    meta = {"anon": 1, "personalrelease": pr}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, meta, "EMU"))
    assert fichero.texto == "\n" + expected


@pytest.mark.parametrize("personalrelease, key", [(False, "anon_signature"), (True, "anon_pr_signature")])
@pytest.mark.parametrize("selection, expected", [
    ("default", "\n[ANONYMOUS-LOCAL]"),
    ("false", "\n[ANONYMOUS-LOCAL]"),
    ("no", "\n[ANONYMOUS-LOCAL]"),
    ("off", "\n[ANONYMOUS-LOCAL]"),
    ("true", ""),
    ("yes", ""),
    ("on", ""),
])
def test_job_signature_keeps_only_the_selected_destination_anonymous_signature(
        fichero, personalrelease, key, selection, expected):
    config = {
        "SIGNATURES": {
            **GLOBAL, "use_global_sigs": None,
            "_job_signature": {"tracker": "NOBS", "value": "credit", "selection": selection},
        },
        "TRACKERS": {"NOBS": {key: "[ANONYMOUS-LOCAL]"}},
    }
    meta = {"anon": 1, "personalrelease": personalrelease}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, meta, "NOBS"))
    assert fichero.texto == expected


@pytest.mark.parametrize("credit", ["Uploaded with eMuwarr", "[img]new-banner[/img]"])
def test_job_signature_keeps_the_stock_personal_release_label(fichero, credit):
    import yaml

    config = yaml.safe_load(Path("data/backup/example_config.yaml").read_text(encoding="utf-8"))
    sigs = config["SIGNATURES"]
    stock = sigs["signature"].split("[img=400]")[1].split("[/img]")[0]
    sigs["_job_signature"] = {"tracker": "EMU", "stock": stock, "value": credit}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {"personalrelease": True}, "EMU"))
    assert fichero.texto == "\n[center][size=6][b]Personal Release[/b][/size][/center]\n" + credit


@pytest.mark.parametrize("selection, local, expected", [
    ("true", "[EMU]", "[GLOBAL]"),
    ("yes", "[EMU]", "[GLOBAL]"),
    ("on", "[EMU]", "[GLOBAL]"),
    ("false", None, ""),
    ("no", None, ""),
    ("off", None, ""),
])
def test_job_signature_preserves_yaml_boolean_aliases(fichero, selection, local, expected):
    config = {
        "SIGNATURES": {**GLOBAL, "_job_signature": {"tracker": "EMU", "selection": selection}},
        "TRACKERS": {"EMU": {"signature": local} if local else {}},
    }
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {}, "EMU"))
    assert fichero.texto == ("\n" + expected if expected else "")


@pytest.mark.parametrize("personal, credit", [
    ("[img]my-logo[/img]", "Uploaded with eMuwarr"),
    ("[img]my-logo[/img]", ""),
    ("My signature", "Uploaded with eMuwarr"),
])
def test_tracker_custom_signature_suppresses_only_the_banner(fichero, personal, credit):
    config = {
        "SIGNATURES": {"use_global_sigs": None, "signature": "other",
                       "_job_signature": {"tracker": "NOBS", "value": "[img]banner[/img]", "fallback": credit}},
        "TRACKERS": {"NOBS": {"signature": personal}},
    }
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {}, "NOBS"))
    assert fichero.texto == "\n" + personal + ("\n" + credit if credit else "")


@pytest.mark.parametrize("selection, local", [("default", {}), ("true", {"signature": "Local custom footer"})])
def test_nobs_project_credit_does_not_inherit_the_global_footer(fichero, selection, local):
    config = {
        "SIGNATURES": {
            "use_global_sigs": None, "signature": "Global custom footer",
            "_job_signature": {"tracker": "NOBS", "selection": selection, "value": "Project credit"},
        },
        "TRACKERS": {"NOBS": local},
    }
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {}, "NOBS"))
    assert fichero.texto == "\nProject credit"


@pytest.mark.parametrize("credit", ["", "Uploaded with eMuwarr"])
@pytest.mark.parametrize("custom", [False, True])
@pytest.mark.parametrize("tracker", ["EMU", "NOBS"])
def test_legacy_tracker_footer_is_only_replaced_when_wholly_stock(fichero, credit, custom, tracker):
    legacy = "https://example.test/known-old-stock.webp"
    label = "[center][size=6][b]Personal Release[/b][/size][/center]"
    footer = f"\n{label}\n[center][img=400]{legacy}[/img][/center]"
    if custom:
        footer += "\nMy own footer text"
    config = {
        "SIGNATURES": {"_job_signature": {
            "tracker": tracker, "stock": "https://example.test/new.webp", "legacy_stock": [legacy],
            "fallback": credit, "value": credit,
        }},
        "TRACKERS": {tracker: {"pr_signature": footer}},
    }
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {"personalrelease": True}, tracker))
    if custom:
        assert fichero.texto == "\n" + footer + ("\n" + credit if credit else "")
    else:
        assert fichero.texto == (f"\n{label}\n{credit}" if credit else "")


def test_emu_honors_the_parsed_opt_out_even_with_a_job_signature(fichero):
    config = {
        "SIGNATURES": {
            "use_global_sigs": None, "_job_signature": {"tracker": "EMU", "selection": "default", "value": "Credit"},
        },
        "TRACKERS": {"EMU": {"signature": "Local custom footer"}},
    }
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {}, "EMU"))
    assert fichero.texto == ""


@pytest.mark.parametrize("pr", [True, False])
def test_example_footer_is_not_personal_and_can_be_disabled(fichero, pr):
    import yaml

    config = yaml.safe_load(Path("data/backup/example_config.yaml").read_text(encoding="utf-8"))
    sigs = config["SIGNATURES"]
    stock = sigs["signature"].split("[img=400]")[1].split("[/img]")[0]
    sigs["_job_signature"] = {"tracker": "EMU", "stock": stock, "value": "", "fallback": ""}
    asyncio.run(DescGenerator(config, Path("."))._write_signature(fichero, {"personalrelease": pr}, "EMU"))
    assert fichero.texto == ""
