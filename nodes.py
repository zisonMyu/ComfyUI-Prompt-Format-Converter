"""
ComfyUI Prompt Format Converter

Converts prompt text between SD, SD(anima), NAI3, NAI4, and NewBie XML.
The node is intentionally local and dependency-free so it can run inside a
portable ComfyUI install.

Supported conversion rules:
  SD -> NAI3:  (tag:1.05) -> {tag}, (tag:0.95) -> [tag]
  NAI3 -> SD:  {tag} -> (tag:1.05), {{{tag}}} -> (tag:1.1576), [tag] -> (tag:0.9524)
  SD -> NAI4:  (tag:1.2) -> 1.2::tag::
  NAI4 -> SD:  1.5::tag:: -> (tag:1.5)
  NewBie:      XML structure using SD weight syntax inside element text

Artist prefix rules:
  SD:          plain artist tag, e.g. wlop
  SD(anima):   @artist tag, e.g. @wlop
  NAI3/NAI4:   artist: tag, e.g. artist:wlop
  NewBie:      artists are placed in <style> when generating XML
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from html import escape as xml_escape
from html import unescape as xml_unescape

_NAI3_MULT = 1.05
_MAX_NAI3_LEVEL = 12

_RE_SD_WEIGHTED = re.compile(r"(?<!\\)\(((?:[^()\n\\]|\\[^\n])*):(\d+(?:\.\d+)?)\)")
_RE_SD_UNWEIGHTED = re.compile(r"(?<!\\)\(((?:[^()\n\\]|\\[^\n])*)\)(?!\s*:)")
_RE_NAI4 = re.compile(r"(\d+(?:\.\d+)?)::([^:\n]+)::")
_RE_AT_PREFIX = re.compile(r"@(?=[A-Za-z0-9_])")
_RE_ARTIST_PREFIX = re.compile(r"\bartist:")
_RE_COMMENT = re.compile(r"\s+#.*$")
_RE_XML_TAG = re.compile(r"<\s*(character_\d+|general_tags)\b", re.I)

_FORMAT_META = {
    "SD": ("SD", ""),
    "SD(anima)": ("SD", "@"),
    "NAI3": ("NAI3", "artist:"),
    "NAI4": ("NAI4", "artist:"),
    "NewBie": ("SD", ""),
}
_ALL_FORMATS = ["SD", "SD(anima)", "NAI3", "NAI4", "NewBie"]
# Main prompt converter UI choices. NewBie remains supported internally and by artist formatting,
# while the requested source list focuses on prompt weight formats.
_PROMPT_SOURCE_FORMATS = ["Auto-detect", "SD", "SD(anima)", "NAI3", "NAI4"]
_PROMPT_TARGET_FORMATS = ["SD", "SD(anima)", "NAI3", "NAI4", "NewBie"]
_SRC_FORMATS = ["Auto-detect"] + _ALL_FORMATS

_NEWBIE_CHARACTER_FIELDS = ["n", "gender", "appearance", "clothing", "expression", "action", "position"]
_NEWBIE_GENERAL_FIELDS = [
    "count", "style", "background", "lighting", "atmosphere", "quality", "objects", "other", "caption"
]

_COUNT_TAGS = {
    "1girl", "1boy", "2girls", "2boys", "3girls", "3boys", "multiple girls", "multiple boys", "solo",
}
_QUALITY_TAGS = {
    "masterpiece", "best quality", "high quality", "high resolution", "highres", "absurdres",
    "incredibly absurdres", "official art",
}
_APPEARANCE_HINTS = (
    " hair", " eyes", "twintails", "ponytail", "braid", "bangs", "ahoge", "sidelocks", "hime cut",
    "short hair", "long hair", "medium hair", "very long hair", "bob cut",
)
_CLOTHING_HINTS = (
    "shirt", "skirt", "dress", "coat", "jacket", "hoodie", "sweater", "blouse", "uniform", "kimono",
    "pants", "shorts", "thighhighs", "pantyhose", "socks", "boots", "shoes", "hat", "ribbon",
    "choker", "necklace", "gloves", "cape", "armor", "bikini", "swimsuit",
)
_EXPRESSION_TAGS = {
    "smile", "light smile", "grin", "smirk", "open mouth", "closed mouth", "angry", "annoyed",
    "sad", "frown", "serious", "surprised", "embarrassed", "blush", "crying", "tears",
    "expressionless", "closed eyes", "one eye closed", "happy", "pout", "scowl",
}
_ACTION_HINTS = (
    "standing", "sitting", "kneeling", "lying", "walking", "running", "jumping", "arms", "hand",
    "holding", "looking", "pose", "hug", "kiss", "leaning", "reaching", "crossed legs", "legs up",
)
_BACKGROUND_HINTS = (
    "background", "outdoors", "indoors", "sky", "cloud", "city", "street", "forest", "beach", "room",
    "classroom", "bedroom", "garden", "park", "water", "ocean", "mountain", "night", "sunset",
)
_LIGHTING_HINTS = (
    "lighting", "sunlight", "moonlight", "rim lighting", "backlighting", "bloom", "glow", "shadow",
    "depth of field", "bokeh", "lens flare",
)
_VIEW_HINTS = (
    "from above", "from below", "from behind", "from side", "straight-on", "cowboy shot", "upper body",
    "full body", "portrait", "close-up", "wide shot", "pov", "dutch angle", "centered", "symmetry",
)


def _strip_inline_comment(line: str) -> str:
    return _RE_COMMENT.sub("", line).strip()


def _split_tags(text: str) -> list[str]:
    """Split comma-separated prompt tags while respecting weight structures."""
    parts: list[str] = []
    buf: list[str] = []
    paren = brace = bracket = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            buf.append(ch)
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        if ch == "," and paren == 0 and brace == 0 and bracket == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
        else:
            buf.append(ch)
        i += 1
    part = "".join(buf).strip()
    if part:
        parts.append(part)
    return parts


def _join_tags(tags: list[str]) -> str:
    return ", ".join(t.strip() for t in tags if t and t.strip())


def _parse_nai3(text: str, pos: int = 0):
    out: list[str] = []
    i = pos
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("}", "]"):
            break
        if ch == "\\" and i + 1 < n:
            out.append(ch)
            out.append(text[i + 1])
            i += 2
            continue
        if ch in ("{", "["):
            open_c = ch
            close_c = "}" if ch == "{" else "]"
            level = 0
            while i < n and text[i] == open_c:
                level += 1
                i += 1
            inner, i = _parse_nai3(text, i)
            closed = 0
            while i < n and text[i] == close_c and closed < level:
                closed += 1
                i += 1
            base = _NAI3_MULT if open_c == "{" else (1.0 / _NAI3_MULT)
            weight = round(base ** level, 4)
            tags = _split_tags(inner)
            out.append(_join_tags([f"({tag}:{weight})" for tag in tags]))
            continue
        out.append(ch)
        i += 1
    return "".join(out), i


def nai3_to_sd(text: str) -> str:
    result, _ = _parse_nai3(text)
    return result


def _sd_weight_to_nai3(tag: str, weight: float) -> str:
    if abs(weight - 1.0) < 1e-4:
        return tag
    level = max(1, min(round(abs(math.log(weight)) / math.log(_NAI3_MULT)), _MAX_NAI3_LEVEL))
    open_c, close_c = ("{", "}") if weight > 1.0 else ("[", "]")
    return open_c * level + tag + close_c * level


def sd_to_nai3(text: str) -> str:
    def weighted(match: re.Match) -> str:
        return _sd_weight_to_nai3(match.group(1).strip(), float(match.group(2)))

    def unweighted(match: re.Match) -> str:
        return "{" + match.group(1).strip() + "}"

    out = _RE_SD_WEIGHTED.sub(weighted, text)
    return _RE_SD_UNWEIGHTED.sub(unweighted, out)


def nai4_to_sd(text: str) -> str:
    return _RE_NAI4.sub(lambda m: f"({m.group(2).strip()}:{m.group(1)})", text)


def sd_to_nai4(text: str) -> str:
    out = _RE_SD_WEIGHTED.sub(lambda m: f"{m.group(2)}::{m.group(1).strip()}::", text)
    return _RE_SD_UNWEIGHTED.sub(lambda m: f"1.1::{m.group(1).strip()}::", out)


_WEIGHT_CONV = {
    ("NAI3", "SD"): nai3_to_sd,
    ("SD", "NAI3"): sd_to_nai3,
    ("NAI4", "SD"): nai4_to_sd,
    ("SD", "NAI4"): sd_to_nai4,
    ("NAI3", "NAI4"): lambda text: sd_to_nai4(nai3_to_sd(text)),
    ("NAI4", "NAI3"): lambda text: sd_to_nai3(nai4_to_sd(text)),
}


def _prefix_from_option(fmt: str) -> str:
    return _FORMAT_META.get(fmt, ("SD", ""))[1]


def _convert_artist_prefix(text: str, old: str, new: str) -> str:
    if old == new:
        return text
    if old == "@":
        return _RE_AT_PREFIX.sub(new, text)
    if old == "artist:":
        return _RE_ARTIST_PREFIX.sub(new, text)
    # Plain SD artist tags are indistinguishable from normal tags; do not guess.
    return text


def detect_format(text: str) -> str:
    stripped = text.strip()
    if _RE_XML_TAG.search(stripped):
        return "NewBie"
    if _RE_NAI4.search(stripped):
        return "NAI4"
    if re.search(r"(?<!\\)[{}\[\]]", stripped):
        return "NAI3"
    if _RE_AT_PREFIX.search(stripped):
        return "SD(anima)"
    return "SD"


def _escape_all_literal_parentheses(text: str) -> str:
    return re.sub(r"(?<!\\)([()])", r"\\\1", text)


def _escape_sd_literal_parentheses(text: str) -> str:
    placeholders: list[str] = []

    def keep_weight(match: re.Match) -> str:
        placeholders.append(match.group(0))
        return f"\x00W{len(placeholders) - 1}\x00"

    protected = _RE_SD_WEIGHTED.sub(keep_weight, text)
    protected = _escape_all_literal_parentheses(protected)
    for i, value in enumerate(placeholders):
        protected = protected.replace(f"\x00W{i}\x00", value)
    return protected


def escape_literal_parentheses(text: str, target_format: str) -> str:
    if target_format in ("SD", "SD(anima)", "NewBie"):
        return _escape_sd_literal_parentheses(text)
    return _escape_all_literal_parentheses(text)


def _warning_for_nai3(text: str, source_weight: str) -> str:
    sd_text = text
    if source_weight == "NAI4":
        sd_text = nai4_to_sd(text)
    elif source_weight == "NAI3":
        sd_text = nai3_to_sd(text)
    heavy = []
    for match in _RE_SD_WEIGHTED.finditer(sd_text):
        try:
            weight = float(match.group(2))
        except ValueError:
            continue
        if weight > 1.5:
            heavy.append(f"{match.group(1).strip()}:{weight:g}")
    if heavy:
        return "NAI3 warning: weights over 1.5 require deep brace nesting; NAI4 is recommended. Tags: " + ", ".join(heavy[:8])
    return ""


def _clean_prompt_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.endswith(":") or line.startswith("#"):
            continue
        line = _strip_inline_comment(line)
        if line:
            lines.append(line)
    return lines


def _text_to_tags(text: str) -> list[str]:
    normalized = ", ".join(_clean_prompt_lines(text))
    tags = []
    for tag in _split_tags(normalized):
        cleaned = tag.strip()
        if cleaned and not cleaned.startswith("Character"):
            tags.append(cleaned)
    return tags


def _matches_hint(lowered: str, hints: tuple[str, ...]) -> bool:
    for hint in hints:
        h = hint.strip().lower()
        if not h:
            continue
        if lowered == h or lowered.startswith(h + " ") or lowered.endswith(" " + h) or (" " + h + " ") in lowered:
            return True
    return False
def _classify_tags_for_newbie(tags: list[str]) -> dict[str, list[str]]:
    data = {field: [] for field in _NEWBIE_GENERAL_FIELDS + _NEWBIE_CHARACTER_FIELDS}
    for tag in tags:
        bare = tag.strip()
        lowered = bare.lower()
        if lowered in _COUNT_TAGS:
            data["count"].append(bare)
        elif lowered in _QUALITY_TAGS:
            data["quality"].append(bare)
        elif lowered.startswith("@") or lowered.startswith("artist:"):
            data["style"].append(re.sub(r"^(artist:|@)", "", bare))
        elif _matches_hint(lowered, _APPEARANCE_HINTS):
            data["appearance"].append(bare)
        elif _matches_hint(lowered, _CLOTHING_HINTS):
            data["clothing"].append(bare)
        elif lowered in _EXPRESSION_TAGS:
            data["expression"].append(bare)
        elif _matches_hint(lowered, _ACTION_HINTS):
            data["action"].append(bare)
        elif _matches_hint(lowered, _BACKGROUND_HINTS):
            data["background"].append(bare)
        elif _matches_hint(lowered, _LIGHTING_HINTS):
            data["lighting"].append(bare)
        elif _matches_hint(lowered, _VIEW_HINTS):
            data["other"].append(bare)
        else:
            data["other"].append(bare)
    return data


def sd_to_newbie(text: str) -> str:
    tags = _text_to_tags(text)
    data = _classify_tags_for_newbie(tags)
    parts = ["<character_1>"]
    if data["count"]:
        parts.append(f"<gender>{xml_escape(_join_tags(data['count']))}</gender>")
    for field in ("appearance", "clothing", "expression", "action", "position"):
        value = _join_tags(data[field])
        if value:
            parts.append(f"<{field}>{xml_escape(value)}</{field}>")
    parts.append("</character_1>")
    parts.append("<general_tags>")
    for field in _NEWBIE_GENERAL_FIELDS:
        value = _join_tags(data[field])
        if value:
            parts.append(f"<{field}>{xml_escape(value)}</{field}>")
    parts.append("</general_tags>")
    return "\n".join(parts)


def _read_xml_child(parent: ET.Element, name: str) -> str:
    child = parent.find(name)
    if child is None or child.text is None:
        return ""
    return xml_unescape(child.text.strip())


def _dedupe_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for tag in tags:
        key = tag.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(tag.strip())
    return out


def newbie_to_sd(text: str, include_comments: bool = False) -> str:
    wrapped = f"<root>{text}</root>"
    try:
        root = ET.fromstring(wrapped)
    except ET.ParseError:
        # Be forgiving: if XML is malformed, return the original as normal text.
        return text

    lines: list[str] = []
    flat_tags: list[str] = []
    characters = root.findall("character_1") + [
        c for c in root if re.match(r"character_\d+", c.tag) and c.tag != "character_1"
    ]
    for idx, character in enumerate(characters, start=1):
        char_tags: list[str] = []
        for field in _NEWBIE_CHARACTER_FIELDS:
            value = _read_xml_child(character, field)
            if value:
                char_tags.extend(_split_tags(value))
        char_tags = _dedupe_tags(char_tags)
        if char_tags:
            if include_comments:
                lines.append(f"Character{idx}:")
                lines.append(_join_tags(char_tags) + ", # character")
            else:
                flat_tags.extend(char_tags)

    general = root.find("general_tags")
    if general is not None:
        sections = [
            ("quality", "quality"), ("style", "artist/style"), ("count", "count"), ("background", "scene"),
            ("lighting", "lighting"), ("atmosphere", "atmosphere"), ("objects", "objects"),
            ("other", "other"), ("caption", "natural prompt"),
        ]
        for field, label in sections:
            value = _read_xml_child(general, field)
            if not value:
                continue
            tags = _dedupe_tags(_split_tags(value))
            if include_comments:
                lines.append(f"{_join_tags(tags)}, # {label}")
            else:
                flat_tags.extend(tags)
    if include_comments:
        return "\n".join(lines)
    return _join_tags(_dedupe_tags(flat_tags))

def _format_with_comments(text: str, target_format: str, detected: str) -> str:
    if target_format == "NewBie":
        return text
    tags = _text_to_tags(text)
    data = _classify_tags_for_newbie(tags)
    sections = []
    if data["quality"]:
        sections.append(("# quality", data["quality"]))
    if data["style"]:
        style_tags = data["style"]
        prefix = _prefix_from_option(target_format)
        if prefix:
            style_tags = [tag if tag.startswith(prefix) else prefix + re.sub(r"^(artist:|@)", "", tag) for tag in style_tags]
        sections.append(("# artist/style", style_tags))
    if data["count"]:
        sections.append(("# count", data["count"]))
    char = data["appearance"] + data["clothing"] + data["expression"] + data["action"] + data["position"]
    if char:
        sections.append(("# character", char))
    scene = data["background"] + data["lighting"]
    if scene:
        sections.append(("# scene and lighting", scene))
    if data["other"]:
        sections.append(("# other", data["other"]))
    if not sections:
        return text
    lines = [f"# converted from {detected} to {target_format}"]
    for label, values in sections:
        lines.append(label)
        lines.append(_join_tags(values) + ",")
    lines.append("# natural prompt")
    lines.append("skip")
    return "\n".join(lines)


def convert_prompt(
    text: str,
    source: str,
    target: str,
    escape_parentheses_flag: bool = True,
    include_comments: bool = False,
):
    detected = detect_format(text)
    actual = detected if source == "Auto" else source
    warnings: list[str] = []

    # Fast path: if the input already looks like the requested output format,
    # avoid regex conversion, prefix rewriting, and parenthesis escaping.
    if detected == target and not include_comments:
        return text, detected, ""

    if target == "NewBie":
        sd_text = text
        src_weight = _FORMAT_META.get(actual, ("SD", ""))[0]
        if actual == "NewBie":
            result = text
        else:
            if src_weight != "SD":
                fn = _WEIGHT_CONV.get((src_weight, "SD"))
                if fn:
                    sd_text = fn(sd_text)
            # Keep explicit @ / artist: prefixes until classification so artist tags can become <style>.
            result = sd_to_newbie(sd_text)
        if escape_parentheses_flag:
            result = escape_literal_parentheses(result, target)
        return result, actual, "\n".join(w for w in warnings if w)

    if actual == "NewBie":
        result = newbie_to_sd(text, include_comments=include_comments)
        src_weight = "SD"
        src_prefix = ""
    else:
        result = text
        src_weight, src_prefix = _FORMAT_META.get(actual, ("SD", ""))

    tgt_weight, tgt_prefix = _FORMAT_META.get(target, ("SD", ""))

    if target == "NAI3":
        warning = _warning_for_nai3(result, src_weight)
        if warning:
            warnings.append(warning)

    if src_weight != tgt_weight:
        fn = _WEIGHT_CONV.get((src_weight, tgt_weight))
        if fn:
            result = fn(result)

    if src_prefix != tgt_prefix:
        result = _convert_artist_prefix(result, src_prefix, tgt_prefix)

    if escape_parentheses_flag:
        result = escape_literal_parentheses(result, target)

    if include_comments:
        result = _format_with_comments(result, target, actual)

    return result, actual, "\n".join(w for w in warnings if w)

def scale_weights(text: str, fmt: str, factor: float, clamp: float) -> str:
    fmt = detect_format(text) if fmt == "Auto" else fmt
    if fmt == "NewBie":
        return sd_to_newbie(scale_weights(newbie_to_sd(text), "SD", factor, clamp))
    weight_fmt = _FORMAT_META.get(fmt, ("SD", ""))[0]
    if weight_fmt == "NAI3":
        return sd_to_nai3(scale_weights(nai3_to_sd(text), "SD", factor, clamp))
    if weight_fmt == "NAI4":
        def repl_nai4(match: re.Match) -> str:
            weight = min(round(float(match.group(1)) * factor, 4), clamp)
            return f"{weight}::{match.group(2)}::"
        return _RE_NAI4.sub(repl_nai4, text)

    def repl_sd(match: re.Match) -> str:
        weight = min(round(float(match.group(2)) * factor, 4), clamp)
        return f"({match.group(1)}:{weight})"
    return _RE_SD_WEIGHTED.sub(repl_sd, text)


class PromptFormatConverter:
    """Convert prompts between SD, SD(anima), NAI3, NAI4, and NewBie XML."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True, "default": ""}),
                "source_format": (_PROMPT_SOURCE_FORMATS,),
                "target_format": (_PROMPT_TARGET_FORMATS,),
                "escape_parentheses": ("BOOLEAN", {"default": True}),
                "include_comments": ("BOOLEAN", {"default": False}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("converted_prompt", "detected_source_format", "warnings")
    FUNCTION = "run"
    CATEGORY = "Prompt Tools"

    def run(self, prompt, source_format, target_format, escape_parentheses, include_comments):
        source = "Auto" if source_format == "Auto-detect" else source_format
        result, detected, warnings = convert_prompt(
            prompt,
            source,
            target_format,
            escape_parentheses_flag=escape_parentheses,
            include_comments=include_comments,
        )
        return result, detected, warnings


class PromptWeightScaler:
    """Multiply explicit prompt weights while preserving the selected format."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True, "default": ""}),
                "format": (_SRC_FORMATS,),
                "scale": ("FLOAT", {"default": 1.0, "min": 0.01, "max": 5.0, "step": 0.05}),
                "clamp_max": ("FLOAT", {"default": 2.0, "min": 0.1, "max": 10.0, "step": 0.1}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("scaled_prompt",)
    FUNCTION = "run"
    CATEGORY = "Prompt Tools"

    def run(self, prompt, format, scale, clamp_max):
        fmt = "Auto" if format == "Auto-detect" else format
        return (scale_weights(prompt, fmt, scale, clamp_max),)


_ARTIST_STYLE_OPTIONS = ["Auto-detect", "plain SD", "@ - SD(anima)", "artist: - NAI"]
_ARTIST_TARGET_OPTIONS = ["plain SD", "@ - SD(anima)", "artist: - NAI", "NewBie <style>"]
_ARTIST_STYLE_TO_PREFIX = {
    "Auto-detect": None,
    "plain SD": "",
    "@ - SD(anima)": "@",
    "artist: - NAI": "artist:",
    "NewBie <style>": "",
}


def _detect_artist_prefix_style(text: str) -> tuple[str, str]:
    if _RE_ARTIST_PREFIX.search(text):
        return "artist:", "artist: - NAI"
    if _RE_AT_PREFIX.search(text):
        return "@", "@ - SD(anima)"
    return "", "plain SD"


def _normalize_artist_names(artist_names: str, escape_parentheses: bool) -> list[str]:
    names = [name.strip() for name in re.split(r"[,\n]", artist_names) if name.strip()]
    cleaned = [re.sub(r"^(artist:|@)", "", name).strip() for name in names]
    if escape_parentheses:
        cleaned = [_escape_all_literal_parentheses(name) for name in cleaned]
    return [name for name in cleaned if name]


class ArtistNameConverter:
    """Convert a standalone artist-name list between plain SD, @, artist:, and NewBie <style>."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "artist_names": ("STRING", {"multiline": True, "default": "", "placeholder": "wlop\nartist:ask(askzy)\n@torino_aqua"}),
                "source_style": (_ARTIST_STYLE_OPTIONS,),
                "target_style": (_ARTIST_TARGET_OPTIONS,),
                "escape_parentheses": ("BOOLEAN", {"default": True}),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("converted_artists", "detected_source_style")
    FUNCTION = "run"
    CATEGORY = "Prompt Tools/Artist"

    def run(self, artist_names, source_style, target_style, escape_parentheses):
        if source_style == "Auto-detect":
            _, detected = _detect_artist_prefix_style(artist_names)
        else:
            detected = source_style
        cleaned = _normalize_artist_names(artist_names, escape_parentheses)
        if target_style == "NewBie <style>":
            return f"<style>{xml_escape(_join_tags(cleaned))}</style>", detected
        prefix = _ARTIST_STYLE_TO_PREFIX.get(target_style, "")
        return _join_tags([prefix + name for name in cleaned]), detected

class ArtistTagFormatter:
    """Format artist names for SD, SD(anima), NAI3, NAI4, or NewBie."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "artist_names": ("STRING", {"multiline": True, "default": "", "placeholder": "wlop\nask(askzy)"}),
                "target_format": (_PROMPT_TARGET_FORMATS,),
                "escape_parentheses": ("BOOLEAN", {"default": True}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("formatted_artists",)
    FUNCTION = "run"
    CATEGORY = "Prompt Tools"

    def run(self, artist_names, target_format, escape_parentheses):
        cleaned = _normalize_artist_names(artist_names, escape_parentheses)
        if target_format == "NewBie":
            return (f"<style>{xml_escape(_join_tags(cleaned))}</style>",)
        prefix = _prefix_from_option(target_format)
        return (_join_tags([prefix + name for name in cleaned]),)


class ArtistPrefixConverter:
    """Convert explicit artist prefixes without changing weight syntax."""

    _SRC_OPTS = ["Auto-detect", "@ - SD(anima)", "artist: - NAI", "none - plain SD"]
    _TGT_OPTS = ["none - plain SD", "@ - SD(anima)", "artist: - NAI"]
    _OPT_TO_PREFIX = {
        "Auto-detect": None,
        "@ - SD(anima)": "@",
        "artist: - NAI": "artist:",
        "none - plain SD": "",
    }

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True, "default": ""}),
                "source_prefix": (cls._SRC_OPTS,),
                "target_prefix": (cls._TGT_OPTS,),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("converted_prompt", "detected_source_prefix")
    FUNCTION = "run"
    CATEGORY = "Prompt Tools"

    def run(self, prompt, source_prefix, target_prefix):
        src = self._OPT_TO_PREFIX.get(source_prefix)
        tgt = self._OPT_TO_PREFIX.get(target_prefix, "")
        if src is None:
            if _RE_ARTIST_PREFIX.search(prompt):
                src = "artist:"
                detected = "artist: - NAI"
            elif _RE_AT_PREFIX.search(prompt):
                src = "@"
                detected = "@ - SD(anima)"
            else:
                src = ""
                detected = "none - plain SD"
        else:
            detected = source_prefix
        return _convert_artist_prefix(prompt, src, tgt), detected


NODE_CLASS_MAPPINGS = {
    "PromptFormatConverter": PromptFormatConverter,
    "PromptWeightScaler": PromptWeightScaler,
    "ArtistTagFormatter": ArtistTagFormatter,
    "ArtistNameConverter": ArtistNameConverter,
    "ArtistPrefixConverter": ArtistPrefixConverter,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "PromptFormatConverter": "Prompt Format Converter (SD/NAI/NewBie)",
    "PromptWeightScaler": "Prompt Weight Scaler",
    "ArtistTagFormatter": "Artist Tag Formatter",
    "ArtistNameConverter": "Artist Name Converter",
    "ArtistPrefixConverter": "Artist Prefix Converter",
}









