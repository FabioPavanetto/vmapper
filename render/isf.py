"""Load ISF (Interactive Shader Format) generative shaders as vmapper effects.

ISF is an open spec (https://isf.video): a JSON header in a leading block comment
with an INPUTS array, followed by GLSL whose main() writes gl_FragColor and may use
builtins TIME, RENDERSIZE, isf_FragNormCoord. This loader is clean-room; it does not
bundle any third-party ISF shader, only loads files the user supplies.

Only generative inputs are supported: float, bool, long/int, point2D, color.
`image` inputs (external textures) are not wired here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from vmapper.render.shader_loader import BUILTINS, Effect, _layout, build_fragment_source

_HEADER = re.compile(r"/\*(.*?)\*/", re.DOTALL)
_ISF_TYPE = {"float": "float", "bool": "bool", "long": "int", "event": "bool",
             "point2D": "vec2", "color": "vec4"}


class ISFError(ValueError):
    pass


def _coerce_default(isf_type: str, value, comps: int):
    if value is None:
        return [0.0] * comps if comps > 1 else (1 if isf_type == "bool" else 0.0)
    if isf_type == "bool" or isf_type == "event":
        return 1 if (value in (True, 1, 1.0)) else 0
    if isinstance(value, list):
        return [float(v) for v in value][:comps] + [0.0] * (comps - len(value))
    return float(value) if isf_type != "long" else int(value)


def parse_isf(source: str, effect_id: str, label: str | None = None, category: str = "generative"):
    """Return an Effect for an ISF shader string.

    An INPUT named exactly "inputImage" (the ISF-standard name for "the image this
    filter processes") makes this a *filter* rather than a generator: the Effect is
    marked `sampler=True` (reusing the same binding-2 sampler2D already wired for
    `media.texture`) instead of getting a regular uniform, and the shader body can
    sample it via the standard ISF `IMG_NORM_PIXEL`/`IMG_PIXEL` macros. Used for
    Master Shaders (full-frame post-processing); any other `image`-typed INPUT is
    still unsupported.
    """
    m = _HEADER.search(source)
    if not m:
        raise ISFError("no ISF JSON header block comment")
    try:
        header = json.loads(m.group(1))
    except json.JSONDecodeError as exc:
        raise ISFError(f"bad ISF header JSON: {exc}") from exc
    body = source[m.end():]

    uniforms_raw = list(BUILTINS)
    is_filter = False
    for inp in header.get("INPUTS", []):
        itype = inp.get("TYPE")
        if itype == "image":
            if inp.get("NAME") == "inputImage":
                is_filter = True
            continue                       # other image inputs still unsupported
        if itype not in _ISF_TYPE:
            raise ISFError(f"unsupported INPUT type {itype!r}")
        gl_type = _ISF_TYPE[itype]
        comps = {"vec2": 2, "vec4": 4}.get(gl_type, 1)
        uniforms_raw.append({
            "name": inp["NAME"], "type": gl_type,
            "default": _coerce_default(itype, inp.get("DEFAULT"), comps),
            "min": inp.get("MIN"), "max": inp.get("MAX"),
            "label": inp.get("LABEL", inp["NAME"]),
        })
    from vmapper.render.shader_loader import DescriptorError
    try:
        specs, size = _layout(uniforms_raw)
    except DescriptorError as exc:
        # _layout() raises its own error type for a malformed uniform (e.g. a
        # MIN > MAX pair) -- from this loader's point of view that's just
        # another "not a valid ISF shader" case, so callers only need to
        # catch ISFError, not also know about shader_loader's own exception.
        raise ISFError(str(exc)) from exc
    effect = Effect(effect_id, label or header.get("DESCRIPTION") or effect_id,
                    category, tuple(specs), size, _wrap_isf(body, is_filter), sampler=is_filter)
    return effect


def _wrap_isf(body: str, is_filter: bool = False) -> str:
    """Adapt ISF GLSL to our effect(vec2 uv) contract.

    Provides ISF builtins and renames the shader's own main() so our wrapper can
    call it. gl_FragColor writes are captured via a module-level out variable. For
    filters, `inputImage` aliases the effect's own `source` sampler (bound at
    binding 2, same mechanism as `media.texture`) and the standard ISF sampling
    macros are provided.
    """
    # rename the ISF entry point so it doesn't clash with our generated main()
    renamed = re.sub(r"\bvoid\s+main\s*\(\s*(void)?\s*\)", "void isf_main()", body, count=1)
    lines = [
        "vec4 _isf_out = vec4(0.0);",
        "#define gl_FragColor _isf_out",
        "#define TIME time",
        "#define RENDERSIZE resolution",
        "#define isf_FragNormCoord vUvGlobal",
        "vec2 vUvGlobal;",
        # Some ISF/Shadertoy-style shaders read the real GLSL builtin gl_FragCoord
        # (absolute window-space pixel) instead of isf_FragNormCoord. Redirect it to
        # shape-local coordinates so the effect stays confined to the shape instead
        # of being anchored to the screen (and appearing to "leak" past its edges
        # when the shape moves/resizes/rotates).
        "#define gl_FragCoord (vec4(vUvGlobal * RENDERSIZE, 0.0, 1.0))",
    ]
    if is_filter:
        lines += [
            "#define inputImage source",
            "vec4 IMG_NORM_PIXEL(sampler2D img, vec2 loc) { return texture(img, loc); }",
            "vec4 IMG_PIXEL(sampler2D img, vec2 loc) { return texture(img, loc / RENDERSIZE); }",
            "vec4 IMG_THIS_NORM_PIXEL(sampler2D img) { return texture(img, vUvGlobal); }",
        ]
    lines += [
        renamed,
        "vec4 effect(vec2 uv) {",
        "    vUvGlobal = uv;",
        "    _isf_out = vec4(0.0);",
        "    isf_main();",
        "    return _isf_out;",
        "}",
    ]
    return "\n".join(lines)


def load_isf_file(path: str | Path, effect_id: str | None = None, category: str = "generative"):
    p = Path(path)
    prefix = "master" if category == "master" else "generative"
    return parse_isf(p.read_text(errors="replace"), effect_id or f"{prefix}.{p.stem}", p.stem, category)


def compile_isf(effect: Effect) -> bytes:
    """Compile the wrapped ISF effect to a .qsb (raises on GLSL error)."""
    from vmapper.render.shader_loader import bake
    return bake(build_fragment_source(effect), "fragment")
