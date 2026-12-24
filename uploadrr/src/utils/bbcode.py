import re

# Bold - KEEP
# Italic - KEEP
# Underline - KEEP
# Strikethrough - KEEP
# Color - KEEP
# URL - KEEP
# PARSING - Probably not exist in uploads
# Spoiler - KEEP

# QUOTE - CONVERT to CODE
# PRE - CONVERT to CODE
# Hide - CONVERT to SPOILER
# COMPARISON - CONVERT

# LIST - REMOVE TAGS/REPLACE with * or something

# Size - REMOVE TAGS

# Align - REMOVE (ALL LEFT ALIGNED)
# VIDEO - REMOVE
# HR - REMOVE
# MEDIAINFO - REMOVE
# MOVIE - REMOVE
# PERSON - REMOVE
# USER - REMOVE
# IMG - REMOVE?
# INDENT - Probably not an issue, but maybe just remove tags


_COMPARISON_URL = re.compile(r"https?://[^\s,\[\]<>]+", re.IGNORECASE)
_IMAGE_EXTENSION = re.compile(r"\.(?:png|jpg)(?=$|[?&#;])", re.IGNORECASE)


def comparison_image_urls(body: str) -> list[str]:
    """Read whole image URLs, including proxy URLs with the filename in the query."""
    return [url for url in _COMPARISON_URL.findall(body) if _IMAGE_EXTENSION.search(url)]


class BBCODE:
    def __init__(self):
        pass

    def convert_pre_to_code(self, desc):
        desc = desc.replace("[pre]", "[code]").replace("[/pre]", "[/code]")
        return desc

    def convert_hide_to_spoiler(self, desc):
        desc = desc.replace("[hide", "[spoiler").replace("[/hide]", "[/spoiler]")
        return desc

    def convert_comparison_to_collapse(self, desc, max_width):
        comparisons = re.findall(r"\[comparison=[\s\S]*?\[\/comparison\]", desc)
        for comp in comparisons:
            line = []
            output = []
            comp_sources = comp.split("]", 1)[0].replace("[comparison=", "").replace(" ", "").split(",")
            comp_images = comparison_image_urls(comp.split("]", 1)[1].removesuffix("[/comparison]"))
            screens_per_line = len(comp_sources)
            img_size = int(max_width / screens_per_line)
            if img_size > 350:
                img_size = 350
            for img in comp_images:
                img = img.strip()
                if img != "":
                    bb = f"[url={img}][img={img_size}]{img}[/img][/url]"
                    line.append(bb)
                    if len(line) == screens_per_line:
                        output.append("".join(line))
                        line = []
            output = "\n".join(output)
            new_bbcode = f"[spoiler={' vs '.join(comp_sources)}][center]{' | '.join(comp_sources)}[/center]\n{output}[/spoiler]"
            desc = desc.replace(comp, new_bbcode)
        return desc
