"""The classes of the trackers the app uploads to (one per `data/trackers/<X>.json`): they import, take their ids from
the table and keep their own checks."""
import asyncio
import importlib
from pathlib import Path

import pytest

from src.screenshots.rehoster import RehostManager
from src.trackers.unit3d_tabla import Unit3dConTabla

TABLAS = sorted(p.stem for p in (Path(__file__).resolve().parents[1] / "data" / "trackers").glob("*.json"))
CONFIG = {"TRACKERS": {}, "DEFAULT": {}}


@pytest.mark.parametrize("tracker", TABLAS)
def test_each_class_imports_and_reads_its_table(tracker):
    cls = getattr(importlib.import_module(f"src.trackers.{tracker}"), tracker)
    assert issubclass(cls, Unit3dConTabla) and cls.tracker == tracker


@pytest.mark.parametrize("category, cat_id", [("MOVIE", "4"), ("TV", "3")])
def test_infinityhd_anime_goes_to_its_anime_categories(category, cat_id):
    from src.trackers.IHD import IHD
    ihd = IHD(config=CONFIG)
    assert asyncio.run(ihd.get_cat_id({"category": category, "variante": "anime"})) == cat_id
    assert asyncio.run(ihd.get_cat_id({"category": category})) == {"MOVIE": "1", "TV": "2"}[category]


@pytest.mark.parametrize("meta, banned", [({"xxx": True}, (True, True)), ({"adult": True}, (True, False)),
                                          ({"keywords": "drama, war"}, (False, False))])
def test_reelflix_bans_adult_content(meta, banned):
    from src.trackers.RF import RF
    assert asyncio.run(RF(config=CONFIG).banned_content(meta)) == banned


def test_an_image_host_id_matches_its_domain():
    assert RehostManager._extract_host("https://i.lensdump.com/a.png", {"lensdump"}) == "lensdump"
    assert RehostManager._extract_host("https://img1.pixhost.to/a.png", {"lensdump", "imgbox"}) == ""
    assert RehostManager._extract_host("https://i.ibb.co/a.png", {"imgbb"}) == "imgbb"
    assert RehostManager._extract_host("https://lensdump.example.net/a.png", {"lensdump"}) == ""
    assert RehostManager._extract_host("https://lensdump/a.png", {"lensdump"}) == ""
