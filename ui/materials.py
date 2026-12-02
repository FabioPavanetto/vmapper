"""3D Texture materials: discovers `render/materials/<name>/` subfolders for the
Properties panel's Material picker, per the reference app's "Applying 3D
textures to shapes" feature (https://help.heavym.net/hc/it/articles/
27332334294674-Applicare-texture-3D-alle-forme).

Each subfolder is one material; its preview thumbnail is whichever file inside
matches `*-preview.*` (falling back to the first image found, so a
differently-named asset pack still shows something rather than nothing).
Rendering: `render.scene_view` bakes `*-albedo` x `*-ao` into one tiled texture
(`material.pbr` effect). Normal/height/metallic maps are not sampled yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from vmapper.render.shader_loader import SHADER_DIR, app_data_dir

# from source: render/materials/; packaged app: ~/Library/Application Support/vmapper/materials/
MATERIALS_DIR = (app_data_dir() or SHADER_DIR.parent) / "materials"
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


@dataclass(frozen=True)
class Material:
    name: str
    path: Path
    preview: Path | None


def _find_preview(folder: Path) -> Path | None:
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS and "preview" in p.stem.lower():
            return p
    for p in sorted(folder.iterdir()):
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS:
            return p
    return None


@lru_cache(maxsize=1)
def discover_materials() -> dict[str, Material]:
    materials: dict[str, Material] = {}
    if not MATERIALS_DIR.is_dir():
        return materials
    for folder in sorted(MATERIALS_DIR.iterdir()):
        if not folder.is_dir():
            continue
        materials[folder.name] = Material(folder.name, folder, _find_preview(folder))
    return materials
