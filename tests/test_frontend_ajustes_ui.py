"""Configuración (frontend/src/styles): the body capped and on the title's left edge, provider lists whole inside their area, and on a
phone the native area picker and tap-sized targets.

jsdom no calcula estilos ni medidas, así que se lee la hoja tal cual.
"""
from __future__ import annotations

import re
from pathlib import Path

ESTILOS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "styles"


def _css(nombre: str) -> str:
    return (ESTILOS / nombre).read_text(encoding="utf-8")


def _reglas(css: str, selector: str) -> list[str]:
    return re.findall(r"^" + re.escape(selector) + r"\s*\{([^}]*)\}", css, re.MULTILINE)


def _bloque_media(css: str, consulta: str) -> str:
    """The body of the last `@media <consulta> { ... }` block, braces balanced."""
    inicio = css.rindex("@media " + consulta + " {")
    i = css.index("{", inicio) + 1
    nivel = 1
    for j in range(i, len(css)):
        nivel += {"{": 1, "}": -1}.get(css[j], 0)
        if nivel == 0:
            return css[i:j]
    raise AssertionError(f"@media {consulta} sin cerrar")


def test_only_the_body_of_settings_is_capped_and_starts_where_the_title_does():
    css = _css("ajustes.css")
    cuerpo = _reglas(css, ".aj-ajustes.aj-config")
    assert cuerpo, "Falta el ancho del cuerpo de Configuración"
    # Capped, and left-aligned with the page title: centring it moved its left edge away from the title's on a wide
    # screen (x=264 vs 604 at 1920 px).
    assert re.search(r"max-width:\s*\d+px", cuerpo[-1]) and "margin-inline: 0 auto" in cuerpo[-1]
    # The frame holds the page title: no cap there, or the title would move away from the app's left edge.
    for regla in _reglas(css, ".aj-marco"):
        assert "max-width" not in regla
    # The old card grid and its tabs are gone with the overview-and-areas layout.
    for hoja in ("ajustes.css", "dashboard.css"):
        assert "settings-config-grid" not in _css(hoja), hoja
        assert not re.search(r"\.aj-tabs?\b", _css(hoja)), hoja


def test_provider_lists_show_every_row_inside_their_area_and_keep_the_wizard_look():
    css = _css("ajustes.css")
    reglas = _reglas(css, ".aj-area .provider-card__list")
    assert reglas, "Falta la regla de la lista de proveedores en su área"
    todo = "\n".join(reglas)
    assert "max-height: none" in todo and "overflow: visible" in todo
    # Rows are hairlines inside the area, not boxes in the panel; the setup wizard's picker keeps its own rules.
    assert re.search(r"\.aj-area :is\(\.provprio-fila, \.aj-pill-fila\) \{[^}]*border-bottom: 1px solid var\(--border\)", css)
    assert ".wizard-card .provider-card__add-btn" in _css("dashboard.css")
    # The image list still has its own modifier (rows with a key badge and a Probar button).
    fuente = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "pages" / "ajustes" / "config" / "ProveedoresImagenesCard.tsx").read_text(encoding="utf-8")
    assert "provider-card__list--imagenes" in fuente


def test_el_marco_de_la_aplicacion_no_se_puede_desplazar_por_codigo():
    # overflow: hidden se puede mover con scrollIntoView(); en el móvil la aplicación subía y quedaba el fondo vacío.
    reglas = _reglas(_css("layout.css"), ".app-shell")
    assert reglas and "overflow: clip" in reglas[0]


def test_ningun_salto_a_una_seccion_usa_scrollintoview_a_pelo():
    # Saltar a una tarjeta con scrollIntoView() desplazaba también la ventana con el zoom del body (utils/desplazar).
    src = Path(__file__).resolve().parents[1] / "frontend" / "src"
    for ruta in ("pages/ajustes/ConfigTab.tsx", "pages/ajustes/Campo.tsx", "pages/GuidePage.tsx", "pages/RequestsPage.tsx"):
        fuente = (src / ruta).read_text(encoding="utf-8")
        assert "desplazarAlContenedor" in fuente, ruta
        assert not re.search(r"\.scrollIntoView", fuente), f"{ruta} vuelve a usar scrollIntoView"


def test_on_a_phone_the_areas_are_a_native_picker_and_every_target_reaches_the_tap_minimum():
    css = _css("ajustes.css")
    movil = _bloque_media(css, "(max-width: 760px)")
    # The side list hides and the native <select> with its optgroups takes its place.
    assert re.search(r"\.aj-lateral__nav \{\s*display: none;", movil)
    assert re.search(r"\.aj-lateral__selector \{\s*display: block;", movil)
    assert re.search(r"\.aj-lateral__selector \{\s*display: none;", css), "El selector se ve también en escritorio"
    # The picker, the strip's buttons and each cell of the event matrix: 44 px a finger can hit.
    for selector in (".aj-lateral__selector .form-select", ".aj-pendiente__acciones .btn", ".aj-matriz__celda"):
        m = re.search(re.escape(selector) + r" \{([^}]*)\}", movil)
        assert m and "min-height: var(--tap-min" in m.group(1), selector
    # Every button of the page (the save bar's included) and a provider row's small controls too.
    m = re.search(r"\.aj-cuerpo \.btn,\s*\.aj-cuerpo \.btn-sm,[^{]*\{([^}]*)\}", movil)
    assert m and "min-height: var(--tap-min" in m.group(1)
    assert re.search(r"\.provprio-quitar[^{]*\{[^}]*min-height: var\(--tap-min", movil)
    # The picker already names the area and offers «Vista general»: no breadcrumb saying it twice.
    assert re.search(r"\.aj-migas \{\s*display: none;", movil)
    # 16 px in a field, or iOS zooms the page in when it takes the focus.
    assert re.search(r"\.aj-cuerpo :is\(\.form-input, select, textarea\) \{\s*font-size: 16px;", movil)
    # Nine themes in three columns: no tile alone on the last row.
    assert re.search(r"\.aj-temas \{\s*grid-template-columns: repeat\(3,", movil)
    fuente = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "pages" / "ajustes" / "ConfigTab.tsx").read_text(encoding="utf-8")
    assert "<optgroup" in fuente


def test_toda_tarjeta_de_diagnostico_y_backup_lleva_icono_en_la_cabecera():
    ajustes = Path(__file__).resolve().parents[1] / "frontend" / "src" / "pages" / "ajustes"
    for ruta in ("DiagnosticsTab.tsx", "BackupTab.tsx", "diagnostico/VersionCard.tsx", "diagnostico/PathMappingsCard.tsx"):
        fuente = (ajustes / ruta).read_text(encoding="utf-8")
        cabeceras = len(re.findall(r"<CabeceraTarjeta\b", fuente))
        iconos = len(re.findall(r"\bicono=\{", fuente))
        assert cabeceras and cabeceras == iconos, f"{ruta}: {cabeceras} cabeceras y {iconos} iconos"


def test_one_button_scale_in_settings_and_fields_that_stand_out_from_their_card():
    css = _css("ajustes.css")
    # 32 px for every button of the page, 36 beside a 36 px field.
    assert re.search(r"^\.aj-cuerpo \.btn,\s*\.aj-cuerpo \.btn-sm \{\s*min-height: 32px;", css, re.MULTILINE)
    assert re.search(r"^\.aj-cuerpo :is\(div, span\):has\(> \.form-input\) > \.btn \{\s*min-height: 36px;", css, re.MULTILINE)
    # A field's edge reaches 3:1 against the card: the theme's edge pulled towards its muted text (tokens only).
    m = re.search(r"^\.hud-app \.aj-cuerpo :is\(input[^{]*\{([^}]*)\}", css, re.MULTILINE)
    assert m and "var(--text-muted)" in m.group(1) and "#" not in m.group(1)
    # Destructive buttons in the lighter error tone (4.5:1 in amber and graphite too).
    assert re.search(r"^\.aj-cuerpo \.btn-danger \{\s*color: var\(--color-error-soft", css, re.MULTILINE)
    # A card header lets its button drop under the title instead of leaving the card (Diagnóstico at 320 px).
    assert re.search(r"^\.aj-cab__fila \{[^}]*flex-wrap: wrap;", css, re.MULTILINE)


def test_side_list_names_never_break_and_their_marks_drop_under_them():
    css = _css("ajustes.css")
    nombre = _reglas(css, ".aj-lateral__nombre")
    assert nombre and "white-space: nowrap" in nombre[-1] and "text-overflow: ellipsis" in nombre[-1]
    assert "break-word" not in nombre[-1] and "anywhere" not in nombre[-1]
    texto = _reglas(css, ".aj-lateral__texto")
    assert texto and "flex-wrap: wrap" in texto[-1]
    # From 761 to 1099 px the column is wide enough for «Proveedores de imágenes» on one line.
    estrecha = _bloque_media(css, "(max-width: 1099px)")
    assert re.search(r"grid-template-columns: 2[2-9]\dpx", estrecha)


def _bloque_container(css: str, consulta: str) -> str:
    """The body of the `@container <consulta> { ... }` block, braces balanced."""
    inicio = css.index("@container " + consulta + " {")
    i = css.index("{", inicio) + 1
    nivel = 1
    for j in range(i, len(css)):
        nivel += {"{": 1, "}": -1}.get(css[j], 0)
        if nivel == 0:
            return css[i:j]
    raise AssertionError(f"@container {consulta} sin cerrar")


def test_narrow_areas_stack_their_rows_and_phones_get_tall_fields_and_readable_matrix_text():
    css = _css("ajustes.css")
    # An area narrower than 680 px (761 to ~1230 px of window) puts the control under its label: the label column
    # was 150-240 px there and its description wrapped to six lines. The area is the container, not the window.
    area = _reglas(css, ".aj-area")
    assert any("container: aj-area / inline-size" in r for r in area)
    estrecha = _bloque_container(css, "aj-area (max-width: 679px)")
    assert re.search(r"\.aj-area \.aj-campo--fila \{\s*grid-template-columns: minmax\(0, 1fr\);", estrecha)
    assert re.search(r"\.aj-interruptor--fila \{\s*grid-template-columns: minmax\(0, 1fr\) auto;", estrecha)
    # On a phone every field and each mark of a group (its label is the box's hit area) is 44 px tall.
    movil = _bloque_media(css, "(max-width: 760px)")
    assert re.search(r"\.aj-cuerpo \.form-input,[^{]*\{\s*min-height: var\(--tap-min", movil)
    assert re.search(r"\.aj-cuerpo :is\(\.aj-grupos__marca, \.checkbox-label\) \{\s*min-height: var\(--tap-min", movil)
    # The video providers' favicon link is one of a row's small controls: 32 px, 44 on a phone.
    assert css.count("a.aj-inline-flex, a.provprio-enlace)") == 2
    # At 320-360 px no text of the event matrix goes under 11 px: the per-column note gives way to one line.
    diminuto = _bloque_media(css, "(max-width: 360px)")
    for tam in re.findall(r"font-size: ([\d.]+)px", diminuto):
        assert float(tam) >= 11, tam
    assert re.search(r"\.aj-matriz__nota \{\s*display: none;", diminuto)
    assert re.search(r"\.aj-matriz__apagados \{\s*display: block;", diminuto)
    # A group heading (15 px) stands above its fields' labels (13 px).
    assert re.search(r"\.hud-app \.aj-area \.placeholder-card \.aj-grupo__titulo \{[^}]*font-size: 15px;", css)


def test_search_result_links_never_restyle_a_connection_test_result():
    # `.aj-resultado` is also ResultadoPrueba's line (Campo.tsx): a bare rule for the search links came later with the
    # same specificity and took the error colour and spacing away from a failed connection test.
    css = _css("ajustes.css")
    for regla in re.findall(r"^([^{}\n]*)\{", css, re.MULTILINE):
        for selector in regla.split(","):
            if re.search(r"\.aj-resultado(?![\w-])", selector):
                assert ".aj-resultados__campos" in selector or selector.strip() == ".aj-resultado", selector
    links = _reglas(css, ".aj-resultados__campos .aj-resultado")
    assert links and "padding" in links[0]
    for regla in _reglas(css, ".aj-resultado"):
        assert "color" not in regla and "padding" not in regla
