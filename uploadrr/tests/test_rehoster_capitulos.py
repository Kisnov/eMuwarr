"""The rehoster judges each episode by that episode's images: the main screenshots rehosted to an allowed host are
not in the episode's spoiler, so they must not make it skip rehosting the episode."""
from __future__ import annotations

from src.screenshots.rehoster import RehostManager


def _imagen(host, n):
    if host == "pixhost":
        return {"web_url": f"https://pixhost.to/show/{n}", "raw_url": f"https://img.pixhost.to/{n}.png",
                "img_url": f"https://t.pixhost.to/{n}.png"}
    return {"web_url": f"https://ibb.co/{n}", "raw_url": f"https://i.ibb.co/{n}/1.png",
            "img_url": f"https://i.ibb.co/{n}/1.png"}


def test_las_capturas_principales_realojadas_no_cuentan_para_un_capitulo():
    rehoster = RehostManager.__new__(RehostManager)
    alojadas = {"imgbb": {"main": [_imagen("imgbb", i) for i in range(3)], "episodes": {}}}
    capitulo = [_imagen("pixhost", i) for i in range(3)]

    assert len(rehoster._get_compliant_images(capitulo, alojadas, {"imgbb"}, 3)) == 3  # the main count, as before
    assert rehoster._get_compliant_images(capitulo, alojadas, {"imgbb"}, 3, episode="S01E02") == []

    alojadas["imgbb"]["episodes"]["S01E02"] = [_imagen("imgbb", f"e{i}") for i in range(3)]
    assert len(rehoster._get_compliant_images(capitulo, alojadas, {"imgbb"}, 3, episode="S01E02")) == 3
