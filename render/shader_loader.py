"""Effect descriptors -> GLSL 440 source + std140 uniform packing.

Descriptor schema (JSON, own design):
{
  "id": "fill.stripes", "label": "Stripes", "category": "fill",
  "fragment": "fill_stripes.frag",
  "uniforms": [{"name": "frequency", "type": "float", "min": 0, "max": 20,
                "default": 4, "label": "Frequency"}, ...]
}
The effect fragment file must define `vec4 effect(vec2 uv)`.
Built-in uniforms (always present, in this order): time, mainOpacity, resolution.
"""
from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SHADER_DIR = Path(__file__).parent / "shaders"
EFFECT_DIR = SHADER_DIR / "effects"


def app_data_dir() -> Path | None:
    """The user's writable vmapper folder in the packaged app (whose own folder is
    read-only and signed): ~/Library/Application Support/vmapper on macOS, or the
    platform equivalent. None when running from source (data stays in the package)."""
    import sys
    if not getattr(sys, "frozen", False):
        return None
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform.startswith("win"):
        import os
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path.home() / ".local" / "share"
    return base / "vmapper"


# imported ISF shaders (kept apart from the bundled ones)
USER_EFFECTS_DIR = (app_data_dir() or SHADER_DIR) / "user_effects"

# (components, std140 alignment, std140 size)
_TYPES: dict[str, tuple[int, int, int]] = {
    "float": (1, 4, 4),
    "int": (1, 4, 4),
    "bool": (1, 4, 4),
    "vec2": (2, 8, 8),
    "vec3": (3, 16, 12),
    "vec4": (4, 16, 16),
}
BUILTINS: list[dict[str, Any]] = [
    {"name": "time", "type": "float", "default": 0.0, "builtin": True},
    {"name": "mainOpacity", "type": "float", "min": 0.0, "max": 1.0, "default": 1.0, "label": "Opacity"},
    {"name": "resolution", "type": "vec2", "default": [1.0, 1.0], "builtin": True},
]


class DescriptorError(ValueError):
    pass


@dataclass(frozen=True)
class UniformSpec:
    name: str
    type: str
    default: tuple[float, ...]
    minimum: float | None
    maximum: float | None
    label: str
    builtin: bool
    offset: int


@dataclass(frozen=True)
class Effect:
    id: str
    label: str
    category: str
    uniforms: tuple[UniformSpec, ...]
    block_size: int
    fragment_source: str
    sampler: bool = False       # declares `sampler2D source` bound at set 0 binding 2

    def spec(self, name: str) -> UniformSpec:
        for u in self.uniforms:
            if u.name == name:
                return u
        raise KeyError(name)

    def pack(self, values: dict[str, Any] | None = None) -> bytes:
        """Pack uniform values (missing -> defaults) into a std140 buffer."""
        values = values or {}
        buf = bytearray(self.block_size)
        for u in self.uniforms:
            raw = values.get(u.name, u.default)
            comps = _TYPES[u.type][0]
            seq = tuple(raw) if isinstance(raw, (list, tuple)) else (raw,)
            if len(seq) != comps:
                raise ValueError(f"{u.name}: expected {comps} component(s), got {len(seq)}")
            if u.type in ("int", "bool"):
                struct.pack_into("<i", buf, u.offset, int(seq[0]))
            else:
                struct.pack_into(f"<{comps}f", buf, u.offset, *map(float, seq))
        return bytes(buf)


def _layout(raw_uniforms: list[dict[str, Any]]) -> tuple[list[UniformSpec], int]:
    specs: list[UniformSpec] = []
    offset = 0
    seen: set[str] = set()
    for r in raw_uniforms:
        name, typ = r.get("name"), r.get("type")
        if not isinstance(name, str) or not name.isidentifier():
            raise DescriptorError(f"bad uniform name: {name!r}")
        if name in seen:
            raise DescriptorError(f"duplicate uniform: {name}")
        seen.add(name)
        if typ not in _TYPES:
            raise DescriptorError(f"{name}: unsupported type {typ!r}")
        comps, align, size = _TYPES[typ]
        offset = (offset + align - 1) // align * align
        default = r.get("default", 0.0)
        default_t = tuple(default) if isinstance(default, (list, tuple)) else (default,)
        if len(default_t) != comps:
            raise DescriptorError(f"{name}: default needs {comps} component(s)")
        lo, hi = r.get("min"), r.get("max")
        if lo is not None and hi is not None and lo > hi:
            raise DescriptorError(f"{name}: min > max")
        specs.append(UniformSpec(name, typ, default_t, lo, hi, r.get("label", name),
                                 bool(r.get("builtin", False)), offset))
        offset += size
    return specs, (offset + 15) // 16 * 16


def load_descriptor(path: Path) -> Effect:
    data = json.loads(path.read_text())
    for key in ("id", "label", "category", "fragment"):
        if key not in data:
            raise DescriptorError(f"{path.name}: missing {key!r}")
    raw = BUILTINS + list(data.get("uniforms", []))
    specs, size = _layout(raw)
    frag_path = path.parent / data["fragment"]
    if not frag_path.is_file():
        raise DescriptorError(f"{path.name}: fragment file {data['fragment']} not found")
    return Effect(data["id"], data["label"], data["category"], tuple(specs), size,
                  frag_path.read_text(), bool(data.get("sampler", False)))


def discover(effect_dir: Path = EFFECT_DIR) -> dict[str, Effect]:
    effects: dict[str, Effect] = {}
    for p in sorted(effect_dir.glob("*.json")):
        e = load_descriptor(p)
        if e.id in effects:
            raise DescriptorError(f"duplicate effect id {e.id}")
        effects[e.id] = e
    return effects


def uniform_block_glsl(effect: Effect) -> str:
    lines = ["layout(std140, binding = 1) uniform Params {"]
    for u in effect.uniforms:
        lines.append(f"    {u.type} {u.name};")
    lines.append("};")
    return "\n".join(lines)


def build_fragment_source(effect: Effect) -> str:
    common = (SHADER_DIR / "common.glsl").read_text()
    return "\n".join([
        "#version 440",
        "layout(location = 0) in vec2 vUv;",
        "layout(location = 1) in vec4 vAttr;",
        "layout(location = 2) in vec2 vCanvas;",
        "layout(location = 0) out vec4 fragColor;",
        uniform_block_glsl(effect),
        ("layout(binding = 2) uniform sampler2D source;" if effect.sampler else ""),
        common,
        effect.fragment_source,
        "void main() {",
        "    vec4 c = effect(vUv);",
        "    fragColor = writeFragment(c);",
        "}",
        "",
    ])


def vertex_source() -> str:
    return (SHADER_DIR / "surface.vert").read_text()


def find_qsb() -> str:
    """Locate Qt's `qsb` tool (bundled with PySide6 or on PATH)."""
    import shutil

    import PySide6

    bundled = Path(PySide6.__file__).parent / "qsb"
    if bundled.is_file():
        return str(bundled)
    found = shutil.which("qsb")
    if not found:
        raise RuntimeError("qsb not found (install PySide6 or Qt shader tools)")
    return found


def bake(source: str, stage: str, targets: tuple[str, ...] = ("--glsl", "410", "--msl", "12")) -> bytes:
    """Compile GLSL 440 with `qsb` into a .qsb container (SPIR-V + GLSL 410 + MSL 1.2).

    Raises RuntimeError with the compiler message on failure.
    """
    import subprocess
    import tempfile

    if stage not in ("vertex", "fragment"):
        raise ValueError(stage)
    suffix = ".vert" if stage == "vertex" else ".frag"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"shader{suffix}"
        out = Path(tmp) / "shader.qsb"
        src.write_text(source)
        proc = subprocess.run([find_qsb(), *targets, "-o", str(out), str(src)],
                              capture_output=True, text=True, timeout=60)
        if proc.returncode != 0 or not out.is_file():
            raise RuntimeError((proc.stderr or proc.stdout).strip() or "qsb failed")
        return out.read_bytes()
