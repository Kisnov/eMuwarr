from typing import Any, Dict

from src.trackers.UNIT3D import Unit3d
from src.utils.ids_tracker import cargar_ids, ids_por_token


class Unit3dConTabla(Unit3d):
    """Un UNIT3D de los que sube eMuwarr: sus ids salen de `data/trackers/<tracker>.json` y el nombre es el de eMuwarez.

    La tabla se lee al definir la subclase: sin ella, o mal escrita, el módulo del tracker no se importa y
    `load_trackers` no lo carga (nunca se sube con un "0" inventado). Un id que la tabla no tiene es el de `defaults`:
    `checks.pre_upload_checks` no sube ni busca duplicados con un tipo 0.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        tabla = cargar_ids(cls.tracker)
        cls.defaults = {seccion: str(valor) for seccion, valor in tabla["defaults"].items()}
        cls.category_ids = ids_por_token(tabla, "categories", str.upper)
        cls.resolution_ids = ids_por_token(tabla, "resolutions", str.lower)
        cls.type_ids = ids_por_token(tabla, "types", lambda t: t.upper().replace("-", ""))
        cls.resolution_groups = [[str(i) for i in grupo] for grupo in tabla["search"]["resolution_groups"]]
        cls.category_groups = {c.upper(): [str(i) for i in g] for c, g in tabla["search"]["category_groups"].items()}

    async def get_cat_id(self, meta: Dict[str, Any]) -> str:
        """La de `--variante` (token `<CATEGORÍA>_<VARIANTE>`, p. ej. MOVIE_ANIME) si la tabla la tiene; si no, la normal:
        eMuwarez no tiene categorías de anime y su anime va a Películas o Series."""
        variante = meta.get("variante")
        if variante:
            cat_id = self.category_ids.get(f"{meta['category']}_{variante.upper()}")
            if cat_id:
                return cat_id
        return self.category_ids.get(meta["category"], self.defaults["categories"])

    async def get_res_id(self, meta: Dict[str, Any]) -> str:
        return self.resolution_ids.get(meta["resolution"], self.defaults["resolutions"])

    async def get_type_id(self, meta: Dict[str, Any]) -> str:
        return self.type_ids.get(meta["type"], self.defaults["types"])

    def edit_name(self, meta: Dict[str, Any]) -> str:
        built_name = meta["name"]
        title = meta.get("title", "")
        aka = meta.get("aka", "")
        og_title = meta.get("original_title", "")

        if meta.get("original_language", "") in ("es", "spa"):
            emu_name = built_name.replace(title, "").replace(aka, og_title).strip()
        else:
            emu_name = built_name

        # Más de 255: fuera el AKA, luego la resolución y luego el tipo, hasta que quepa; si ni así, se corta. Una sola
        # pasada: el bucle de antes no terminaba nunca con un nombre que seguía siendo largo sin los tres.
        for sobra in (aka, meta.get("resolution", ""), meta.get("type", "")):
            if len(emu_name) <= 255:
                break
            if sobra:
                emu_name = emu_name.replace(sobra, "")
        return emu_name[:255]
