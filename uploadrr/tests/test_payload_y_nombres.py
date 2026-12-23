"""What reaches the tracker in the upload form, and the names of remuxes and discs."""

import asyncio

import pytest

from src.name import NameGenerator
from test_name import _meta
from test_unit3d import (  # noqa: F401 (fixtures)
    UPLOAD,
    _envio,
    download_url,
    emu,
    meta,
    run,
    serve_download,
    signed_torrent,
    sin_red_ni_procesos,
    tracker,
    upload_meta,
)


def test_the_form_never_asks_for_a_promotion_nor_sends_a_wrong_id(tracker, emu, upload_meta, signed_torrent):  # noqa: F811
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": True, "data": download_url(tracker)})
    serve_download(tracker, signed_torrent)
    assert run(emu.upload(upload_meta)) is True

    fields, _files = tracker.last_body
    fixed = ("igdb", "internal", "featured", "free", "doubleup", "sticky", "personal_release")
    assert {k: fields[k] for k in fixed} == dict.fromkeys(fixed, "0")


def test_a_rejection_inside_a_200_closes_the_sending(tracker, emu, upload_meta, tmp_path):  # noqa: F811
    tracker.routes[("POST", UPLOAD)] = lambda q: (200, {"success": False, "message": "no"})
    assert _envio(emu, upload_meta, tmp_path)[:2] == (False, ["empieza", "hecha"])


@pytest.mark.parametrize("disc", ["BDMV", "DVD", "HDDVD"])
def test_each_kind_of_disc_has_its_own_template(disc):
    assert NameGenerator.get_template("MOVIE", "DISC", is_disc=disc) == NameGenerator.NAMING_TEMPLATES["MOVIE"]["DISC"][disc]


@pytest.mark.parametrize("source, name", [("DVD9", "dvd"), ("BluRay", "bluray")])
def test_custom_remux_templates_follow_the_source(source, name):
    custom = {"MOVIE": {"REMUX": {"DVD": "dvd", "BluRay": "bluray"}}}
    assert NameGenerator.get_template("MOVIE", "REMUX", source, custom_templates=custom) == name


def test_custom_remux_templates_without_a_source_use_the_first():
    custom = {"MOVIE": {"REMUX": {"DVD": "dvd", "BluRay": "bluray"}}}
    assert NameGenerator.get_template("MOVIE", "REMUX", "", custom_templates=custom) == "dvd"


@pytest.mark.parametrize("no_tag, name", [(False, "X 2020-GRP"), (True, "X 2020")])
def test_a_tracker_name_leaves_the_group_out_when_asked(no_tag, name):
    data = _meta(category="MOVIE", type="HDTV", title="X", year="2020", tag="-GRP", no_tag=no_tag)
    assert asyncio.run(NameGenerator().generate_tracker_name(data, "EMU")) == name
