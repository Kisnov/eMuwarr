import os
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List
from urllib.parse import urlparse

import aiofiles
import requests

from src.progress import ProgressManager
from src.utils import eventos
from src.utils.bbcode import BBCODE, comparison_image_urls

from .console import log


# Aviso de eMuwarez para las subidas de menos de 720p (ver edit_desc).
AVISO_BAJA_CALIDAD = (
    "[center]\n"
    "[color=#e74c3c][size=28][b]⚠ AVISO ⚠[/b][/size][/color]\n\n"
    "[size=18]Esta calidad se acepta de manera [b]excepcional y temporal[/b].[/size]\n\n"
    "[size=18]Será reemplazada en cuanto esté disponible una versión en mayor calidad.[/size]\n\n"
    "[i]Gracias por su comprensión.[/i]\n"
    "[/center]\n\n"
)

_LITERAL_BLOCK = re.compile(
    r"\[(?P<tag>code|pre|noparse)(?:=[^\]\r\n]*)?\].*?(?:\[/(?P=tag)\]|\Z)",
    re.IGNORECASE | re.DOTALL,
)
_DESCRIPTION_MARKUP = re.compile(
    r"\[comparison=(?P<comparison_sources>[^\]]*)\](?P<comparison_body>.*?)\[/comparison\]"
    r"|(?:\[url=(?P<link>https?://[^\s\[\]<>]+)\]\s*)?"
    r"\[img(?:=\d+(?:x\d+)?|[ \t]+[^\]\r\n]+)?\]\s*"
    r"(?P<image>https?://[^\s\[\]<>]+)\s*\[/img\](?(link)\s*\[/url\])",
    re.IGNORECASE | re.DOTALL,
)


def _description_sections(description: str):
    """Yield visible text followed by its next literal block, if any."""
    offset = 0
    for block in _LITERAL_BLOCK.finditer(description):
        yield description[offset:block.start()], block[0]
        offset = block.end()
    yield description[offset:], ""


def _embedded_images(description: str) -> set[tuple[str, str]]:
    """Find rendered images, including complete comparison rows."""
    images = set()
    for visible, _ in _description_sections(description):
        for match in _DESCRIPTION_MARKUP.finditer(visible):
            if match["image"]:
                images.add((match["link"] or "", match["image"]))
            elif match["comparison_body"]:
                urls = comparison_image_urls(match["comparison_body"])
                columns = len(match["comparison_sources"].split(","))
                images.update(("", url) for url in urls[:len(urls) - len(urls) % columns])
    return images


def _known_image_groups(meta):
    """Yield the original and rehosted captures before destination-specific selection."""
    original = meta.get("image_list") or {}
    if isinstance(original, list):
        yield original
        original = {}
    for images in (original, *(meta.get("rehost_list") or {}).values()):
        yield images.get("main", [])
        yield from images.get("episodes", {}).values()


def _manual_image_urls(embedded_images, groups) -> set[str]:
    """Resolve embedded previews to the full image when the match is unambiguous."""
    if not embedded_images:
        return set()

    sources = {}
    for group in groups:
        for image in group:
            if not isinstance(image, dict):
                continue
            raw_url = image.get("raw_url")
            if isinstance(raw_url, str) and raw_url.strip():
                sources.setdefault(raw_url, set()).add(raw_url)
                if isinstance(preview := image.get("img_url"), str):
                    sources.setdefault(preview, set()).add(raw_url)

    manual = set()
    for link, url in embedded_images:
        candidates = sources.get(url, ())
        if link in candidates:
            manual.add(link)
        elif not candidates or url in candidates:
            manual.add(url)
        elif len(candidates) == 1:
            manual.update(candidates)
        # A preview shared by several captures cannot identify an extra distinct image.
    return manual


@dataclass
class DescControl:
    """Controller for description handling via comment"""

    as_is: bool = False
    include_screens: bool = True
    include_logo: bool = True
    include_trailer: bool = True
    include_signature: bool = True
    modify_img_size: bool = True
    include_disc_info: bool = True

    @staticmethod
    def from_markers(marker_str: str) -> "DescControl":
        control = DescControl()
        if not marker_str.startswith("# USE:"):
            return control

        options = marker_str[len("# USE:") :].strip().split("+")
        main_option = options[0].lower()

        if main_option == "as-is":
            control.as_is = True
            control.include_screens = False
            control.include_logo = False
            control.include_trailer = False
            control.include_signature = False
            control.include_disc_info = False
        elif main_option == "signature-only":
            control.as_is = False
            control.include_screens = False
            control.include_logo = False
            control.include_trailer = False
            control.include_signature = True
            control.include_disc_info = False
        elif main_option == "full":
            control.as_is = False
        else:
            control.as_is = False
            control.include_screens = "screens" in options
            control.include_logo = "logo" in options
            control.include_trailer = "trailer" in options
            control.include_signature = "signature" in options or "sig" in options
            control.include_disc_info = "disc" in options

        if "no-imgsize" in marker_str.lower():
            control.modify_img_size = False

        return control


class DescGenerator:
    """
    Utility for generating descriptions based on metadata.
    Handles templates, NFO, links, and custom files.
    Also handles formatting for specific trackers.
    """

    def __init__(self, config: Dict, base_dir: Path):
        self.config = config
        self.base_dir = base_dir
        self.pm = ProgressManager.get_instance()

    async def read_log_file(self, log_file):
        """Reads a log file, attempting different encodings."""
        encodings = ["utf-16", "utf-8", "latin-1"]

        for encoding in encodings:
            try:
                async with aiofiles.open(log_file, "r", encoding=encoding, errors="ignore" if encoding == "latin-1" else None) as log:
                    return await log.read()
            except (UnicodeDecodeError, UnicodeError):
                continue
            except Exception as e:
                return f"Error reading log file: {str(e)}"

        return "Error: Could not decode file with any supported encoding"

    async def gen_desc(self, meta: Dict) -> Dict:
        desclink = meta.get("desclink", None)
        auto_desc = meta.get("auto_desc", False) or self.config["AUTO"].get("always_aid", False)
        nfo_file = meta.get("nfo_file", None)
        description_path = self.base_dir / "tmp" / f"{meta['uuid']}" / "DESCRIPTION.txt"
        descfile_content = ""

        if self.pm:
            self.pm.update("Generating description...")

        description_path.parent.mkdir(parents=True, exist_ok=True)

        async with aiofiles.open(description_path, "w", newline="", encoding="utf-8") as description:
            # Try Jinja2 template
            if meta.get("desc_template"):
                from jinja2 import Template

                template_path = Path(meta["base_dir"]) / "data" / "templates" / f"{meta['desc_template']}.txt"
                if template_path.is_file():
                    with open(template_path, "r", encoding="utf-8") as f:
                        desc_template = Template(f.read())
                        template_desc = desc_template.render(meta)
                        if template_desc.strip():
                            await description.write(template_desc)
                            await description.write("\n")

            # Add NFO file if requested
            if meta["nfo"] and nfo_file:
                nfo_path = Path(nfo_file)
                if nfo_path.is_file():
                    async with aiofiles.open(nfo_path, "r", encoding="utf-8") as nfo_f:
                        nfo_content = await nfo_f.read()
                    await description.write("\n[code]")
                    await description.write(nfo_content)
                    await description.write("[/code]\n")
                    meta["description"] = "CUSTOM"

            if desclink:
                parsed = urllib.parse.urlparse(desclink.replace("/raw/", "/"))
                split_path = parsed.path.strip("/").split("/")
                if len(split_path) > 1:
                    new_path = "/" + "/".join(split_path[:-1] + ["raw", split_path[-1]])
                else:
                    new_path = "/raw" + parsed.path

                raw_url = parsed._replace(path=new_path)
                raw_str = urllib.parse.urlunparse(raw_url)
                response = requests.get(raw_str, timeout=30)
                response.raise_for_status()  # a 404 page must not become the description
                response.encoding = "utf-8"
                await description.write(response.text)
                await description.write("\n")
                meta["description"] = "CUSTOM"

            # Auto-desc from local file
            if auto_desc:
                path = Path(meta.get("path", ""))
                uuid = meta.get("uuid", "")
                if uuid:
                    uuid = Path(uuid).stem
                desc_folder = self.config["AUTO"].get("description_folder")
                descfile = None

                if desc_folder:
                    desc_folder = Path(desc_folder)
                    if desc_folder.is_dir():
                        potential_file = desc_folder / f"{uuid}.txt"
                        if potential_file.is_file():
                            descfile = potential_file

                if descfile is None and path.exists():
                    if path.is_file():
                        descfile = path.with_suffix(".txt")
                        if not descfile.is_file():
                            descfile = path.parent / f"{uuid}.txt"
                    elif path.is_dir():
                        descfile = path / f"{uuid}.txt"
                        if not descfile.is_file():
                            descfile = path / "description.txt"

                if descfile and descfile.is_file():
                    async with aiofiles.open(descfile, "r", encoding="utf-8") as f:
                        descfile_content = await f.read()
                    has_marker = any(line.strip().startswith("# USE:") for line in descfile_content.splitlines())
                    marker = "" if has_marker else "# USE: full\n"
                    await description.write("\n" + marker + descfile_content + "\n")
                    meta["description"] = "CUSTOM"

            # Manual desc
            desc = meta.get("desc")
            if desc and desc != descfile_content:
                await description.write("\n" + desc + "\n")
                meta["description"] = "CUSTOM"

            # External descfile
            descfile_path = meta.get("descfile")
            if descfile_path:
                p = Path(descfile_path)
                if p.is_file():
                    async with aiofiles.open(p, "r", encoding="utf-8") as f:
                        descfile_text = await f.read()
                    await description.write("\n" + descfile_text + "\n")
                    meta["description"] = "CUSTOM"

        if self.pm:
            self.pm.update("Description generation complete")

        return meta

    async def edit_desc(
        self, meta: Dict, tracker: str, comparison: bool = False, desc_header: str = "",
        whitelist: List[str] = None, *, validation: Dict = None,
    ):
        """Main method to format description for trackers."""
        # Read base description
        base_description_path = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / "DESCRIPTION.txt"
        async with aiofiles.open(base_description_path, "r", encoding="utf-8") as basefile:
            base = await basefile.read()

        # Parse control markers
        control = DescControl()
        lines = base.splitlines()
        filtered_lines = []
        for line in lines:
            if line.strip().startswith("# USE:"):
                control = DescControl.from_markers(line.strip())
                # Don't add the control line to the base content
            else:
                filtered_lines.append(line)
        base = "\n".join(filtered_lines)

        # Open output file
        output_description_path = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / f"[{tracker}]DESCRIPTION.txt"
        async with aiofiles.open(output_description_path, "w", encoding="utf-8") as descfile:
            # Lo pide eMuwarr (-avbc) cuando el vídeo es de menos de 720p. Va siempre lo primero, también con
            # «# USE: as-is»: eMuwarez solo acepta esa calidad con este aviso. La música no: create_music_description
            # reabre este mismo fichero y lo que quedase aquí en el búfer pisaría el principio de lo suyo.
            if tracker == "EMU" and meta.get("aviso_baja_calidad") and not meta.get("is_music"):
                await descfile.write(AVISO_BAJA_CALIDAD)

            if desc_header:
                await descfile.write(desc_header)

            bbcode = BBCODE()

            # Write media elements (trailer/logo)
            if (
                not control.as_is
                and (control.include_trailer or control.include_logo)
            ):
                await self._write_media_elements(descfile, meta, tracker, control)

            # Write disc info if enabled
            if control.include_disc_info and not control.as_is:
                await self._write_disc_info(descfile, meta.get("discs", []))

            # Process base description
            desc = base
            if not control.as_is:
                desc = bbcode.convert_pre_to_code(desc)
                desc = bbcode.convert_hide_to_spoiler(desc)
                if tracker in ("LDU", "BLU", "LST", "RHD", "RF", "AITHER"):
                    comparison = True
                if not comparison:
                    desc = "".join(
                        bbcode.convert_comparison_to_collapse(text, 1000) + literal
                        for text, literal in _description_sections(desc)
                    )
            await descfile.write(desc)

            # Handle music Description
            if meta.get("is_music", False):
                await self.create_music_description(meta, tracker)
                return  # Music has its own flow, skip further processing

            # Write images
            screen_count, total = await self._write_images(
                descfile, meta, tracker, whitelist, control, embedded_images=_embedded_images(desc),
            )

            # Write signature
            if control.include_signature and not control.as_is:
                await self._write_signature(descfile, meta, tracker)

        if validation:
            minimum = validation.get("min_screens", 0)
            maximum = validation.get("max_screens", 0)
            outside = None
            if total < minimum:
                outside = total
                log.warning("%s: Capturas en la descripción: %d, por debajo del mínimo de %d.", tracker, total, minimum)
            elif maximum and screen_count > maximum:
                outside = screen_count
                log.warning(
                    "%s: El número de capturas añadidas por Uploadrr (%d) supera el máximo de %d.",
                    tracker, screen_count, maximum,
                )
            if outside is not None:
                eventos.emitir(
                    "aviso", codigo="capturas_fuera_de_rango",
                    datos={"capturas": outside, "minimo": minimum, "maximo": maximum},
                )

    async def _write_disc_info(self, descfile, discs: List[Dict]):
        """Helper method to write disc information"""
        if not discs:
            return

        if discs[0]["type"] == "DVD":
            await descfile.write(f"[spoiler=VOB MediaInfo][code]{discs[0]['vob_mi']}[/code][/spoiler]\n\n")

        if len(discs) >= 2:
            for disc in discs[1:]:
                if disc["type"] == "BDMV":
                    await descfile.write(f"[spoiler={disc.get('name', 'BDINFO')}][code]{disc['summary']}[/code][/spoiler]\n\n")
                elif disc["type"] == "DVD":
                    await descfile.write(f"{disc['name']}:\n")
                    await descfile.write(
                        f"[spoiler={os.path.basename(disc['vob'])}][code][{disc['vob_mi']}[/code][/spoiler] "
                        f"[spoiler={os.path.basename(disc['ifo'])}][code][{disc['ifo_mi']}[/code][/spoiler]\n\n"
                    )
                elif disc["type"] == "HDDVD":
                    await descfile.write(f"{disc['name']}:\n")
                    await descfile.write(
                        f"[spoiler={os.path.basename(disc['largest_evo'])}][code][{disc['evo_mi']}[/code][/spoiler]\n\n"
                    )

    async def _write_media_elements(self, descfile, meta: Dict, tracker: str, control: DescControl):
        """Helper method to write trailer and logo based on control"""
        if control.include_trailer and tracker not in ("AITHER", "CBR", "OE", "TMG", "TL"):
            # Originally MOVIE-only — TMDb has trailers for TV/anime too
            # (confirmed: One Piece's own TMDb entry has one), the category
            # gate was just never extended. meta["youtube"] is already
            # resolved at the SERIES level for a season/series upload (its
            # own tmdb id, not a per-episode one), so no extra lookup needed.
            if self.config["DEFAULT"].get("add_trailer", False) and meta.get("category") in ("MOVIE", "TV"):
                if key := meta.get("youtube"):
                    await descfile.write(f"[center][youtube]{key}[/youtube][/center]")

        if control.include_logo and self.config["DEFAULT"].get("add_logo", False):
            if logo := meta.get("logo"):
                logo_size = self.config["DEFAULT"].get("logo_size", 420)
                await descfile.write(f"[center][img={logo_size}]{logo}[/img][/center]")

    async def _get_valid_images(self, meta: Dict, tracker: str, whitelist: List[str] = None):
        """Helper method to get valid images based on whitelist."""
        whitelist = whitelist if whitelist is not None else []
        num_screens = int(meta.get("screens", 0)) or 3
        per_episode = self.config["SCREENS"].get("per_episode", 3) if meta.get("per_episode_screens", True) else 0

        normalized_whitelist = {host.split(".")[0] if "." in host else host for host in whitelist}

        # Initialize image lists
        image_list = meta.get("image_list")
        if isinstance(image_list, list):  # backwards compatibility
            image_list = {"main": image_list, "episodes": {}}
        rehost_list = meta.get("rehost_list", {})
        result = {"main": [], "episodes": {}}

        # If whitelist is empty or None, use all images from image_list
        if not whitelist:
            result["main"] = image_list["main"][:num_screens]
            if per_episode > 0:
                for ep_name, ep_images in image_list["episodes"].items():
                    result["episodes"][ep_name] = ep_images[:per_episode]
            log.debug(
                f"No whitelist for tracker {tracker}, using {len(result['main'])} main images and {len(result['episodes'])} episode sets from image_list"
            )
            return result

        from src.screenshots.rehoster import RehostManager

        # Helper function to check if an image is valid for the whitelist
        def is_valid_image(image):
            if not all(image.get(k) for k in ("img_url", "raw_url", "web_url")):
                return False
            # Same host match as the rehoster (imgbb serves from ibb.co), so what it rehosted is accepted here.
            if RehostManager._extract_host(image["img_url"], set(whitelist)):
                return True
            domain = urlparse(image["web_url"]).hostname or ""
            domain_key = domain.split(".")[0] if domain else ""
            return domain in whitelist or domain_key in normalized_whitelist

        # Check image_list first
        for image in image_list["main"]:
            if is_valid_image(image):
                result["main"].append(image)
            if len(result["main"]) >= num_screens:
                break

        if per_episode > 0:
            for ep_name, ep_images in image_list["episodes"].items():
                valid_ep_images = []
                for image in ep_images:
                    if is_valid_image(image):
                        valid_ep_images.append(image)
                    if len(valid_ep_images) >= per_episode:
                        break
                if valid_ep_images:
                    result["episodes"][ep_name] = valid_ep_images

        # Fall back to rehost_list if needed
        # An episode none of whose images matched isn't in result yet: it counts as short too.
        if len(result["main"]) < num_screens or (
            per_episode > 0
            and any(len(result["episodes"].get(ep_name, [])) < per_episode for ep_name in image_list["episodes"])
        ):
            for host_key in rehost_list:
                if host_key not in normalized_whitelist:
                    continue
                rehost_images = rehost_list[host_key]
                # Fill main images
                if len(result["main"]) < num_screens:
                    for image in rehost_images.get("main", []):
                        if is_valid_image(image):
                            result["main"].append(image)
                        if len(result["main"]) >= num_screens:
                            break
                # Fill episode images
                if per_episode > 0:
                    for ep_name, ep_images in rehost_images.get("episodes", {}).items():
                        if ep_name in result["episodes"] and len(result["episodes"][ep_name]) >= per_episode:
                            continue
                        valid_ep_images = result["episodes"].get(ep_name, [])
                        for image in ep_images:
                            if is_valid_image(image):
                                valid_ep_images.append(image)
                            if len(valid_ep_images) >= per_episode:
                                break
                        if valid_ep_images:
                            result["episodes"][ep_name] = valid_ep_images

        # Log warnings if insufficient images
        if len(result["main"]) < num_screens:
            log.warning(
                f"Tracker {tracker}: Found only {len(result['main'])} of {num_screens} required main images matching whitelist {whitelist}"
            )
        if per_episode > 0:
            for ep_name, ep_images in result["episodes"].items():
                if len(ep_images) < per_episode:
                    log.warning(
                        f"Tracker {tracker}: Found only {len(ep_images)} of {per_episode} required images for episode {ep_name} matching whitelist {whitelist}"
                    )

        log.debug(
            f"Tracker {tracker}: Selected {len(result['main'])} main images and {len(result['episodes'])} episode sets matching whitelist {whitelist}"
        )
        return result

    async def _write_images(
        self, descfile, meta: Dict, tracker: str, whitelist: List[str] = None, control: DescControl = None,
        img_size: int = None, *, embedded_images: set[tuple[str, str]] = None,
    ) -> tuple[int, int]:
        """Return the counts of added screenshots and distinct images present."""
        manual = _manual_image_urls(embedded_images, _known_image_groups(meta))
        if meta.get("screens", 0) == 0 or (control and (control.as_is or not control.include_screens)):
            return 0, len(manual)
        images = await self._get_valid_images(meta, tracker, whitelist)
        main = [image for image in images["main"] if isinstance(image, dict)]
        episodes = {}
        if meta.get("tv_pack") and meta.get("per_episode_screens", True):
            main_files = {image.get("local_file") for image in main} - {None, ""}
            for name, group in images["episodes"].items():
                group = [image for image in group if isinstance(image, dict)]
                if not main_files.intersection(image.get("local_file") for image in group):
                    episodes[name] = group  # The first episode already supplies the main captures.

        if img_size is None:
            img_size = 350 if tracker in ("CBR", "TVC", "PTP") else self.config["DEFAULT"].get("img_size", 500)
        if (control and not control.modify_img_size) or int(img_size) == 0:
            img_size = ""

        inline_imgs = int(self.config["DEFAULT"].get("inline_imgs", 0)) or 0
        img_tag = f"[img={img_size}]" if img_size else "[img]"
        added = set()

        def render(group, *, main_group=False):
            parts = []
            for image in group:
                raw_url = image.get("raw_url")
                if not isinstance(raw_url, str) or not raw_url.strip() or raw_url in manual or raw_url in added:
                    continue
                if main_group and tracker in ("PTP", "TMG"):
                    tag = f"[img]{raw_url}[/img]"
                elif main_group and tracker == "TL":
                    preview = image.get("img_url")
                    if not isinstance(preview, str) or not preview.strip():
                        continue
                    tag = f"[url={raw_url}][img]{preview}[/img][/url]"
                else:
                    tag = f"[url={raw_url}]{img_tag}{raw_url}[/img][/url] "
                added.add(raw_url)
                parts.append(tag + ("\n" if inline_imgs and (len(parts) + 1) % inline_imgs == 0 else ""))
            return "".join(parts)

        if rendered := render(main, main_group=True):
            await descfile.write(f"\n[center]{rendered}[/center]")
        episode_blocks = []
        for name, group in episodes.items():
            if rendered := render(group):
                episode_blocks.append(f"\n[spoiler={name}][center]{rendered}[/center][/spoiler]")
        if episode_blocks:
            await descfile.write("\n[center][spoiler=Episode Screens]" + "".join(episode_blocks) + "\n[/spoiler][/center]")

        return len(added), len(manual | added)

    async def _write_signature(self, descfile, meta: Dict, tracker: str):
        """Helper method to write signature."""
        signatures = self.config.get("SIGNATURES")
        if signatures is None:
            signatures = {}
        selection = signatures.get("use_global_sigs", "default")
        if tracker == "EMU" and selection is None:
            return  # Honor the actual parsed global opt-out.
        tracker_config = self.config["TRACKERS"].get(tracker, {})
        is_anon = (meta.get("anon", 0) != 0 or tracker_config.get("anon", False)
                   or self.config.get("DEFAULT", {}).get("always_anon", False))
        job = signatures.get("_job_signature")
        if job is not None:
            if not isinstance(job, dict) or job.get("tracker") != tracker:
                return
            if is_anon and tracker != "EMU":
                if job.get("selection") in ("true", "yes", "on"):
                    return  # Global-only selection must not enable a destination footer.
                # Keep an explicit destination-specific anonymous signature, never global attribution.
                key = "anon_pr_signature" if meta.get("personalrelease") else "anon_signature"
                if signature := tracker_config.get(key):
                    await descfile.write(f"\n{signature}")
                return
            if not is_anon:
                # The per-job decision carries the parsed setting as a string.
                selection = {
                    "true": True, "yes": True, "on": True,
                    "false": False, "no": False, "off": False,
                }.get(job.get("selection"), "default")
        if selection is None:
            return

        key = ("anon_" if is_anon else "") + ("pr_signature" if meta.get("personalrelease") else "signature")
        signature = None if selection is True else tracker_config.get(key)
        # A destination opt-in only allows project credit, not an inherited custom footer.
        if (job is None or tracker == "EMU") and (selection is True or (selection is not False and not signature)):
            signature = signatures.get(key)

        if job is not None and not is_anon:
            # Match only whole stock footers: a customised signature can reuse the same image.
            release = "[center][size=6][b]Personal Release[/b][/size][/center]"
            has_release_label = False
            legacy = job.get("legacy_stock")
            for url in [job.get("stock"), *(legacy if isinstance(legacy, list) else [])]:
                if not isinstance(url, str) or not url:
                    continue
                image = f"[img=400]{url}[/img]"
                linked = f"[url=https://github.com/Kisnov/eMuwarr]{image}[/url]"
                centered = [f"[center]{value}[/center]" for value in (image, linked)]
                has_release_label = any(signature == f"\n{release}\n{value}" for value in centered)
                if has_release_label or signature in (image, linked, *centered, *("\n" + value for value in centered)):
                    signature = None
                    break
            credit = job.get("fallback") if signature else job.get("value")
            if signature:
                await descfile.write(f"\n{signature}")
            if credit and credit != signature:
                if has_release_label:
                    await descfile.write(f"\n{release}")
                await descfile.write(f"\n{credit}")
            return

        if signature:
            await descfile.write(f"\n{signature}")

    async def create_music_description(self, meta: Dict, tracker: str):
        """Helper method to create music-specific description."""
        output_description_path = Path(meta["base_dir"]) / "tmp" / meta["uuid"] / f"[{tracker}]DESCRIPTION.txt"
        async with aiofiles.open(output_description_path, "w", encoding="utf-8") as descfile:

            def center_img(url, size=120, link=None):
                img = f"[img={size}]{url}[/img]" if size else f"[img]{url}[/img]"
                return f"[center]{f'[url={link}]{img}[/url]' if link else img}[/center]\n\n"

            album_cover = meta.get("album_cover")
            album_back = meta.get("album_back")
            display_cover = self.config["DEFAULT"].get("album_covers", 2)

            if display_cover >= 1:
                if album_cover:
                    img_line = f"[center][img]{album_cover}[/img]"
                    if display_cover >= 2 and album_back:
                        img_line += f" [img]{album_back}[/img]"
                    await descfile.write(img_line + "[/center]\n\n")
                elif album_back:
                    await descfile.write(center_img(album_back, size=0))

            proof = meta.get("proof_url")
            if proof:
                await descfile.write(f"[center][spoiler=Proof][center][img=500]{proof}[/img][/center][/spoiler][/center]\n\n")

            # Logos with URLs
            logos = {
                "mbid": (
                    "https://musicbrainz.org/release/{}",
                    r"https://upload.wikimedia.org/wikipedia/commons/f/f2/MusicBrainz_Logo_Mini_%282016%29.svg",
                ),
                "discogs_id": (
                    "https://www.discogs.com/release/{}",
                    "https://upload.wikimedia.org/wikipedia/commons/thumb/c/ce/Discogs_logo_black.svg/2880px-Discogs_logo_black.svg.png",
                ),
                "discogs_master": (
                    "https://www.discogs.com/master/{}",
                    "https://upload.wikimedia.org/wikipedia/commons/thumb/c/ce/Discogs_logo_black.svg/2880px-Discogs_logo_black.svg.png",
                ),
                "discogs_url": (
                    "{}",
                    "https://upload.wikimedia.org/wikipedia/commons/thumb/c/ce/Discogs_logo_black.svg/2880px-Discogs_logo_black.svg.png",
                ),
                "allmusic": (
                    "{}",
                    "https://upload.wikimedia.org/wikipedia/commons/thumb/0/03/AllMusic_Text_Logo.svg/2880px-AllMusic_Text_Logo.svg.png",
                ),
                "wikidata": ("{}", "https://upload.wikimedia.org/wikipedia/commons/6/66/Wikidata-logo-en.svg"),
                "genius": ("{}", "https://upload.wikimedia.org/wikipedia/commons/c/cd/Genius-Wordmark.svg"),
                "deezer": ("{}", "https://upload.wikimedia.org/wikipedia/commons/7/75/Deezer_logo%2C_2023.svg"),
                "apple_music": ("{}", "https://upload.wikimedia.org/wikipedia/commons/2/2a/Apple_Music_logo.svg"),
            }

            for key, (url_tpl, img_url) in logos.items():
                if key == "deezer":
                    val = meta.get("deezer_info", {}).get("link")
                elif key == "apple_music":
                    other_dbs = meta.get("mb_info", {}).get("relations", {}).get("other_databases", [])
                    if other_dbs:
                        if isinstance(other_dbs, list):
                            urls = other_dbs
                        else:
                            urls = [u.strip() for u in other_dbs.split(",")]
                        val = next((u for u in urls if "https://music.apple.com/" in u), None)
                    else:
                        val = None
                else:
                    val = meta.get(key)
                if val:
                    url = url_tpl.format(val)
                    await descfile.write(center_img(img_url, link=url))

            # Tracklist and logs # TODO add on foo_DR + auCDtect
            tracks = meta.get("tracklist", {})
            if tracks:
                await descfile.write("\n[code][h5]TRACKLIST[/h5]\n")

                if len(tracks) > 1:
                    for idx, (disc, disc_tracks) in enumerate(tracks.items()):
                        await descfile.write(f"[u]{disc}[/u]\n")
                        max_len = max(len(track) for track in disc_tracks)
                        for track, time in disc_tracks.items():
                            await descfile.write(f"{track}{' ' * (max_len - len(track) + 2)}[{time}]\n")

                        log_files = meta.get("log_files", [])
                        if len(log_files) > idx:
                            log = await self.read_log_file(log_files[idx])
                            if log:
                                await descfile.write(f"\n[spoiler=log][code]{log}[/code][/spoiler]\n")
                        await descfile.write("\n")
                else:
                    disc_tracks = next(iter(tracks.values()))
                    for track, time in disc_tracks.items():
                        await descfile.write(f"{track}{' ' * (52 - len(track))}[{time}]\n")
                    log_files = meta.get("log_files", [])
                    if log_files:
                        log = await self.read_log_file(log_files[0])
                        if log:
                            await descfile.write(f"\n[spoiler=log][code]{log}[/code][/spoiler]")

                await descfile.write("[/code]\n")

            if album_cover and tracker == "LDU":
                await descfile.write(f"[url=torrent-cover={album_cover} ][/url]")

            return
