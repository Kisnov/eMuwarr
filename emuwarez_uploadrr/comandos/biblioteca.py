"""Comandos de instancias, sincronización, biblioteca, peticiones y faltantes."""
from __future__ import annotations

from ..services import instances as instance_service
from ..services import library as library_service
from ..services import requests as request_service
from .comunes import _nomenclature_arg, _open_conn, _print_table, _request_arg, _status_arg


def cmd_instances(args) -> int:
    with _open_conn(args) as conn:
        if args.instances_command == "add":
            item_id = instance_service.add_instance(conn, args.type, args.name, args.url, args.api_key)
            print(f"✓ Instancia guardada con ID {item_id}")
            return 0
        if args.instances_command == "list":
            rows = [
                [i.id, i.type, i.name, i.url, "sí" if i.enabled else "no"]
                for i in instance_service.list_instances(conn)
            ]
            _print_table(["ID", "Tipo", "Nombre", "URL", "Activa"], rows)
            return 0
        if args.instances_command == "test":
            items = [instance_service.get_instance(conn, args.id)] if args.id else instance_service.list_instances(conn)
            items = [i for i in items if i]
            if not items:
                print("No hay instancias configuradas.")
                return 1
            ok = True
            for item in items:
                try:
                    status = instance_service.test_instance(item)
                    version = status.get("version") or status.get("appVersion") or "OK"
                    print(f"✓ {item.type} {item.name}: conectado ({version})")
                except Exception as exc:
                    ok = False
                    print(f"✗ {item.type} {item.name}: {exc}")
            return 0 if ok else 1
        if args.instances_command == "remove":
            print("✓ Eliminada" if instance_service.remove_instance(conn, args.id) else "No encontrada")
            return 0
    return 1


def cmd_sync(args) -> int:
    with _open_conn(args) as conn:
        result = library_service.sync_all(conn, include_episodes=args.episodes)
        print(f"✓ Biblioteca sincronizada: {result['imported']} elementos, {result['missing']} faltantes, {result['instances']} instancias")
    return 0


def cmd_library(args) -> int:
    with _open_conn(args) as conn:
        if args.library_command == "list":
            rows = library_service.list_library(
                conn,
                status=_status_arg(args.status),
                request=_request_arg(args.request),
                nomenclature=_nomenclature_arg(args.nomenclature),
                item_type=args.type,
                search=args.search,
                limit=args.limit,
            )
            _print_table(
                ["ID", "Tipo", "Estado", "Petición", "Nomenclatura", "Origen", "Título"],
                [[r["id"], r["item_type"], r["local_status"], r["request_status"], r["nomenclature_status"], r["instance_name"], r["title"]] for r in rows],
            )
            return 0
        if args.library_command == "show":
            item = library_service.get_library_item(conn, args.id)
            if not item:
                print("No encontrado")
                return 1
            for key in [
                "id", "title", "item_type", "year", "instance_name", "local_status", "request_status",
                "nomenclature_status", "tmdb_id", "imdb_id", "quality", "resolution", "source", "path",
            ]:
                print(f"{key:26} {item.get(key) if item.get(key) is not None else ''}")
            return 0
    return 1


def cmd_requests(args) -> int:
    with _open_conn(args) as conn:
        if args.requests_command == "sync":
            result = request_service.sync_emu_requests(conn, force=args.force)
            if result.get("status") == "throttled":
                wait = int(result["wait_seconds"])
                print(f"⚠ Peticiones actualizadas hace menos de una hora. Disponible en {wait // 60} min {wait % 60} s.")
                return 0
            if result.get("status") == "busy":
                print(f"⚠ {result['message']}")
                return 0
            imported = result.get("imported", 0)
            matched = result.get("matched", 0)
            print(f"✓ Peticiones sincronizadas: {imported} importadas, {matched} cruces")
            if result.get("failures"):
                print(f"⚠ {result['failures']}")
            return 0
        if args.requests_command == "list":
            rows = request_service.list_requests(conn, limit=args.limit, search=args.search)
            _print_table(
                ["ID", "Estado", "Resolución", "Source", "Puntos", "Título"],
                [[r["id"], r.get("emu_status"), r.get("requested_resolution"), r.get("requested_source"), r.get("points"), r["title"]] for r in rows],
            )
            return 0
        if args.requests_command == "show":
            req = request_service.get_request(conn, args.id)
            if not req:
                print("No encontrada")
                return 1
            for key in ["id", "emu_id", "title", "category", "requested_resolution", "requested_source", "emu_status", "points", "comments", "tmdb_id", "imdb_id", "url"]:
                print(f"{key:24} {req.get(key) or ''}")
            match = request_service.get_match_for_request(conn, args.id)
            if match:
                print("\nCruce con biblioteca")
                for key in ["status", "confidence", "library_title", "local_status", "local_resolution", "local_source", "local_path"]:
                    print(f"{key:24} {match.get(key) or ''}")
                if match.get("reasons"):
                    print("\nMotivos:")
                    for line in str(match["reasons"]).splitlines():
                        print(f"  - {line}")
            return 0
        if args.requests_command == "match":
            count = request_service.match_all_requests(conn)
            print(f"✓ Cruces recalculados: {count}")
            return 0
        if args.requests_command == "mark-reviewed":
            found = request_service.mark_request_reviewed(conn, args.id)
            if found:
                print(f"✓ Petición {args.id} marcada como revisada")
            else:
                print(f"✗ Petición {args.id} no encontrada")
            return 0 if found else 1
        if args.requests_command == "create":
            print("⚠ Crear peticiones EMU está preparado, pero no activado todavía.")
            print("  Falta capturar la request real desde DevTools > Network en eMuwarez.")
            return 0
        # Phase 8B
        if args.requests_command == "readiness-refresh":
            from ..services.request_readiness import refresh_request_readiness
            result = refresh_request_readiness(conn)
            # Ninguna calculada y alguna con error (p. ej. no se pudo leer la biblioteca): un script tiene que enterarse.
            fallo = result["errors"] and not result["items_updated"]
            print(f"{'✗' if fallo else '✓'} Readiness recalculado: {result['items_updated']} peticiones  |  "
                  f"errores: {result['errors']}")
            return 1 if fallo else 0
        if args.requests_command == "readiness":
            from ..services.request_readiness import list_request_readiness, get_request_readiness
            req_id = getattr(args, "id", None)
            if req_id:
                data = get_request_readiness(req_id, conn)
                if not data:
                    print(f"Sin readiness para petición {req_id}. Ejecuta: python3 emuwarez_uploader.py requests readiness-refresh")
                    return 1
                print(f"Petición: {data.get('title')} (ID {req_id})")
                print(f"  Estado readiness : {data['status']}")
                print(f"  Acción           : {data.get('recommended_action') or '—'}")
                print(f"  Compat. score    : {data.get('compatibility_score')}")
                print(f"  Readiness score  : {data.get('upload_readiness_score')}")
                print(f"  Candidato local  : #{data.get('best_library_item_id') or '—'}")
                if data.get("blockers"):
                    print("  Bloqueadores:")
                    for b in data["blockers"]:
                        print(f"    - {b}")
                return 0
            limit = getattr(args, "limit", 50)
            rows = list_request_readiness(conn, limit=limit)
            if not rows:
                print("Sin readiness calculado. Ejecuta: python3 emuwarez_uploader.py requests readiness-refresh")
                return 0
            _print_table(
                ["ID", "Título", "Estado", "Acción", "Candidato"],
                [
                    [
                        r["request_item_id"],
                        (r.get("title") or "")[:40],
                        r["status"],
                        r.get("recommended_action") or "—",
                        f"#{r.get('best_library_item_id')}" if r.get("best_library_item_id") else "—",
                    ]
                    for r in rows
                ],
            )
            return 0
        if args.requests_command == "candidates":
            from ..services.request_readiness import get_candidates_for_request
            items = get_candidates_for_request(args.id, conn)
            if not items:
                print(f"Sin candidatos para petición {args.id}. Ejecuta: python3 emuwarez_uploader.py requests readiness-refresh")
                return 0
            _print_table(
                ["Rank", "Lib ID", "Título", "Compat.", "Readiness", "Acción"],
                [
                    [
                        c["candidate_rank"],
                        c["library_item_id"],
                        (c.get("lib_title") or "")[:35],
                        f"{c.get('compatibility_score', 0):.0f}",
                        c.get("readiness_status") or "—",
                        c.get("recommended_action") or "—",
                    ]
                    for c in items
                ],
            )
            return 0
    return 1


def cmd_missing(args) -> int:
    with _open_conn(args) as conn:
        if args.missing_command == "list":
            rows = library_service.list_missing(conn, limit=args.limit)
            _print_table(
                ["ID", "Tipo", "Petición", "Origen", "Título"],
                [[r["id"], r["item_type"], r["request_status"], r["instance_name"], r["title"]] for r in rows],
            )
            return 0
        if args.missing_command == "create-request":
            print("⚠ Crear peticiones EMU está preparado, pero no activado todavía.")
            print("  Cuando capturemos el POST real, este comando usará el LibraryItem indicado.")
            return 0
    return 1
