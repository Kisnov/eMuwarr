import asyncio
from difflib import SequenceMatcher
from typing import Dict, Optional, Tuple

import langcodes
from imdbinfo import get_movie, search_title

from src.utils.console import console, log

# IMDb title types that are one episode of something, never the title of a film.
EPISODE_KINDS = ("tvEpisode", "podcastEpisode")


class IMDbHandler:
    """Handler for IMDb API operations using imdbinfo library."""

    async def get_imdb_info(self, imdb_id: str, meta: Dict) -> Dict:
        if int(imdb_id) == 0:
            return self._fallback_from_meta(meta)

        try:
            info = get_movie(imdb_id)
            if not info or not info.title:
                raise ValueError("Movie not found")

            aka, lang = self._get_aka(info)

            default_title = meta.get("title", "")
            return {
                "title": info.title or default_title,
                "year": info.year or meta["year"],
                "aka": aka,
                "akas": [],
                "type": info.kind,
                "imdbID": info.imdbId or f"tt{imdb_id.zfill(7)}",
                "runtime": str(info.duration) if info.duration else "",
                "cover": info.cover_url or meta.get("poster", ""),
                "plot": info.plot or meta.get("overview", ""),
                "genres": ", ".join(info.genres) if info.genres else "",
                "keywords": ", ".join(info.storyline_keywords) if info.storyline_keywords else "",
                "soundmix": info.sound_mixes[0] if info.sound_mixes else None,
                "countries_of_origin": info.countries or [],
                "original_language": self._normalize_language(info.languages),
                "directors": [f"nm{d.imdb_id}" for d in info.directors] if info.directors else "",
            }
        except Exception as e:
            log.error(f"Failed to fetch IMDb info for ID {imdb_id}: {str(e)}")
            return self._fallback_from_meta(meta)

    def _normalize_language(self, languages: list) -> Optional[str]:
        return languages[0] if len(languages) == 1 else None

    def _fallback_from_meta(self, meta: Dict) -> Dict:
        """Provide fallback data from meta if IMDb fetch fails."""
        return {
            "title": meta["title"],
            "year": meta["year"],
            "aka": "",
            "akas": [],
            "type": None,
            "runtime": meta.get("runtime", "60"),
            "cover": meta.get("poster", ""),
            "plot": meta.get("overview", ""),
            "genres": meta.get("genres", ""),
            "soundmix": None,
            "countries_of_origin": [],
            "original_language": meta.get("original_language"),
            "directors": meta.get("tmdb_directors", []),
        }

    async def search_imdb(self, filename: str, search_year: int) -> str:
        """Search IMDb for a movie by filename and year; an episode is never a match."""
        try:
            results = search_title(filename)
            for movie in results.titles:
                if getattr(movie, "kind", None) in EPISODE_KINDS:
                    continue
                if movie.title and filename.lower() in movie.title.lower() and movie.year == search_year:
                    return movie.id
            return "0"
        except Exception as e:
            log.error(f"IMDb search failed for {filename} ({search_year}): {str(e)}")
            return "0"

    async def is_episode(self, imdb_id: str) -> bool:
        """True when IMDb says the title is a TV episode. A lookup that fails says False: this check never blocks an upload."""
        try:
            info = await asyncio.to_thread(get_movie, str(imdb_id).replace("tt", ""))
        except Exception as e:
            log.error(f"IMDb lookup of {imdb_id} to check its type failed: {str(e)}")
            return False
        return getattr(info, "kind", None) in EPISODE_KINDS

    async def drop_episode_id(self, meta: Dict) -> Dict:
        """For a film, drop an IMDb id that is a TV episode (a wrong TMDb or TVmaze link, or a bad search hit).

        The id is cleared and one search that skips episodes takes its place. Series keep theirs.
        """
        if meta.get("category") != "MOVIE":
            return meta
        imdb_id = str(meta.get("imdb_id") or "0").replace("tt", "")
        if not imdb_id.isdigit() or int(imdb_id) == 0 or not await self.is_episode(imdb_id):
            return meta
        console.print(f"[yellow]La coincidencia de IMDb (tt{imdb_id}) es un episodio de TV y se ignora para esta película")
        meta["imdb_id"] = "0"
        meta["imdb"] = ""
        meta.pop("imdb_info", None)
        replacement = await self.search_imdb(meta.get("filename", ""), meta.get("search_year"))
        # The search skips known episode kinds; a result with no kind is checked here before it is trusted.
        if replacement != "0" and replacement != imdb_id and not await self.is_episode(replacement):
            meta["imdb_id"] = replacement
            meta["imdb"] = f"tt{replacement}"
        return meta

    async def find_aka(self, imdb_id: str) -> Tuple[str, Optional[str]]:
        """Fetch IMDb AKA and original language."""
        if imdb_id == "0":
            return "", None
        try:
            movie = get_movie(imdb_id)
            if not movie:
                return "", None

            aka, lang = self._get_aka(movie)
            return (f" AKA {aka}" if aka else "", lang)
        except Exception as e:
            log.error(f"Failed to get IMDb AKA for ID {imdb_id}: {str(e)}")
            return "", None

    def _get_aka(self, info) -> Tuple[str, Optional[str]]:
        """AKA from the localized title if not english; IMDb's AKA list is not asked for (its GraphQL answers 403)."""
        orig_lang = (info.languages[0] if info.languages else "").lower()

        if orig_lang == "en":
            return "", self._normalize_language(info.languages)

        if info.title_localized and info.title_localized != info.title:
            try:
                localized_lang_code = langcodes.find(info.title_localized).language
                orig_lang_code = langcodes.find(orig_lang).language
                if localized_lang_code == orig_lang_code:
                    return info.title_localized, self._normalize_language(info.languages)
            except LookupError:
                pass

        return "", self._normalize_language(info.languages)

    async def imdb_other_meta(self, meta: Dict) -> Dict:
        """Update meta with additional IMDb metadata."""
        meta["imdb_info"] = await self.get_imdb_info(meta["imdb_id"], meta)
        meta.update({
            "title": meta["imdb_info"]["title"],
            "aka": meta["imdb_info"]["aka"],
            "poster": meta["imdb_info"]["cover"],
            "original_language": meta["imdb_info"]["original_language"],
            "overview": meta["imdb_info"]["plot"],
        })

        if meta["aka"]:
            difference = SequenceMatcher(None, meta["title"].lower(), meta["aka"].lower()).ratio()
            if difference >= 0.9 or meta["aka"].strip() == "" or meta["aka"].lower() in meta["title"].lower():
                meta["aka"] = ""
            if f"({meta['year']})" in meta["aka"]:
                meta["aka"] = meta["aka"].replace(f"({meta['year']})", "").strip()
        return meta
