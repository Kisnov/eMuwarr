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


def _pack(alojadas):
    meta = {"tv_pack": 1, "screens": 3, "uuid": "u", "rehost_list": alojadas,
            "image_list": {"main": [_imagen("imgbb", i) for i in range(3)],
                           "episodes": {"S01E02": [{**_imagen("pixhost", i), "local_file": f"e{i}.png"}
                                                   for i in range(3)]}}}
    rehoster = RehostManager({"SCREENS": {"per_episode": 3, "img_hosts": ["imgbb"]}}, None, None)
    return rehoster, meta


def test_un_capitulo_que_no_se_puede_realojar_no_para_la_subida(monkeypatch):
    """The episode rehost is optional: a host that takes none of its screenshots leaves the episode as it was."""
    import asyncio

    from src.screenshots.up2host import AllHostsFailedError

    rehoster, meta = _pack({})

    async def falla(*_a, **_k):
        raise AllHostsFailedError("imgbb down")

    monkeypatch.setattr(rehoster, "_rehost_images", falla)
    salida = asyncio.run(rehoster.ensure_compliance(meta, {"EMU": ["imgbb"]}))
    assert salida["rehost_list"].get("imgbb", {}).get("episodes", {}).get("S01E02") is None


def test_lo_ya_realojado_de_un_capitulo_se_conserva_al_completarlo(monkeypatch):
    """With one episode screenshot already rehosted, only two more are asked for: the first one stays."""
    import asyncio

    previa = {**_imagen("imgbb", "e0"), "local_file": "e0.png"}
    rehoster, meta = _pack({"imgbb": {"main": [], "episodes": {"S01E02": [previa]}}})
    pedidas = []

    async def realoja(_meta, _base, compliant, shortfall, _host, episode=None):
        pedidas.append(shortfall)
        return [{**_imagen("imgbb", f"e{i}"), "local_file": f"e{i}.png"} for i in (1, 2)][:shortfall]

    monkeypatch.setattr(rehoster, "_rehost_images", realoja)
    salida = asyncio.run(rehoster.ensure_compliance(meta, {"EMU": ["imgbb"]}))
    assert pedidas == [2]
    assert [i["local_file"] for i in salida["rehost_list"]["imgbb"]["episodes"]["S01E02"]] == ["e0.png", "e1.png", "e2.png"]


def test_una_captura_ya_realojada_no_se_vuelve_a_subir(tmp_path):
    import asyncio

    rehoster = RehostManager({"SCREENS": {}}, tmp_path, None)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    base = []
    for i in range(3):
        (tmp_path / "tmp" / "u" / f"e{i}.png").write_bytes(b"x")
        base.append({**_imagen("pixhost", i), "local_file": f"e{i}.png"})
    subidas = []

    class Uploader:
        async def upload_screenshots(self, _meta, lista, _hosts, _wl):
            subidas.extend(i["local_file"] for i in lista["main"])
            return {"main": lista["main"]}

    rehoster.uploader = Uploader()
    previa = {**_imagen("imgbb", "x"), "local_file": "e0.png"}
    asyncio.run(rehoster._rehost_images({"uuid": "u"}, base, [previa], 2, "imgbb"))
    assert subidas == ["e1.png", "e2.png"]


def test_una_captura_guardada_sin_todas_sus_urls_deja_paso_a_la_nueva():
    """A stored rehost missing a URL isn't usable: uploaded again, the new one is kept, not the stale one."""
    vieja = {"img_url": "https://i.ibb.co/old.png", "raw_url": "", "web_url": "", "local_file": "s-0.png"}
    nuevas = [{**_imagen("imgbb", i), "local_file": f"s-{i}.png"} for i in range(3)]
    juntas = RehostManager._sumar([vieja], nuevas)
    assert [i["local_file"] for i in juntas] == ["s-0.png", "s-1.png", "s-2.png"]
    assert all(i["web_url"] for i in juntas)


def test_las_capturas_regeneradas_de_un_capitulo_son_las_suyas(tmp_path, monkeypatch):
    """Without the episode's PNGs on disk, the shortfall is made up with that episode's new screenshots."""
    import asyncio

    from src.screenshots import rehoster as modulo

    rehoster = RehostManager({"SCREENS": {}}, tmp_path, None)
    (tmp_path / "tmp" / "u").mkdir(parents=True)

    class Generador:
        def __init__(self, *_a):
            pass

        async def generate_screenshots(self, *_a):
            return {"main": [{"local_file": "S01E01-0.png"}],
                    "episodes": {"S01E02": [{"local_file": "S01E02-0.png"}]}}

    class Uploader:
        async def upload_screenshots(self, _meta, lista, _hosts, _wl):
            return {"main": lista["main"]}

    monkeypatch.setattr(modulo, "ScreenshotGenerator", Generador)
    rehoster.uploader = Uploader()
    meta = {"uuid": "u", "filename": "Serie"}
    capitulo = asyncio.run(rehoster._rehost_images(meta, [], [], 1, "imgbb", episode="S01E02"))
    principal = asyncio.run(rehoster._rehost_images(meta, [], [], 1, "imgbb"))
    assert [i["local_file"] for i in capitulo] == ["S01E02-0.png"]
    assert [i["local_file"] for i in principal] == ["S01E01-0.png"]


def test_las_regeneradas_ya_elegidas_o_realojadas_no_se_suben_otra_vez(tmp_path, monkeypatch):
    import asyncio

    from src.screenshots import rehoster as modulo

    rehoster = RehostManager({"SCREENS": {}}, tmp_path, None)
    (tmp_path / "tmp" / "u").mkdir(parents=True)
    (tmp_path / "tmp" / "u" / "S01E02-1.png").write_bytes(b"x")
    subidas = []

    class Generador:
        def __init__(self, *_a):
            pass

        async def generate_screenshots(self, *_a):
            return {"main": [], "episodes": {"S01E02": [{"local_file": f"S01E02-{i}.png"} for i in range(4)]}}

    class Uploader:
        async def upload_screenshots(self, _meta, lista, _hosts, _wl):
            subidas.extend(i["local_file"] for i in lista["main"])
            return {"main": lista["main"]}

    monkeypatch.setattr(modulo, "ScreenshotGenerator", Generador)
    rehoster.uploader = Uploader()
    ya = {**_imagen("imgbb", "x"), "local_file": "S01E02-0.png"}
    base = [{**_imagen("pixhost", 1), "local_file": "S01E02-1.png"}]
    asyncio.run(rehoster._rehost_images({"uuid": "u", "filename": "Serie"}, base, [ya], 3, "imgbb", episode="S01E02"))
    assert subidas == ["S01E02-1.png", "S01E02-2.png", "S01E02-3.png"]


def test_una_captura_con_la_imagen_completa_en_otro_host_no_cumple():
    rehoster = RehostManager.__new__(RehostManager)
    mezclada = {**_imagen("imgbb", 1), "raw_url": "https://img.pixhost.to/1.png"}
    assert rehoster._get_compliant_images([mezclada], {}, {"imgbb"}, 1) == []
    assert rehoster._get_compliant_images([_imagen("imgbb", 1)], {}, {"imgbb"}, 1) != []
