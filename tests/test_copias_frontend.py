"""Las copias que el frontend tiene del backend, vigiladas desde aquí.

El navegador no puede llamar a Python, así que hay reglas escritas dos veces:
una en `services/` y otra en TypeScript. La auditoría (hallazgos 5.1, 5.2, 5.3
y 7.3) cuenta cuatro, y ninguna la protegía nada más que un comentario pidiendo
cuidado. La regla del pack cambió tres veces en dos días y en cada cambio se
olvidó al menos un sitio.

La técnica es la que ya usa tests/test_emu_format.py con la Guía: abrir el
fichero TypeScript, sacar la lista con una expresión regular y compararla con
la de Python. No es bonito, pero falla cuando tiene que fallar, que es lo
único que se le pide.

El frontend no tiene infraestructura de test (hallazgo 7.1: ni una dependencia
en package.json), así que esta es la única red posible hoy sin montarla.
"""
from __future__ import annotations

import json
import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FRONT = RAIZ / "frontend/src"


def _texto(rel: str) -> str:
    return (FRONT / rel).read_text()


def _cadenas_del_set(fuente: str, nombre: str) -> set[str]:
    """Los literales de un `new Set(['a', 'b'])` declarado en TypeScript."""
    m = re.search(rf"{re.escape(nombre)}\s*=\s*new Set\(\[(.*?)\]\)", fuente, re.S)
    assert m, f"no se encontró {nombre} en el frontend"
    return set(re.findall(r"'([^']+)'", m.group(1)))


def test_los_estados_de_preparacion_de_peticiones_tienen_etiqueta_en_castellano():
    """La ficha de la petición enseña el estado de preparación con la etiqueta de utils/status.ts: un estado nuevo
    del backend sin etiqueta saldría en inglés y con el nombre interno."""
    from emuwarez_uploadrr.services import request_readiness as rr

    fuente = _texto("utils/status.ts")
    bloque = lambda nombre: re.search(rf"{nombre}[^=]*=\s*\{{(.*?)\n\}}", fuente, re.S).group(1)
    estados = set(re.findall(r"^\s*(\w+):", bloque("READINESS_STATUS_LABELS"), re.M))
    acciones = set(re.findall(r"^\s*(\w+):", bloque("READINESS_ACTION_LABELS"), re.M))
    assert estados == set(rr._STATUS_RANK), f"\nfrontend: {sorted(estados)}\nbackend:  {sorted(rr._STATUS_RANK)}"
    usadas = set(re.findall(r'"action": "(\w+)"', pathlib.Path(rr.__file__).read_text(encoding="utf-8")))
    assert usadas <= acciones, f"acciones sin etiqueta: {sorted(usadas - acciones)}"


def test_el_vocabulario_de_estados_coincide():
    """Los conjuntos del frontend son PREDICCIONES de lo que el backend
    aceptará: qué botón se habilita. Si se separan, la interfaz ofrece algo que
    el servidor va a rechazar, o esconde algo que sí valdría.

    Hasta la Fase 4 tres de ellos ni siquiera tenían nombre en el backend: eran
    literales sueltos dentro de consultas, así que no había con qué comparar."""
    from emuwarez_uploadrr.services import upload_states as st

    casos = [
        ("utils/uploadStatus.ts", "ACTIVE_JOB_STATUSES", st.ACTIVE_JOB_STATUSES),
        ("pages/UploadsPage.tsx", "CANCELLABLE_STATUSES", st.CANCELLABLE_STATUSES),
        ("pages/UploadsPage.tsx", "RETRYABLE_STATUSES", st.RETRYABLE_STATUSES),
        ("pages/UploadsPage.tsx", "DELETABLE_STATUSES", st.DELETABLE_STATUSES),
        ("pages/UploadsPage.tsx", "HIDDEN_STATES", st.PREPARATORY_STATUSES),
    ]
    diferencias = []
    for rel, nombre, backend in casos:
        front = _cadenas_del_set(_texto(rel), nombre)
        if front != set(backend):
            diferencias.append(f"{nombre}: frontend={sorted(front)} backend={sorted(backend)}")
    assert not diferencias, "\n" + "\n".join(diferencias)


def test_los_tokens_de_confirmacion_coinciden():
    """Cada acción destructiva pide escribir un token. Están declarados en su
    servicio y repetidos como literal en el frontend; cambiar uno en el backend
    rompía su botón con un "Confirmación requerida" que no explica nada."""
    from emuwarez_uploadrr.services.backup_service import RESTORE_CONFIRMATION
    from emuwarez_uploadrr.services.maintenance_service import (
        VACUUM_CONFIRMATION,
    )
    from emuwarez_uploadrr.services.upload_execution import (
        CONFIRMATION_TOKEN as UPLOAD_TOKEN, DELETE_CONFIRMATION_TOKEN,
    )

    # token del backend -> fichero del frontend que lo escribe a mano
    esperados = {
        UPLOAD_TOKEN: "pages/UploadsPage.tsx",
        DELETE_CONFIRMATION_TOKEN: "api/uploads.ts",
        VACUUM_CONFIRMATION: "pages/ajustes/diagnostico/DatabaseActions.tsx",
        RESTORE_CONFIRMATION: "pages/ajustes/BackupTab.tsx",
    }
    faltan = [f"{token} (esperado en {rel})" for token, rel in esperados.items()
              if token not in _texto(rel)]
    assert not faltan, (
        "\nTokens que el backend exige y el frontend ya no escribe:\n  "
        + "\n  ".join(faltan)
        + "\n\nSi se renombró el token, hay que cambiarlo también en el frontend;"
          "\nsi el botón se movió de fichero, actualiza este test."
    )


def test_el_frontend_conoce_todas_las_fases_de_la_subida():
    """PHASE_LABEL traduce la fase a texto. Una fase que no conozca se enseña
    con su clave interna cruda ("hash_torrent"), y eso pasa justo cuando no hay
    progreso legible: con un trabajo atascado, que es el peor momento."""
    from emuwarez_uploadrr.services.uploadrr_progress import PHASE_ORDER

    fuente = _texto("utils/uploadStatus.ts")
    m = re.search(r"PHASE_LABEL:\s*Record<string, string>\s*=\s*\{(.*?)\n\}", fuente, re.S)
    assert m, "no se encontró PHASE_LABEL"
    conocidas = set(re.findall(r"^\s*([a-z_]+):", m.group(1), re.M))
    faltan = [f for f in PHASE_ORDER if f not in conocidas]
    assert not faltan, (
        f"\nFases que el backend publica y el frontend no sabe traducir: {faltan}"
        f"\nSe enseñarían con su clave interna."
    )


def test_la_linea_de_tiempo_nombra_todas_las_fases_de_la_subida():
    """«Dónde se fue el tiempo» pone un nombre corto a cada fase. Sin el de una,
    esa fila saldría con la etiqueta larga de la tabla de fases."""
    from emuwarez_uploadrr.services.uploadrr_progress import PHASE_ORDER

    fuente = _texto("utils/lineaDeTiempo.ts")
    m = re.search(r"NOMBRE_CORTO_FASE:\s*Record<string, string>\s*=\s*\{(.*?)\n\}", fuente, re.S)
    assert m, "no se encontró NOMBRE_CORTO_FASE"
    conocidas = set(re.findall(r"^\s*([a-z_]+):", m.group(1), re.M))
    assert conocidas == set(PHASE_ORDER), (
        f"\nSolo en el frontend: {sorted(conocidas - set(PHASE_ORDER))}"
        f"\nSolo en el backend : {sorted(set(PHASE_ORDER) - conocidas)}"
    )


def test_las_fases_de_la_ficha_dicen_lo_mismo_que_el_backend():
    """DEFAULT_PHASES es el esqueleto que la ficha de una subida enseña ANTES
    de que haya progreso real, y es una copia literal de PHASES.

    Si las dos se desincronizan, la fase cambia de nombre a mitad de la subida:
    empiezas viendo "Reordenación o renombrado de pistas" y en cuanto llega el
    primer progreso pasa a decir otra cosa. Nada falla, solo parece que la
    aplicación no sabe lo que hace. Pasó al renombrar esa fase: son dos
    literales en dos lenguajes distintos y solo se cambió uno.
    """
    from emuwarez_uploadrr.services.uploadrr_progress import PHASES

    fuente = _texto("components/UploadJobDetailPage.tsx")
    m = re.search(r"const DEFAULT_PHASES: UploadProgressPhase\[\] = \[(.*?)\n\]", fuente, re.S)
    assert m, "no se encontró DEFAULT_PHASES"
    delFront = dict(re.findall(r"key: '([a-z_]+)', label: '([^']+)'", m.group(1)))
    delBack = {clave: etiqueta for clave, etiqueta, _peso in PHASES}

    assert delFront == delBack, (
        "\nLas fases de la ficha no coinciden con las del backend."
        f"\n  solo en el frontend: {sorted(set(delFront) - set(delBack))}"
        f"\n  solo en el backend : {sorted(set(delBack) - set(delFront))}"
        f"\n  con distinto texto : "
        + str({k: (delBack[k], delFront[k]) for k in set(delFront) & set(delBack)
               if delFront[k] != delBack[k]})
    )


def test_los_estados_de_castellano_coinciden():
    """La columna Español tiene sus cinco estados escritos DOS veces: el SQL
    que filtra (services/library.py) y la regla que pinta la celda
    (utils/castellano.ts). Si se separan, filtras por "Audio" y te salen filas
    que dicen otra cosa — y nada falla, solo miente.

    Aquí solo se comprueba que ambos lados manejen los MISMOS cinco nombres;
    que además signifiquen lo mismo lo cubre tests/test_filtro_castellano.py,
    comparando los 9 casos posibles uno a uno.
    """
    fuente = _texto("utils/castellano.ts")
    m = re.search(r"export type EstadoCastellano =([^\n]+)", fuente)
    assert m, "no se encontró EstadoCastellano"
    delFront = set(re.findall(r"'(\w+)'", m.group(1)))

    from emuwarez_uploadrr.services.library import _CASTELLANO_SQL
    delBack = set(_CASTELLANO_SQL)

    assert delFront == delBack, (
        "\nLos estados de la columna Español no coinciden."
        f"\n  solo en el frontend: {sorted(delFront - delBack)}"
        f"\n  solo en el backend : {sorted(delBack - delFront)}")


def test_los_modos_de_pistas_coinciden():
    """Configuración ofrece los cuatro valores de "Renombrar/Ordenar pistas" y
    el servidor los valida con un 422. Si una lista se adelanta a la otra, el
    desplegable ofrece un valor que no se puede guardar, y el error que ve el
    usuario es un 422 sin explicación."""
    from emuwarez_uploadrr.services.mkv_remux import ETIQUETAS_MODO_PISTAS

    fuente = _texto("utils/modoPistas.ts")
    m = re.search(r"MODOS_PISTAS[^=]*=\s*\[(.*?)\n\]", fuente, re.S)
    assert m, "no se encontró MODOS_PISTAS en el frontend"
    delante = dict(re.findall(r"value:\s*'([^']+)',\s*label:\s*(?:t\()?'([^']+)'", m.group(1)))

    assert delante == ETIQUETAS_MODO_PISTAS, (
        "los valores o las etiquetas de los modos de pistas no coinciden "
        "entre services/mkv_remux.py y utils/modoPistas.ts")


def test_los_modos_de_aviso_de_lote_coinciden():
    """Ajustes → Notificaciones ofrece cómo avisa un lote y el servidor lo valida con un 422; la campana reconoce
    el aviso del lote por su tipo. Si se separan, el desplegable ofrece un valor que no se puede guardar o la
    campana enseña el aviso sin icono y sin llevar al lote."""
    from emuwarez_uploadrr.services.ajustes_registro import AJUSTES, MODOS_AVISO_LOTE
    from emuwarez_uploadrr.services.notification_center import EVENT_TYPES

    fuente = _texto("utils/lote.ts")
    m = re.search(r"MODOS_AVISO_LOTE[^=]*=\s*\[(.*?)\n\]", fuente, re.S)
    assert m, "no se encontró MODOS_AVISO_LOTE en el frontend"
    delante = tuple(re.findall(r"value:\s*'([^']+)'", m.group(1)))
    assert delante == MODOS_AVISO_LOTE, f"\nfrontend: {delante}\nbackend:  {MODOS_AVISO_LOTE}"

    defecto = re.search(r"MODO_AVISO_LOTE_POR_DEFECTO[^=]*=\s*'([^']+)'", fuente)
    assert defecto and defecto.group(1) == AJUSTES["notify_lote_modo"].defecto

    evento = re.search(r"EVENTO_LOTE_TERMINADO\s*=\s*'([^']+)'", fuente)
    assert evento and evento.group(1) in EVENT_TYPES


def test_las_dos_mitades_de_cada_modo_coinciden():
    """`reordena`/`renombra` deciden en Python lo que se aplica y en TypeScript
    si la columna del nombre se puede editar. Descuadradas, la tabla ofrece
    escribir un nombre que el servidor va a descartar."""
    from emuwarez_uploadrr.services import mkv_remux

    fuente = _texto("utils/modoPistas.ts")
    for funcion in ("reordena", "renombra"):
        m = re.search(rf"export function {funcion}\(modo: ModoPistas\): boolean \{{\n\s*return ([^\n]+)\n",
                      fuente)
        assert m, f"no se encontró {funcion} en el frontend"
        delante = set(re.findall(r"'([^']+)'", m.group(1)))
        detras = {m_ for m_ in mkv_remux.MODOS_PISTAS if getattr(mkv_remux, funcion)(m_)}
        assert delante == detras, f"{funcion} no coincide entre Python y TypeScript"


def test_las_categorias_de_la_peticion_coinciden():
    """El enlace para crear una petición en eMuwarez lleva el id de categoría
    escrito a mano en utils/peticionEmu.ts, y RequestFormModal.tsx su nombre; la
    tabla es uploadrr/data/trackers/EMU.json. Se compara cada clave con su id,
    no solo el conjunto: cambiar movie por tv también tiene que fallar."""
    from emuwarez_uploadrr.services.uploadrr_contract import VALID_CATEGORIES

    tabla = json.loads((RAIZ / "uploadrr/data/trackers/EMU.json").read_text(encoding="utf-8"))["categories"]
    m = re.search(r"CATEGORY_IDS[^=]*=\s*\{(.*?)\}", _texto("utils/peticionEmu.ts"), re.S)
    assert m, "no se encontró CATEGORY_IDS"
    ids = {k: int(v) for k, v in re.findall(r"(\w+):\s*'(\d+)'", m.group(1))}
    m = re.search(r"CATEGORY_LABELS[^=]*=\s*\{(.*?)\}", _texto("components/RequestFormModal.tsx"), re.S)
    assert m, "no se encontró CATEGORY_LABELS"
    nombres = dict(re.findall(r"(\w+):\s*(?:t\()?'([^']+)'", m.group(1)))
    # Cada clave del frontend, con el id de la entrada de su nombre; las que la app pasa con -c, con el de su token.
    assert ids == {k: next(e["id"] for e in tabla if e.get("label") == nombre) for k, nombre in nombres.items()}
    assert all(ids[c] == next(e["id"] for e in tabla if c in e["tokens"]) for c in VALID_CATEGORIES)
    assert set(ids.values()) == {e["id"] for e in tabla if "label" in e}


def test_los_dominios_de_proveedor_coinciden():
    """El icono y el enlace de cada proveedor salen del dominio de components/ProviderIcon.tsx, copia de
    PROVIDER_DOMAINS. Animebox apuntaba a animebox.es, una app de imágenes que no tiene nada que ver."""
    from emuwarez_uploadrr.services.source_assistant import PROVIDER_DOMAINS

    fuente = _texto("components/ProviderIcon.tsx")
    m = re.search(r"const DOMAINS[^=]*=\s*\{(.*?)\n\}", fuente, re.S)
    assert m, "no se encontró DOMAINS"
    delFront = dict(re.findall(r"'?([\w+]+)'?:\s*'([^']+)'", m.group(1)))
    assert delFront == {k.lower(): v for k, v in PROVIDER_DOMAINS.items()}


def test_el_tope_de_un_lote_coincide():
    """utils/lote.ts repite cuántos elementos admite un lote (services/lotes.py)."""
    from emuwarez_uploadrr.services.lotes import MAX_ELEMENTOS_LOTE

    m = re.search(r"MAX_ELEMENTOS_LOTE\s*=\s*(\d+)", _texto("utils/lote.ts"))
    assert m, "no se encontró MAX_ELEMENTOS_LOTE en utils/lote.ts"
    assert int(m.group(1)) == MAX_ELEMENTOS_LOTE


def test_los_trackers_que_no_son_emuwarez_coinciden():
    """La lista de trackers vive en services/trackers.py; el frontend y los ajustes de la web la copian a mano. Al
    añadir uno, aquí falla lo que falta por tocar."""
    from emuwarez_uploadrr.services.trackers import EMU, TRACKERS
    otros = {t.id: t.nombre for t in TRACKERS.values() if t is not EMU}

    lista = re.search(r"OTROS_TRACKERS = \[(.*?)\] as const", _texto("pages/ajustes/config/useConfigForm.ts"), re.S)
    assert lista, "useConfigForm.ts ya no declara OTROS_TRACKERS"
    assert dict(re.findall(r"id: '([^']+)', nombre: '([^']+)'", lista.group(1))) == otros

    api_web = (RAIZ / "emuwarez_uploadrr/web/api/settings.py").read_text("utf-8")
    api_frontend = _texto("api/settings.ts")
    for tracker in otros:
        for campo in (f"{tracker}_api_key_configured", f"{tracker}_api_key_masked", f"{tracker}_api_key"):
            assert re.search(rf"\b{campo}\b", api_web), f"web/api/settings.py no tiene {campo}"
            assert re.search(rf"\b{campo}\b", api_frontend), f"api/settings.ts no tiene {campo}"


def test_los_arreglos_de_las_comprobaciones_siguen_al_backend():
    """«Ir a …» del Resumen (components/asistente/arreglos.ts) decide por el id de la comprobación y, en algunas, por
    un trozo de su mensaje: si el backend cambia el id o la frase, el botón desaparece sin que falle nada más."""
    fuente = _texto("components/asistente/arreglos.ts")
    bloque = re.search(r"const ARREGLOS[^{]*\{(.*?)\n\}", fuente, re.S).group(1)
    ids = set(re.findall(r"^  (\w+):", bloque, re.M))
    checks = (RAIZ / "emuwarez_uploadrr/services/upload_checks.py").read_text(encoding="utf-8")
    del_backend = set(re.findall(r'\badd(?:_skip)?\("(\w+)"', checks))
    assert ids <= del_backend, f"ids que el backend ya no da: {sorted(ids - del_backend)}"

    servicios = RAIZ / "emuwarez_uploadrr"
    frases = {
        "«Ninguno»": "services/upload_checks.py",
        "elige uno en Proveedor": "services/season_pack.py",
        "Temporada incompleta": "services/season_pack.py",
        "no configurada": "services/integration_tests.py",
        "no acepta la API key": "integrations/emu.py",
    }
    for frase, fichero in frases.items():
        assert frase in fuente, f"arreglos.ts ya no mira «{frase}»: quítala de aquí"
        assert frase in (servicios / fichero).read_text(encoding="utf-8"), f"«{frase}» ya no está en {fichero}"

    secciones = set(re.findall(r"ajustes: '([\w-]+)'", fuente))
    tarjetas = set(re.findall(r"\{ id: '([\w-]+)'", _texto("pages/ajustes/ConfigTab.tsx")))
    assert secciones <= tarjetas, f"secciones de Configuración que no existen: {sorted(secciones - tarjetas)}"
