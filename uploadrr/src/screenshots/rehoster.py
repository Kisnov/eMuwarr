from pathlib import Path
from typing import Dict, List, Set
from urllib.parse import urlparse

from src.utils.console import log

from .generator import ScreenshotGenerator
from .up2host import AllHostsFailedError, ScreenshotUploader

# The domain an image host id serves its images from (imgbb's are on ibb.co); any other whitelist entry is a domain.
# The app keeps a copy (services/upload_execution/capturas_alojadas.py).
IMGHOST_DOMAINS = {
    "imgbox": "imgbox.com", "fastpic": "fastpic.org", "imgbb": "ibb.co", "lensdump": "lensdump.com",
    "ptscreens": "ptscreens.com", "onlyimage": "onlyimage.org", "imghost": "imghost.dev", "pixhost": "pixhost.to",
    "ptpimg": "ptpimg.me",
}


class RehostManager:
    def __init__(self, config, base_dir, uploader: ScreenshotUploader):
        self.config = config
        self.base_dir = base_dir
        self.uploader = uploader

    async def ensure_compliance(self, meta: Dict, tracker_whitelists: Dict[str, List[str]]) -> Dict:
        if meta.get("skip_imghost_upload", False) or not tracker_whitelists:
            log.debug("Skipping rehosting: upload skipped or no tracker whitelists")
            return meta

        meta["rehost_list"] = meta.get("rehost_list", {})
        base_images = meta.get("image_list", {"main": [], "episodes": {}})
        screens_count = meta.get("screens", 3)
        per_episode = self.config["SCREENS"].get("per_episode", 3)

        for tracker, whitelist in tracker_whitelists.items():
            if not whitelist:
                log.debug(f"Skipping tracker {tracker}: empty whitelist")
                continue
            whitelist_hosts = set(whitelist)
            compliant_main = self._get_compliant_images(base_images["main"], meta["rehost_list"], whitelist_hosts, screens_count)
            if len(compliant_main) < screens_count:
                log.debug(f"Need to rehost {screens_count - len(compliant_main)} main images for tracker {tracker}")
                viable_hosts = self._get_viable_hosts(self.config, meta, {tracker: whitelist})
                # Filter out hosts already in rehost_list with sufficient images
                viable_hosts = [
                    h
                    for h in viable_hosts
                    if h not in meta["rehost_list"] or len(meta["rehost_list"].get(h, {}).get("main", [])) < screens_count
                ]
                if viable_hosts:
                    target_host = viable_hosts[0]
                    log.debug(f"Rehosting to {target_host} for tracker {tracker}")
                    rehosted = await self._rehost_images(
                        meta, base_images["main"], compliant_main, screens_count - len(compliant_main), target_host
                    )
                    meta["rehost_list"].setdefault(target_host, {"main": [], "episodes": {}})
                    alojadas = meta["rehost_list"][target_host]
                    alojadas["main"] = self._sumar(alojadas.get("main", []), rehosted)[-screens_count:]
                    log.debug(f"Stored {len(rehosted)} rehosted main images in rehost_list[{target_host}]")
                else:
                    log.warning(
                        f"No viable hosts available for tracker {tracker} to rehost {screens_count - len(compliant_main)} main images"
                    )
            else:
                log.debug(f"Skipping rehost for tracker {tracker}: {len(compliant_main)} compliant main images found")

            if meta.get("tv_pack") == 1:
                for ep_name, ep_images in base_images.get("episodes", {}).items():
                    compliant_ep = self._get_compliant_images(
                        ep_images, meta["rehost_list"], whitelist_hosts, per_episode, episode=ep_name
                    )
                    if len(compliant_ep) < per_episode:
                        log.debug(
                            f"Need to rehost {per_episode - len(compliant_ep)} images for episode {ep_name} and tracker {tracker}"
                        )
                        viable_hosts = self._get_viable_hosts(self.config, meta, {tracker: whitelist})
                        viable_hosts = [
                            h
                            for h in viable_hosts
                            if h not in meta["rehost_list"]
                            or len(meta["rehost_list"].get(h, {}).get("episodes", {}).get(ep_name, [])) < per_episode
                        ]
                        if viable_hosts:
                            target_host = viable_hosts[0]
                            log.debug(f"Rehosting episode {ep_name} to {target_host} for tracker {tracker}")
                            try:
                                rehosted = await self._rehost_images(
                                    meta, ep_images, compliant_ep, per_episode - len(compliant_ep), target_host,
                                    episode=ep_name,
                                )
                            except AllHostsFailedError as e:
                                # The episode keeps the screenshots it has: its own failure doesn't stop the upload.
                                log.warning(f"No se pudieron realojar las capturas del capítulo {ep_name} en {target_host}: {e}")
                                continue
                            meta["rehost_list"].setdefault(target_host, {"main": [], "episodes": {}})
                            del_capitulo = meta["rehost_list"][target_host].setdefault("episodes", {}).setdefault(ep_name, [])
                            del_capitulo[:] = self._sumar(del_capitulo, rehosted)[-per_episode:]
                            log.debug(f"Stored {len(rehosted)} rehosted images for episode {ep_name} in rehost_list[{target_host}]")
                        else:
                            log.warning(
                                f"No viable hosts available for tracker {tracker} to rehost {per_episode - len(compliant_ep)} images for episode {ep_name}"
                            )
                    else:
                        log.debug(
                            f"Skipping rehost for episode {ep_name} and tracker {tracker}: {len(compliant_ep)} compliant images found"
                        )
        return meta

    def _get_compliant_images(
        self, images: List, rehost_images: Dict[str, Dict], whitelist_hosts: Set[str], count: int, episode: str = None
    ) -> List:
        """`episode`: count that episode's rehosted images, not the main ones (which aren't in its description)."""
        compliant = []

        # Check image_list images
        for img in images:
            if not all(img.get(k) for k in ("img_url", "raw_url", "web_url")):
                log.debug(f"Skipping image_list image due to missing keys: {img}")
                continue
            if self._en_hosts(img, whitelist_hosts):
                compliant.append(img)
            if len(compliant) >= count:
                break

        # Check rehost_list images for each whitelisted host
        for host in whitelist_hosts:
            alojadas = rehost_images.get(host, {})
            rehost_main = (alojadas.get("episodes", {}).get(episode, []) if episode is not None
                           else alojadas.get("main", []))
            for img in rehost_main:
                if not all(img.get(k) for k in ("img_url", "raw_url", "web_url")):
                    log.debug(f"Skipping rehost_list[{host}] image due to missing keys: {img}")
                    continue
                if self._en_hosts(img, {host}):
                    compliant.append(img)
                else:
                    log.debug(f"Image in rehost_list[{host}] does not match host {host}: {img.get('img_url', '')}")
                if len(compliant) >= count:
                    break

        log.debug(
            f"Found {len(compliant)} compliant images out of {len(images)} image_list and {sum(len(r.get('main', [])) for r in rehost_images.values())} rehost_list images for whitelist: {whitelist_hosts}"
        )
        return compliant[:count]

    @staticmethod
    def _sumar(guardadas: List, nuevas: List) -> List:
        """The images already rehosted to a host followed by the new ones: a rehost only asks for the shortfall, so
        replacing the list would drop the ones that already counted. A stored image missing a URL (not usable) or
        uploaded again (same local file, else same URL) gives way to the new upload."""
        def clave(img):
            return img.get("local_file") or img.get("img_url") or img.get("raw_url") or img.get("web_url")

        nuevas = [img for img in nuevas if isinstance(img, dict)]
        repetidas = {clave(img) for img in nuevas} - {None, ""}
        juntas = [img for img in guardadas if isinstance(img, dict) and all(img.get(k) for k in ("img_url", "raw_url", "web_url"))
                  and clave(img) not in repetidas]
        vistas = set()
        salida = []
        for img in [*juntas, *nuevas]:
            k = clave(img)
            if k and k in vistas:
                continue
            if k:
                vistas.add(k)
            salida.append(img)
        return salida

    async def _rehost_images(self, meta, base_images, compliant, shortfall, target_host, episode=None):
        """`episode`: make up a shortfall with that episode's regenerated screenshots, not the main ones."""
        tmp_dir = self.base_dir / "tmp" / meta["uuid"]
        # A screenshot already rehosted to an allowed host (same local file) is not uploaded again.
        ya = {img.get("local_file") for img in compliant if img.get("local_file")}
        to_rehost = [img for img in base_images if img not in compliant and img.get("local_file") not in ya
                     and Path(tmp_dir / img["local_file"]).exists()][:shortfall]
        log.debug(f"Selected {len(to_rehost)} images to rehost to {target_host}: {[img['local_file'] for img in to_rehost]}")
        if len(to_rehost) < shortfall:
            log.debug(f"Generating {shortfall - len(to_rehost)} additional screenshots to meet shortfall")
            generator = ScreenshotGenerator(self.config, self.base_dir)
            new_screens = await generator.generate_screenshots(meta, meta["filename"], meta["uuid"])
            nuevas = new_screens.get("episodes", {}).get(episode, []) if episode is not None else new_screens["main"]
            elegidas = ya | {img.get("local_file") for img in to_rehost}  # already hosted or already picked
            nuevas = [img for img in nuevas if img.get("local_file") not in elegidas]
            to_rehost.extend(nuevas[: shortfall - len(to_rehost)])
            log.debug(f"After generation, {len(to_rehost)} images to rehost: {[img['local_file'] for img in to_rehost]}")
        rehosted = await self.uploader.upload_screenshots(meta, {"main": to_rehost}, [target_host], meta.get("tracker_whitelists", {}))
        log.debug(f"Rehosted {len(rehosted['main'])} images to {target_host}: {[img.get('img_url', '') for img in rehosted['main']]}")
        return rehosted["main"]

    @staticmethod
    def _en_hosts(img: Dict, whitelist: Set[str]) -> bool:
        """Both URLs a description embeds (the full image and its preview) are on one of `whitelist`'s hosts."""
        return all(RehostManager._extract_host(img.get(k) or "", whitelist) for k in ("raw_url", "img_url"))

    @staticmethod
    def _extract_host(url: str, whitelist: Set[str]) -> str:
        if not whitelist:
            return urlparse(url).hostname or ""
        hostname = urlparse(url).hostname or ""
        for wl in whitelist:
            domain = IMGHOST_DOMAINS.get(wl, wl)
            if hostname == domain or hostname.endswith("." + domain):
                return wl
        return ""

    @staticmethod
    def _get_viable_hosts(config, meta: Dict, tracker_whitelists: Dict[str, List[str]]) -> List[str]:
        all_whitelists = [set(hosts) for hosts in tracker_whitelists.values() if hosts]
        merged_whitelist = set.intersection(*all_whitelists) if all_whitelists else None  # None means "allow all"

        preferred = []
        if meta.get("imghost"):
            preferred.append(meta["imghost"])
        preferred.extend(config["SCREENS"].get("img_hosts", []))
        preferred.append("imgbox")

        if merged_whitelist is not None:
            filtered = [host for host in preferred if host in merged_whitelist]
            if filtered:
                return filtered
            return list(merged_whitelist)  # fallback to whitelist order if nothing matched
        else:
            return preferred  # unrestricted
