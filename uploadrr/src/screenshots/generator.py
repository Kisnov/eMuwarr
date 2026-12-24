import asyncio
import glob
import math
import os
import random
import re
import shutil
import sys
from pathlib import Path
from typing import Dict, Tuple

import ffmpeg
import psutil
from PIL import Image, ImageStat
from pymediainfo import MediaInfo

from src.mediainfo import MediaInfoHandler
from src.progress import ProgressManager
from src.utils.console import log

OXIPNG = shutil.which("oxipng")
# Seconds one screenshot's ffmpeg may run before it is killed, as for ffprobe and oxipng.
FFMPEG_TIMEOUT = 300
# A capture whose brightest 0.5% of pixels is no lighter than this (0-255 luma) is a fade, a black gap or a dark slate.
NEAR_BLACK_LUMA = 40
# A capture whose luma spread is below this is a flat card with no picture, even with grain or a faint gradient.
FLAT_LUMA_SPREAD = 4
# A frame whose channels vary no more than this (0-255) is a single colour: x264 leaves a few pixels at 1-2 in a black gap.
SINGLE_COLOR_SPREAD = 4
# Rows at the top of a capture that the text of `frame_stats` can take (it ends at 94 at any resolution).
STATS_ROWS = 110
# Rounds of retakes at other times while captures are missing.
MAX_RETAKES = 5
if not OXIPNG:
    log.warning("oxipng not found in PATH. PNG optimization will use ffmpeg only.")


class ScreenshotGenerator:
    def __init__(self, config, base_dir):
        self.config = config
        self.base_dir = base_dir
        self.mihandle = MediaInfoHandler(config, base_dir)
        self.tmp_dir = None
        self.min_image_size = 75000
        self.cache = {}  # Simple in-memory cache: {uuid: List[Dict]}

        self.screens = self.config.get("SCREENS", {})
        self.use_oxipng = bool(self.screens.get("use_oxipng", False) and OXIPNG)
        self.oxipng_level = self.screens.get("oxipng_level", 4)  # Default level 4
        self.ffdebug = False
        self.interlaced = False
        # Como mucho dos ffmpeg a la vez: con un 4K, todas las capturas en paralelo ahogan la CPU y la RAM del NAS.
        self._ffmpeg = asyncio.Semaphore(2)

    async def generate_screenshots(self, meta: Dict, filename: str, uuid: str) -> Dict:
        """Generate screenshots for the given media, reusing existing ones if valid."""
        pm = ProgressManager.get_instance()
        if pm:
            pm.update(f"Starting screenshot generation for {meta.get('manual_name') or meta.get('name', filename)}")

        self.ffdebug = meta.get("ffdebug", False) or meta.get("deep_debug")
        self.interlaced = self._is_interlaced(meta)

        screens = meta.get("screens", self.config.get("DEFAULT", {}).get("screens", 3))

        self.tmp_dir = tmp_dir = self.base_dir / "tmp" / uuid
        os.chdir(tmp_dir)

        cached = self.cache.get(uuid, [])
        existing = meta.get("image_list", {"main": [], "episodes": {}})
        if cached and self._is_sufficient(existing, meta, screens):
            if pm:
                pm.update("Using cached screenshots")
            return existing

        # -- GENERATION TYPE -- #
        if pm:
            pm.update("Generating screenshots")

        if meta.get("bdinfo") not in (None, ""):
            result = await self._generate_bdmv_screenshots(meta, filename, uuid, screens)
        elif meta.get("discs"):
            result = await self._generate_dvd_screenshots(meta, filename, uuid, screens)
        elif meta.get("tv_pack") == 1:
            result = await self._generate_tv_pack_screenshots(meta, filename, uuid, screens)
        else:
            result = await self._generate_file_screenshots(meta, filename, uuid, screens)

        if pm:
            pm.update("Screenshot generation complete")

        # -- OPTIMIZATION with oxipng -- #
        if self.use_oxipng:
            if pm:
                pm.update("Optimizing with oxipng")
            images = result["main"] + [img for imgs in result["episodes"].values() for img in imgs]
            # One at a time: oxipng already uses every core for one image.
            for local_file in dict.fromkeys(img["local_file"] for img in images):
                await self._optimize_image(tmp_dir / local_file)
            if pm:
                pm.update("Optimization Complete")

        if uuid in self.cache:
            del self.cache[uuid]
        self.cache.clear()

        return result

    async def _generate_file_screenshots(self, meta, filename, uuid, screens, video_path=None):
        """Generate screenshots for a single file, reusing valid existing ones."""
        if video_path is None:
            video_path = meta.get("video")
        num_needed = screens

        pattern = f"{filename}-*.png"
        existing_screenshots = [
            str(p) for p in self.tmp_dir.glob(pattern) if p.stat().st_size > 1000 and not self.is_monochromatic(str(p))
        ]

        num_existing = len(existing_screenshots)
        num_to_generate = num_needed - num_existing
        ss_time_map = {img["local_file"]: img.get("ss_time", 0) for img in meta.get("image_list", {}).get("main", [])}

        if num_to_generate > 0:
            new_screenshots = await self._generate_file(meta, filename, uuid, num_to_generate, video_path)
            existing_pairs = [(img, ss_time_map.get(Path(img).name, 0)) for img in existing_screenshots]
            combined = existing_pairs + new_screenshots
            all_screenshots = [{"local_file": Path(path).name, "ss_time": t} for path, t in combined]
        else:
            all_screenshots = [
                {"local_file": Path(img).name, "ss_time": ss_time_map.get(Path(img).name, 0)} for img in existing_screenshots
            ]

        self.cache[uuid] = all_screenshots
        return {"main": all_screenshots[:screens], "episodes": {}}

    async def _generate_tv_pack_screenshots(self, meta, filename, uuid, screens):
        """Generate screenshots for TV pack, reusing valid existing ones per episode."""
        per_episode = self.screens.get("per_episode", 3)
        first_ep = self._first_episode(meta.get("filelist", []))
        # Con per_episode a 0 solo se captura el primer capítulo.
        if per_episode:
            filelist = sorted(meta.get("filelist", []), key=self._get_episode_identifier)
        else:
            filelist = [first_ep] if first_ep else []
        result = {"main": [], "episodes": {}}

        ss_time_map_main = {img["local_file"]: img.get("ss_time", 0) for img in meta.get("image_list", {}).get("main", [])}
        episodes_images = meta.get("image_list", {}).get("episodes", {})

        for ep_path in filelist:
            if not self._is_video_file(ep_path):
                continue
            ep_name = self._get_episode_identifier(ep_path)
            ep_filename = f"{filename}-{ep_name}"
            num_needed = screens if ep_path == first_ep else per_episode

            # -- VALIDATION -- #
            pattern = f"{ep_filename}-*.png"
            existing_screenshots = [
                str(p) for p in self.tmp_dir.glob(pattern) if p.stat().st_size > 1000 and not self.is_monochromatic(str(p))
            ]
            num_existing = len(existing_screenshots)
            num_to_generate = num_needed - num_existing
            ep_ss_map = (
                {img["local_file"]: img.get("ss_time", 0) for img in episodes_images.get(ep_name, [])} if episodes_images else {}
            )

            if num_to_generate > 0:
                new_screenshots = await self._generate_file(meta, ep_filename, uuid, num_to_generate, ep_path)
                existing_pairs = [
                    (img, ep_ss_map.get(Path(img).name, ss_time_map_main.get(Path(img).name, 0))) for img in existing_screenshots
                ]
                combined = existing_pairs + new_screenshots
                ep_screens = [{"local_file": Path(path).name, "ss_time": t} for path, t in combined]
            else:
                ep_screens = [
                    {"local_file": Path(img).name, "ss_time": ep_ss_map.get(Path(img).name, ss_time_map_main.get(Path(img).name, 0))}
                    for img in existing_screenshots
                ]

            if ep_path == first_ep:
                result["main"] = ep_screens[:screens]
            if per_episode:
                result["episodes"][ep_name] = ep_screens[:num_needed]

        return result

    async def _generate_bdmv_screenshots(self, meta, filename, uuid, screens):
        """Generate screenshots for BDMV, reusing valid existing ones."""
        num_needed = screens

        # -- VALIDATION -- #
        pattern = f"{filename}-*.png"
        existing_screenshots = [
            str(p) for p in self.tmp_dir.glob(pattern) if p.stat().st_size > 1000 and not self.is_monochromatic(str(p))
        ]

        num_existing = len(existing_screenshots)
        num_to_generate = num_needed - num_existing
        ss_time_map = {img["local_file"]: img.get("ss_time", 0) for img in meta.get("image_list", {}).get("main", [])}

        if num_to_generate > 0:
            bdinfo = meta["bdinfo"]
            new_screenshots = await self._generate_bdmv(meta, filename, uuid, bdinfo, num_to_generate)
            existing_pairs = [(img, ss_time_map.get(Path(img).name, 0)) for img in existing_screenshots]
            combined = existing_pairs + new_screenshots
            all_screenshots = [{"local_file": Path(path).name, "ss_time": t} for path, t in combined]
        else:
            all_screenshots = [
                {"local_file": Path(img).name, "ss_time": ss_time_map.get(Path(img).name, 0)} for img in existing_screenshots
            ]

        self.cache[uuid] = all_screenshots
        return {"main": all_screenshots[:screens], "episodes": {}}

    async def _generate_dvd_screenshots(self, meta, filename, uuid, screens):
        """Generate screenshots for DVD, reusing valid existing ones."""
        num_needed = screens

        # -- VALIDATION -- #
        pattern = f"{filename}-*.png"
        existing_screenshots = [
            str(p) for p in self.tmp_dir.glob(pattern) if p.stat().st_size > 1000 and not self.is_monochromatic(str(p))
        ]

        num_existing = len(existing_screenshots)
        num_to_generate = num_needed - num_existing
        ss_time_map = {img["local_file"]: img.get("ss_time", 0) for img in meta.get("image_list", {}).get("main", [])}

        if num_to_generate > 0:
            new_screenshots = await self._generate_dvd(meta, filename, num_to_generate)
            existing_pairs = [(img, ss_time_map.get(Path(img).name, 0)) for img in existing_screenshots]
            combined = existing_pairs + new_screenshots
            all_screenshots = [{"local_file": Path(path).name, "ss_time": t} for path, t in combined]
        else:
            all_screenshots = [
                {"local_file": Path(img).name, "ss_time": ss_time_map.get(Path(img).name, 0)} for img in existing_screenshots
            ]

        self.cache[uuid] = all_screenshots
        return {"main": all_screenshots[:screens], "episodes": {}}

    async def _generate_bdmv(self, meta, filename, uuid, bdinfo, num_screens):  # TODO Perfect this. NN to test on TV BDMV
        file, length = self.get_main_m2ts_and_duration(meta, uuid)
        keyframe = "nokey" if ("VC-1" in bdinfo["video"][0]["codec"] or bdinfo["video"][0]["hdr_dv"]) else "none"
        ss_times = [img.get("ss_time") for img in meta.get("image_list", {}).get("main", []) if "ss_time" in img]
        if not ss_times or (len(ss_times) < num_screens):
            ss_times = self._generate_valid_ss_times(length, num_screens)
        start_idx = self._next_index(filename)
        tasks = [
            self._take_screenshot(file, f"{filename}-{start_idx + i}.png", t, keyframe, self.ffdebug, hdr=meta["hdr"])
            for i, t in enumerate(ss_times)
        ]
        results = await asyncio.gather(*tasks)
        return await self._validate_and_retry(meta, results, file, filename, length, keyframe, num_screens)

    async def _generate_dvd(self, meta, filename, num_screens):
        disc_info = meta["discs"][0]
        found = sorted(glob.glob(f"{glob.escape(disc_info['path'])}/VTS_*_*.VOB"))
        # Only the title set MediaInfo describes, without its menu (_0): the others are extras or more episodes.
        main_set = {f"VTS_{name}" for name in disc_info.get("main_set") or [] if not name.endswith("_0.VOB")}
        vobs = self._long_vobs([f for f in found if Path(f).name in main_set]) or self._long_vobs(found)
        if not vobs:
            raise ValueError("No valid VOBs found")

        total_length = sum(vob["duration"] for vob in vobs)
        start_idx = self._next_index(filename)
        tasks = []
        for i, t in enumerate(self._generate_valid_ss_times(total_length, num_screens)):
            file, ss_time = self._vob_at(vobs, t)
            tasks.append(self._take_screenshot(file, f"{filename}-{start_idx + i}.png", ss_time, "none", self.ffdebug, vobs=vobs))
        results = await asyncio.gather(*tasks)
        return await self._validate_and_retry(meta, results, None, filename, total_length, "none", num_screens, vobs)

    @staticmethod
    def _long_vobs(files):
        """The VOBs of a minute or more, in order."""
        vobs = [{"file": f, "duration": float(ffmpeg.probe(f)["format"]["duration"])} for f in files]
        return [vob for vob in vobs if vob["duration"] >= 60]

    @staticmethod
    def _vob_at(vobs, t):
        """The VOB that holds second `t` of all of them in a row, and the second inside it."""
        for vob in vobs[:-1]:
            if t < vob["duration"]:
                return vob["file"], t
            t -= vob["duration"]
        return vobs[-1]["file"], t

    async def _generate_file(self, meta, filename, uuid, num_screens, file_path):
        if not Path(file_path).is_file():
            return []
        keyframe = "none"
        try:
            probe = await self._ffprobe(
                file_path, "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", ffdebug=self.ffdebug
            )
            format_info = await self._ffprobe(file_path, "-show_format", ffdebug=self.ffdebug)

            length = float(format_info["format"]["duration"])
            frame_rate_str = probe["streams"][0]["r_frame_rate"]
            num, denom = map(int, frame_rate_str.split("/"))
            frame_rate = num / denom

        except (KeyError, ValueError, RuntimeError) as e:
            try:
                probe = await self._ffprobe(file_path, "-show_format", ffdebug=self.ffdebug)
                length = float(probe["format"]["duration"])
                frame_rate = 23.976  # Fallback
                log.warning(f"Failed to probe frame rate for {file_path}: {e}")
            except (KeyError, ValueError, RuntimeError) as e2:
                log.error(f"Failed to probe file {file_path}: {e2}")
                raise RuntimeError(f"Failed to probe file {file_path}") from e2

        ss_times = [
            img.get("ss_time") for img in meta.get("image_list", {}).get("main", []) if img.get("ss_time") and img.get("ss_time") != 0
        ]
        if not ss_times or (len(ss_times) < num_screens):
            ss_times = self._generate_valid_ss_times(length, num_screens)

        keyframes = []
        if self.screens.get("keyframes_only", False) and self.screens.get(
            "frame_stats", False
        ):  # only needs adjust if requesting stats
            try:
                # ±30 seconds to ensure keyframes are captured
                intervals = ",".join(f"{max(0, t - 30)}%{t + 30}" for t in ss_times)
                keyframe_probe = await self._ffprobe(
                    file_path,
                    "-select_streams",
                    "v:0",
                    "-skip_frame",
                    "nokey",  # Only show keyframes (I-frames)
                    "-show_entries",
                    "frame=pkt_pts_time,key_frame",
                    "-show_frames",
                    "-read_intervals",
                    intervals,
                    ffdebug=self.ffdebug,
                )
                if self.ffdebug:
                    log.info(f"Raw ffprobe output for keyframes: {keyframe_probe}")
                keyframes = []
                for frame in keyframe_probe.get("frames", []):
                    if frame.get("key_frame") == 1:
                        try:
                            keyframes.append(float(frame["pts_time"]))
                        except (ValueError, KeyError):
                            continue  # Skip malformed frames
                if not keyframes:
                    log.warning(f"No keyframes found for {file_path} in intervals {intervals}. Using original ss_times.")
                else:
                    log.debug(f"Found {len(keyframes)} keyframes for {file_path}")
            except Exception as e:
                error_msg = f"Failed to probe keyframes for {file_path}: {e}"
                log.warning(error_msg)
                keyframes = []

        adjusted_ss_times = []
        if keyframes:
            keyframe = "nokey"
            for t in ss_times:
                closest_keyframe = min(keyframes, key=lambda x: abs(x - t))
                adjusted_ss_times.append(closest_keyframe)
                log.debug(f"Adjusted ss_time {t} to keyframe {closest_keyframe}")
        else:
            adjusted_ss_times = ss_times

        start_idx = self._next_index(filename)
        tasks = [
            self._take_screenshot(
                file_path,
                f"{filename}-{start_idx + i}.png",
                t,
                keyframe,
                self.ffdebug,
                hdr=meta.get("hdr"),
                frame_rate=frame_rate,
                adjusted_ss_time=t,
            )
            for i, t in enumerate(adjusted_ss_times)
        ]
        results = await asyncio.gather(*tasks)
        return await self._validate_and_retry(meta, results, file_path, filename, length, "none", num_screens)

    async def _take_screenshot(
        self, file, output, ss_time, keyframe, ffdebug, retries=3, vobs=None, hdr=None, frame_rate=23.976, adjusted_ss_time=None
    ):
        loglevel = "verbose" if ffdebug else "error"
        vf_filters = []
        if vobs or self.interlaced:
            vf_filters.append(self.screens.get("deinterlace_method", "yadif"))
        if hdr == "DV" and self.screens.get("tonemap_hdr", True):
            # Dolby Vision sin capa HDR10 (perfil 5): no trae etiquetas de color y zscale falla; libplacebo aplica el RPU.
            # contrast_recovery=0: con Vulkan por CPU deja cuadrículas que cambian en cada pasada.
            vf_filters.append(
                "libplacebo=tonemapping=hable:contrast_recovery=0:colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv"
            )
            vf_filters.append("format=rgb24")
        elif hdr and self.screens.get("tonemap_hdr", True):
            vf_filters.append("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=709")
            vf_filters.append(f"tonemap={self.config['SCREENS'].get('hdr_method', 'reinhard:desat=0')}")
            vf_filters.append("zscale=t=bt709:m=bt709:r=full,format=rgb24")
        # Píxeles cuadrados: un DVD anamórfico (720x576 en 16:9) sale con su proporción. Con el ancho par.
        vf_filters.append("scale='trunc(iw*sar/2)*2':ih,setsar=1")
        if self.screens.get("frame_stats", False):
            font = str(Path(__file__).parent / "fonts" / "Dosis.ttf")
            if sys.platform == "win32":
                font = font.replace("\\", "\\\\").replace(":", "\\:")
            frame_time = adjusted_ss_time if adjusted_ss_time is not None else ss_time
            frame_num = int(round(frame_time * frame_rate))
            stats = (
                "drawtext=fontfile='{}':"
                "fontsize=24:fontcolor=white:x=10:y=10:box=1:boxcolor=black@0.5:boxborderw=5:"
                "text='%{{pict_type}}-Frame \nFrame\\: {}  \n%{{pts\\:hms}}'"
            ).format(font, frame_num)
            vf_filters.append(stats)

        vf_filter = ",".join(vf_filters)

        optimize = self.screens.get("optimize", False)
        if not self.use_oxipng and optimize:
            o_lvl = 6 if optimize is True else min(optimize, 9)
        else:
            o_lvl = 0

        for attempt in range(retries):
            try:
                args = [
                    "ffmpeg",
                    "-y",
                    "-loglevel",
                    loglevel,
                    "-hide_banner",
                    "-ss",
                    str(ss_time),
                    "-copyts",
                    "-i",
                    file,
                    "-vframes",
                    "1",
                    "-vf",
                    vf_filter,
                    "-compression_level",
                    str(o_lvl),
                    "-pred",
                    "mixed",
                    output,
                ]

                if keyframe == "nokey":
                    args.insert(1, "-skip_frame")
                    args.insert(2, "nokey")

                if "libplacebo" in vf_filter:
                    args[1:1] = ["-init_hw_device", "vulkan"]

                if ffdebug:
                    log.info(f" COMMAND CALLED:\n [blue]{args} \n")

                async with self._ffmpeg:
                    process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                    try:
                        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=FFMPEG_TIMEOUT)
                    except asyncio.TimeoutError:
                        process.kill()
                        # Drain the pipes, not just wait(): a full stderr pipe would keep wait() blocked.
                        try:
                            await asyncio.wait_for(process.communicate(), timeout=10)
                        except asyncio.TimeoutError:
                            pass
                        raise RuntimeError(f"ffmpeg tardó más de {FFMPEG_TIMEOUT}s") from None
                stderr_text = stderr.decode("utf-8", errors="ignore")
                if ffdebug:
                    log.info(f"ffmpeg stderr:\n{stderr_text}")

                if process.returncode != 0:
                    log.error(f"FFmpeg failed for {output} with returncode {process.returncode}: {stderr.decode()}")
                    Path(output).unlink(missing_ok=True)
                    continue

                # With no usable picture (no frame there, a single colour, too small) this second would give the same
                # again: it goes back without its file and _validate_and_retry asks for other seconds.
                if not self._is_usable_capture((output, ss_time)):
                    log.debug(f"Discarding {output}: no usable picture at {ss_time}")
                    Path(output).unlink(missing_ok=True)
                return (output, ss_time)

            except Exception as e:
                log.error(f"FFmpeg failed for {output}: {e}")
                if Path(output).exists():
                    Path(output).unlink()

        return None

    def _next_index(self, filename):
        """El primer número libre tras las capturas que ya hay de `filename`."""
        taken = self.tmp_dir.glob(f"{glob.escape(filename)}-*.png")
        indices = [int(m.group(1)) for p in taken if (m := re.search(r"-(\d+)\.png$", p.name))]
        return max(indices, default=-1) + 1

    def _is_usable_capture(self, r):
        return bool(r) and Path(r[0]).exists() and self.min_image_size <= Path(r[0]).stat().st_size and not self.is_monochromatic(r[0])

    async def _validate_and_retry(self, meta, results, file, filename, length, keyframe, num_screens, vobs=None):
        """Validate screenshots and retake missing ones at other times, also those that came out almost black or flat. With
        `vobs` (a DVD), `length` is that of all of them and each retake goes to the one its time falls in."""
        valid, dark = [], []
        blank = self._sort_captures(results, valid, dark)
        used_times = {r[1] for r in results if r}
        for retake in range(MAX_RETAKES):
            missing = num_screens - len(valid)
            if retake:
                # Only the frames with nothing in them: a dark capture will do, and a failing ffmpeg would fail again.
                missing = min(missing - len(dark), blank)
            if missing <= 0:
                break
            new_times = self._generate_valid_ss_times(length, missing, avoid_times=used_times, spread=True)
            start_idx = self._next_index(filename)
            places = [self._vob_at(vobs, t) if vobs else (file, t) for t in new_times]
            tasks = [
                self._take_screenshot(
                    source, f"{filename}-{start_idx + i}.png", t, keyframe, self.ffdebug, vobs=vobs, hdr=meta.get("hdr")
                )
                for i, (source, t) in enumerate(places)
            ]
            blank = self._sort_captures(await asyncio.gather(*tasks), valid, dark)
            used_times.update(new_times)

        # Still short after the retry (a very dark film): a dark capture is better than one capture fewer.
        shortfall = max(num_screens - len(valid), 0)
        if shortfall and dark:
            log.warning(f"Se usan {min(shortfall, len(dark))} capturas casi negras de {filename}: no salió otra mejor.")
        valid.extend(dark[:shortfall])
        for path, _ in dark[shortfall:]:
            log.debug(f"Descartada {path}: casi negra o sin contenido")
            Path(path).unlink(missing_ok=True)
        return valid

    def _sort_captures(self, results, valid, dark) -> int:
        """Adds each capture to `valid` or `dark`. How many were blank: taken, but with no usable picture (deleted)."""
        blank = 0
        for r in results:
            if self._is_usable_capture(r):
                (dark if self.is_low_content(r[0]) else valid).append(r)
            elif r:
                Path(r[0]).unlink(missing_ok=True)
                blank += 1
        return blank

    def _generate_valid_ss_times(self, length, num_screens, avoid_times=None, spread=False):
        """One time in each of `num_screens` equal stretches of the video, near its start or, with `spread`, anywhere in
        it: a single retake must not always look at the beginning."""
        avoid_times = avoid_times or set()
        try:
            # NaN or infinity from ffprobe would make every time fail the range check: no captures, no error.
            valida = math.isfinite(length) and length > 0
        except TypeError:
            valida = False
        if not valida:
            raise ValueError(f"Duración no válida para las capturas: {length}")
        start_buffer = max(length * 0.1, 10)
        end_buffer = min(length * 0.9, length - 10)
        if end_buffer <= start_buffer:
            # Under 20 s the 10 s margins cross and no time fits between them: 10% to 90% of what there is.
            start_buffer, end_buffer = length * 0.1, length * 0.9
        interval = (end_buffer - start_buffer) / max(num_screens, 1)
        times = set()
        for i in range(num_screens):
            # Bounded: a time that keeps landing on one already used gives one capture fewer, never a hang.
            for _ in range(100):
                offset = random.uniform(0, interval) if spread else random.uniform(-interval / 4, interval / 4)
                t = start_buffer + i * interval + offset
                if t not in avoid_times and start_buffer <= t <= end_buffer:
                    times.add(t)
                    break
        return sorted(times)

    @staticmethod
    def _is_interlaced(meta) -> bool:
        """Interlaced per the resolution (1080i, 576i, 480i). It already counts 25 fps WEB/HDTV as progressive: MediaInfo
        marks many of them interlaced by mistake, and deinterlacing a progressive frame only blurs it."""
        return str(meta.get("resolution") or "").lower().endswith("i")

    def _without_stats(self, img):
        """The capture without the rows of the `frame_stats` text, which would make a blank frame look like a picture."""
        if self.screens.get("frame_stats", False) and img.height > STATS_ROWS:
            return img.crop((0, STATS_ROWS, *img.size))
        return img

    def is_low_content(self, image_path) -> bool:
        """Almost black (a fade or a gap between scenes) or flat with no picture: is_monochromatic lets
        these through, since grain and compression noise make every pixel a little different."""
        try:
            with Image.open(image_path) as capture:
                img = self._without_stats(capture)
                # Downsized first: converting a 4K capture at full size is wasted work.
                img.thumbnail((320, 320))
                gray = img.convert("L")
            histogram = gray.histogram()
            # The 99.5th percentile: a lamp or the moon covering a fraction of a percent still counts as picture.
            cutoff, cumulative, brightness = 0.995 * sum(histogram), 0, 255
            for value, count in enumerate(histogram):
                cumulative += count
                if cumulative >= cutoff:
                    brightness = value
                    break
            return brightness <= NEAR_BLACK_LUMA or ImageStat.Stat(gray).stddev[0] < FLAT_LUMA_SPREAD
        except Exception as e:
            log.error(f"No se pudo comprobar si {image_path} tiene imagen: {e}")
            return False

    def is_monochromatic(self, image_path):
        """Every pixel the same colour, but for what the video's compression leaves."""
        try:
            with Image.open(image_path) as img:
                return all(high - low <= SINGLE_COLOR_SPREAD for low, high in self._without_stats(img).convert("RGB").getextrema())
        except Exception as e:
            log.error(f"Error checking if {image_path} is monochromatic: {e}")
            return False

    def _is_sufficient(self, existing, meta, screens):
        if not existing:
            return False

        def files_exist(section):
            tmp_path = self.base_dir / "tmp" / meta["uuid"]
            for img in section:
                img_url = img.get("img_url")
                if img_url and img_url.strip():
                    continue
                local_file = img.get("local_file", "")
                if local_file and (tmp_path / local_file).exists():
                    continue
                return False
            return True

        if meta.get("tv_pack") == 1:
            per_episode = self.screens.get("per_episode", 3)
            filelist = meta.get("filelist", [])
            if not filelist:
                return len(existing.get("main", [])) >= screens and files_exist(existing.get("main", []))
            return (
                len(existing.get("main", [])) >= screens
                and files_exist(existing.get("main", []))
                and all(
                    (
                        len(existing["episodes"].get(self._get_episode_identifier(path), [])) >= per_episode
                        and files_exist(existing["episodes"].get(self._get_episode_identifier(path), []))
                    )
                    for path in filelist
                    if self._is_video_file(path)
                )
            )

        return len(existing.get("main", [])) >= screens and files_exist(existing.get("main", []))

    def _find_largest_m2ts(self, bdinfo):
        stream_dir = Path(bdinfo["path"]) / "BDMV" / "STREAM"
        if not stream_dir.exists():
            raise FileNotFoundError(f"STREAM folder not found: {stream_dir}")

        m2ts_files = list(stream_dir.glob("*.m2ts"))
        if not m2ts_files:
            raise FileNotFoundError(f"No .m2ts files found in: {stream_dir}")

        largest_file = max(m2ts_files, key=lambda f: f.stat().st_size)
        return str(largest_file)

    @staticmethod
    def _checked_duration(duration, source) -> float:
        if duration is None or duration <= 0:
            raise ValueError(f"Could not extract valid duration from {source}: duration={duration}")
        if duration < 60:
            raise ValueError(f"Duration {duration} seconds is too short for {source}")
        return duration

    def get_main_m2ts_and_duration(self, meta: dict, uuid: str) -> Tuple[str, float]:
        """Returns the path and duration (in seconds) of the largest .m2ts file in a BD structure."""
        disc = meta["discs"][0]
        if disc.get("iso"):
            # ffmpeg reads the main title of the image through libbluray; its length is BDInfo's (h:mm:ss).
            h, m, s = (int(x) for x in meta["bdinfo"]["length"].split(":"))
            return f"bluray:{disc['path']}", self._checked_duration(float(h * 3600 + m * 60 + s), disc["path"])
        stream_path = Path(meta["path"]) / "BDMV" / "STREAM"

        if not stream_path.exists():
            raise FileNotFoundError(f"STREAM directory does not exist at {stream_path}")

        m2ts_files = list(stream_path.glob("*.m2ts"))
        if not m2ts_files:
            raise FileNotFoundError(f"No .m2ts files found in {stream_path}")

        largest = max(m2ts_files, key=lambda p: p.stat().st_size)
        cached = self.mihandle._cache.get(uuid)
        duration = None
        if cached:
            for track in cached.get("media", {}).get("track", []):
                if track.get("@type") == "Video" and "Duration" in track:
                    duration = float(track["Duration"])
                    break

        if duration is None:
            mi = MediaInfo.parse(str(largest))
            for track in mi.tracks:
                if track.track_type == "Video" and track.duration:
                    duration = float(track.duration)
                    break

        duration = self._checked_duration(duration, largest)
        log.debug(f"RETURNING LARGEST ({str(largest)}) + DURATION ({duration})")
        return str(largest), duration

    def _get_episode_identifier(self, path):
        # Con la temporada: S00E01 y S01E01 no comparten capturas.
        match = re.search(r"S(\d+)E(\d+)", Path(path).name, re.IGNORECASE)
        return f"S{match.group(1)}E{match.group(2)}".upper() if match else Path(path).stem.split(".")[-1]

    def _first_episode(self, filelist):
        """El capítulo de número más bajo; los especiales (S00) solo si el pack no trae otra temporada."""

        def orden(path):
            match = re.search(r"S(\d+)E(\d+)", Path(path).name, re.IGNORECASE)
            if not match:
                return (2, 0, 0, str(path))
            season, episode = int(match.group(1)), int(match.group(2))
            return (1 if season == 0 else 0, season, episode, str(path))

        return min((p for p in filelist if self._is_video_file(p)), key=orden, default=None)

    def _is_video_file(self, path):
        return Path(path).suffix.lower() in {".mkv", ".mp4", ".avi", ".mov", ".wmv", ".flv", ".webm"}

    async def _ffprobe(self, file_path: str, *extra_args, ffdebug=False) -> dict:
        """Run ffprobe asynchronously and return parsed JSON output."""
        import json

        cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", *extra_args, str(file_path)]  # Use str(file_path) for safety
        if ffdebug:
            log.info(f"Running ffprobe: {' '.join(cmd)!r}")
        try:
            process = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=300)  # 5-minute timeout to prevent hangs
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()  # Wait for kill to complete
                raise RuntimeError(f"ffprobe timed out for {file_path}")

            stderr_text = stderr.decode("utf-8", errors="ignore").strip()
            if process.returncode != 0:
                raise RuntimeError(f"ffprobe failed with code {process.returncode}: {stderr_text}")

            if not stdout:
                raise RuntimeError("ffprobe returned empty output")

            return json.loads(stdout.decode("utf-8"))

        except json.JSONDecodeError as e:
            raise RuntimeError(f"ffprobe returned invalid JSON: {e}") from e
        except Exception as e:
            raise RuntimeError(f"ffprobe error: {str(e)}") from e

    async def _optimize_image(self, image_path: str):
        """Run oxipng to losslessly optimize the PNG, replacing it only once oxipng has finished."""
        optimized = f"{image_path}.oxipng"
        try:
            process = await asyncio.create_subprocess_exec(
                OXIPNG,
                "-o",
                str(self.oxipng_level),
                "--out",
                optimized,
                "--",
                str(image_path),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, stderr = await asyncio.wait_for(process.communicate(), timeout=300)
            except asyncio.TimeoutError:
                raise RuntimeError("timed out") from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            if process.returncode != 0:
                raise RuntimeError(stderr.decode("utf-8", errors="ignore").strip() or f"exit {process.returncode}")
            os.replace(optimized, image_path)
            log.debug(f"Optimized {image_path} with oxipng level {self.oxipng_level}")
        except Exception as e:
            log.warning(f"Failed to optimize {image_path} with oxipng: {e}")
        finally:
            if os.path.exists(optimized):
                os.remove(optimized)

    @staticmethod
    def kill_orphaned_ffmpeg() -> None:
        for proc in psutil.process_iter(["pid", "name"]):
            if "ffmpeg" in proc.info["name"]:
                try:
                    proc.terminate()
                except Exception:
                    pass
