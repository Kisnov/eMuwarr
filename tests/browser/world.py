"""What the app finds outside: a Radarr with one movie, TMDb and the tracker, answered by host."""
from __future__ import annotations

from pathlib import Path

import httpx

from emuwarr.services.trackers import TRACKERS
from tests.http_falso import respuesta

RADARR = "http://radarr.test:7878"
TITLE = "Película de Prueba"
TMDB_ID, IMDB_ID = 900001, "tt9000001"
OTHER_TRACKER = TRACKERS["nobs"]


class World:
    """`rejected_keys` holds the keys the services answer 401 to. A request nobody here answers for ends up in
    `unknown`, and the test fails."""

    def __init__(self, film: Path):
        self.film = film
        self.requests: list[dict] = []
        self.rejected_keys: set[str] = set()
        self.unknown: list[str] = []

    def answer(self, request: httpx.Request):
        service = {"radarr.test": self._radarr, "api.themoviedb.org": self._tmdb, "emu-warez.com": self._tracker,
                   httpx.URL(OTHER_TRACKER.url).host: self._tracker, "pixhost.cc": lambda path: {}, "127.0.0.1": self._version}.get(request.url.host, lambda path: None)
        found = service(request.url.path)
        if found is None:
            self.unknown.append(f"{request.method} {request.url.host}{request.url.path}")
            return respuesta(404, json={"message": "not found"})
        if self._keys(request) & self.rejected_keys:
            return respuesta(401, json={"message": "Unauthenticated."})
        return respuesta(200, json=found)

    @staticmethod
    def _keys(request: httpx.Request) -> set[str | None]:
        params, headers = request.url.params, request.headers
        return {headers.get("X-Api-Key"), headers.get("Authorization", "").removeprefix("Bearer "),
                params.get("api_key"), params.get("api_token")}

    @staticmethod
    def _version(path: str):
        return {"/latest.json": {}}.get(path)  # the address tests/conftest.py gives the version check

    def _radarr(self, path: str):
        movie = {
            "id": 1, "title": TITLE, "originalTitle": TITLE, "year": 2024, "tmdbId": TMDB_ID, "imdbId": IMDB_ID,
            "path": str(self.film.parent), "hasFile": True, "monitored": True, "status": "released", "images": [],
            "originalLanguage": {"id": 3, "name": "Spanish"},
            "movieFile": {
                "id": 1, "movieId": 1, "path": str(self.film), "relativePath": self.film.name,
                "size": self.film.stat().st_size, "releaseGroup": "GRUPO", "dateAdded": "2024-01-01T00:00:00Z",
                "quality": {"quality": {"id": 3, "name": "WEBDL-1080p", "source": "webdl", "resolution": 1080}},
                "languages": [{"id": 3, "name": "Spanish"}],
            },
        }
        return {
            "/api/v3/system/status": {"version": "5.0.0", "appName": "Radarr"},
            "/api/v3/rootfolder": [{"id": 1, "path": str(self.film.parents[1]), "accessible": True}],
            "/api/v3/movie": [movie],
            "/api/v3/movie/1": movie,
            "/api/v3/queue": {"page": 1, "pageSize": 1000, "totalRecords": 0, "records": []},
            "/api/v3/history": {"page": 1, "pageSize": 50, "totalRecords": 0, "records": []},
            "/api/v3/command": {"id": 1, "status": "completed"},
            "/api/v3/command/1": {"id": 1, "status": "completed"},
        }.get(path)

    def _tmdb(self, path: str):
        return {
            "/3/configuration": {"images": {}},
            f"/3/movie/{TMDB_ID}": {
                "id": TMDB_ID, "imdb_id": IMDB_ID, "title": TITLE, "original_title": TITLE, "original_language": "es",
                "release_date": "2024-01-01", "runtime": 1, "genres": [], "videos": {"results": []},
            },
            f"/3/movie/{TMDB_ID}/watch/providers": {"id": TMDB_ID, "results": {}},
        }.get(path)

    def _tracker(self, path: str):
        return {
            "/api/user": {"username": "usuario", "group": "User", "uploaded": "1 TiB", "downloaded": "1 TiB",
                          "ratio": "1.00", "buffer": "0 B", "seeding": 1, "leeching": 0, "seedbonus": "0",
                          "hit_and_runs": 0},
            "/api/torrents/filter": {"data": [], "links": {"next": None}, "meta": {"total": 0, "last_page": 1}},
            "/api/torrents/999999": {"type": "torrent", "id": "999999", "attributes": {
                "seeders": 3, "leechers": 1, "times_completed": 12, "freeleech": "0%", "double_upload": False}},
            "/api/requests/filter": {"data": self.requests, "links": {"next": None},
                                     "meta": {"total": len(self.requests), "last_page": 1}},
        }.get(path)
