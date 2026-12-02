"""QRhiWidget that renders a whole sequence: every group's shapes with their effect.

Draw order: groups bottom->top; within a group each shape is drawn with the group's
enabled effects stacked (plain/fill first, then border/line/structure/snake on top).
"""
from __future__ import annotations

import logging
import struct
import time
from functools import lru_cache

from PySide6.QtCore import QSize

log = logging.getLogger(__name__)
from PySide6.QtGui import (QColor, QRhiBuffer, QRhiColorAttachment, QRhiDepthStencilClearValue,
                           QRhiGraphicsPipeline, QRhiSampler, QRhiShaderResourceBinding, QRhiShaderStage,
                           QRhiTexture, QRhiTextureRenderTargetDescription,
                           QRhiTextureSubresourceUploadDescription, QRhiTextureUploadDescription,
                           QRhiTextureUploadEntry, QRhiVertexInputAttribute, QRhiVertexInputBinding,
                           QRhiVertexInputLayout, QRhiViewport, QShader)
from PySide6.QtWidgets import QRhiWidget

from vmapper.core.anim import AnimParam, Clock
from vmapper.core.geometry import FLOATS_PER_VERTEX, fan_vertices, grid_vertices
from vmapper.core.model import CategoryState, Group, Project, Sequence
from vmapper.render import shader_loader as sl
from vmapper.render.surface_view import XFORM_BYTES, _canvas_matrix

# category draw priority (lower first)
_PRIORITY = {"media": 0, "generative": 0, "plain": 1, "fill": 2, "structure": 3,
             "line": 4, "border": 5, "snake": 6}

# A shape with no effect category enabled renders nothing: fine once the user has chosen an
# effect, but a brand-new shape would be invisible even on the live output, with no feedback
# at all while positioning it on the physical surface. Fall back to a faint white "mapping
# guide" fill (never persisted, never shown as an enabled checkbox in the effects panel) so
# the silhouette stays visible until a real effect is assigned.
_GUIDE_STATE = CategoryState(enabled=True, effect="plain.normal",
                             params={"plain.normal": {"plainColor": AnimParam(value=(1.0, 1.0, 1.0, 0.25))}})


@lru_cache(maxsize=1)
def _vertex_shader() -> QShader:
    return QShader.fromSerialized(sl.bake(sl.vertex_source(), "vertex"))


@lru_cache(maxsize=64)
def _fragment_shader(effect_id: str) -> QShader:
    effects = _effects()
    return QShader.fromSerialized(sl.bake(sl.build_fragment_source(effects[effect_id]), "fragment"))


@lru_cache(maxsize=1)
def _warp_vertex_shader() -> QShader:
    return QShader.fromSerialized(sl.bake((sl.SHADER_DIR / "warp.vert").read_text(), "vertex"))


@lru_cache(maxsize=1)
def _warp_fragment_shader() -> QShader:
    return QShader.fromSerialized(sl.bake((sl.SHADER_DIR / "warp.frag").read_text(), "fragment"))


@lru_cache(maxsize=1)
def _fullscreen_vertex_shader() -> QShader:
    return QShader.fromSerialized(sl.bake((sl.SHADER_DIR / "fullscreen.vert").read_text(), "vertex"))


def _fullscreen_quad() -> list[float]:
    """Two triangles covering the whole target: [clipX, clipY, u, v] * 6.

    uv.y=0 at clip y=+1 (top), matching `warp.vert`'s dest/uv relationship, so an
    offscreen texture written by the normal scene pass reads back without a flip.
    """
    corners = [(-1.0, -1.0, 0.0, 1.0), (1.0, -1.0, 1.0, 1.0),
              (1.0, 1.0, 1.0, 0.0), (-1.0, 1.0, 0.0, 0.0)]
    out: list[float] = []
    for i in (0, 1, 2, 0, 2, 3):
        out.extend(corners[i])
    return out


def _warp_mesh(warp) -> list[float]:
    """Triangulated warp grid as flat floats [destX, destY, u, v] * 6 per cell."""
    out: list[float] = []
    for r in range(warp.rows):
        for c in range(warp.cols):
            d00, s00 = warp.dest(r, c), warp.source(r, c)
            d10, s10 = warp.dest(r, c + 1), warp.source(r, c + 1)
            d01, s01 = warp.dest(r + 1, c), warp.source(r + 1, c)
            d11, s11 = warp.dest(r + 1, c + 1), warp.source(r + 1, c + 1)
            for d, s in ((d00, s00), (d10, s10), (d11, s11),
                         (d00, s00), (d11, s11), (d01, s01)):
                out.extend((d[0], d[1], s[0], s[1]))
    return out


def _shader_dirs() -> tuple:
    """Every directory that can hold a user- or app-supplied ISF shader: bundled
    generators/filters plus their `user_effects/` counterparts (imported via the
    single "Shaders" library/panel -- see `shaders_browser_dialog.py`)."""
    base, user = sl.SHADER_DIR, sl.USER_EFFECTS_DIR
    return (base / "generative", user / "generative",
           base / "filters", user / "filters")


def _discover_isf(dirs: tuple, category: str) -> dict[str, sl.Effect]:
    """Load every `*.fs` ISF file found across `dirs` (missing dirs skipped),
    under `<category>.<stem>` ids -- both generators and real post-processing
    filters alike: either kind can be applied at Shape level (`_effects()`) or
    Master level (`_master_effects()`), chosen explicitly by the user from one
    unified catalog rather than being restricted by directory or by whether the
    file happens to declare an "inputImage" input."""
    from pathlib import Path

    from vmapper.render import isf
    effects: dict[str, sl.Effect] = {}
    for d in dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.fs")):
            try:
                e = isf.load_isf_file(p, category=category)
            except isf.ISFError:
                continue
            effects.setdefault(e.id, e)
    return effects


@lru_cache(maxsize=1)
def _effects() -> dict[str, sl.Effect]:
    """Per-shape effect pool: the built-in category effects plus every ISF
    shader (generator or filter) under `generative.<stem>` ids. A filter chosen
    for a shape is rendered via the "shape filter" branch in `render()` (it
    samples that shape's OWN other content through a per-shape scratch pass,
    `_render_shape_scratch()`), not the raw scene -- unlike `media.texture`,
    which is also `sampler=True` but just means "show the assigned media_id"."""
    effects = sl.discover()
    effects.update(_discover_isf(_shader_dirs(), "generative"))
    return effects


@lru_cache(maxsize=1)
def _master_effects() -> dict[str, sl.Effect]:
    """Master Shaders: every ISF shader (generator or filter), under
    `master.<stem>` ids, applied full-frame after all sequences are composited,
    independent of which one is playing. A generator picked here simply paints
    the whole output from scratch (same effect as at Shape level, just scaled to
    the full frame); a filter samples the already-composited frame."""
    return _discover_isf(_shader_dirs(), "master")


class SceneView(QRhiWidget):
    def __init__(self, project: Project, sequence_id: str | None = None, animate: bool = True,
                 fixed_time: float | None = None, show=None, media=None, warp: bool = False,
                 clip_to_scene: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.project = project
        self.sequence_id = sequence_id or next(iter(project.sequences))
        self._animate = animate
        self._fixed_time = fixed_time
        self._show = show            # optional vmapper.core.playback.Show (live playback)
        self._media = media          # optional vmapper.core.media.MediaLibrary
        self._warp = warp            # apply project.warp through an offscreen pass
        self._clip_to_scene = clip_to_scene   # output: show only the inside of the scene rectangle
        self._t0 = time.monotonic()
        self._res: dict = {}
        self._pipelines: dict[str, object] = {}
        self._scratch_pipelines: dict[str, object] = {}  # per-shape filter prepass (own canonical rpd)
        self._textures: dict[str, tuple] = {}   # media_id -> (QRhiTexture, size, signature)
        self._mat_textures: dict[str, object] = {}   # material name -> QRhiTexture (albedo*AO)
        self._zoom = 1.0
        self._view_center = (0.5, 0.5)   # canvas point shown at the middle of the widget
        self._post_active = False    # warp or an enabled Master Shader needs an offscreen pass

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self.update()

    def set_view(self, zoom: float, center: tuple[float, float]) -> None:
        self._zoom = zoom
        self._view_center = (float(center[0]), float(center[1]))
        self.update()

    def set_warp_enabled(self, on: bool) -> None:
        self._warp = on
        self._pipelines = {}         # scene pipelines rebuild against the new target
        self._res.pop("offscreen_sceneA", None)
        self._res.pop("offscreen_sceneB", None)
        self.update()

    def set_media(self, media) -> None:
        self._media = media

    def set_background(self, provider) -> None:
        """Editor only: `provider()` -> None or (key, (w, h, rgba bytes)) -- the
        background picture, drawn UNDER every sequence inside the scene rectangle
        (`key` changes when the picture does, so it's only re-uploaded then)."""
        self._bg_provider = provider
        self.update()

    def _background_draws(self, batch, frame, scratch: bool = False) -> list:
        """Draws for the background picture (see `set_background`), laid out like
        `project.bg_image` inside the scene rectangle and following its deformation."""
        provider = getattr(self, "_bg_provider", None)
        bg = self.project.bg_image
        if provider is None or not bg.visible or not bg.has_content:
            return []
        got = provider()
        if got is None:
            return []
        key, (iw, ih, _data) = got
        self._bg_current = got
        built = (self._scratch_pipeline_for if scratch else self._pipeline_for)("media.texture")
        if built is None:
            return []
        state, shape = _background_layer(self.project, iw, ih)
        if shape is None:
            return []
        clock, aspect, mvp_bytes, t, size = frame
        ctx = (0.5, 0.5, aspect, 0.0, 0.0, 0.0, 0.0, mvp_bytes, clock, 1.0, t, size)
        return self._draw_entries_for(self.rhi(), batch, shape, state, _effects()["media.texture"],
                                      built[0], ctx)

    def set_sequence(self, sid: str) -> None:
        self.sequence_id = sid
        self.update()

    def set_show(self, show) -> None:
        self._show = show
        self.update()

    def _render_layers(self):
        """(sequence_id, opacity) list to draw this frame."""
        if self._show is not None:
            return [(l.sequence_id, l.opacity) for l in self._show.layers()]
        return [(self.sequence_id, 1.0)]

    # ---- QRhiWidget -----------------------------------------------------
    def initialize(self, cb) -> None:
        if self._res.get("rhi") is not self.rhi():
            self._res = {"rhi": self.rhi()}
            self._pipelines = {}
            self._scratch_pipelines = {}
        rhi = self.rhi()
        r = self._res
        if "xbuf" not in r:
            r["xbuf"] = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, XFORM_BYTES)
            r["xbuf"].create()
        if "sampler" not in r:
            s = rhi.newSampler(QRhiSampler.Linear, QRhiSampler.Linear, QRhiSampler.None_,
                               QRhiSampler.ClampToEdge, QRhiSampler.ClampToEdge)
            s.create()
            r["sampler"] = s
            r["dummy_tex"] = _solid_texture(rhi)
            r["dummy_uploaded"] = False

    def _pipeline_for(self, effect_id: str):
        """Return the cached pipeline tuple, or None if the effect failed to build.

        Failures (e.g. shader compile error, no disk space for qsb) are cached as
        None so a broken effect is skipped instead of retried every frame.
        """
        if effect_id in self._pipelines:
            return self._pipelines[effect_id]
        try:
            result = self._build_pipeline(effect_id)
        except Exception as exc:
            log.warning("effect %s unavailable: %s", effect_id, exc)
            self._pipelines[effect_id] = None
            return None
        self._pipelines[effect_id] = result
        return result

    def _scratch_pipeline_for(self, effect_id: str):
        """Like `_pipeline_for()` but built against `_canonical_scratch_rpd()`
        instead of the main scene target, for rendering a filtered shape's base
        content into its `_shape_scratch()` -- see `_render_shape_scratch()`."""
        if effect_id in self._scratch_pipelines:
            return self._scratch_pipelines[effect_id]
        try:
            result = self._build_pipeline(effect_id, rpd=self._canonical_scratch_rpd())
        except Exception as exc:
            log.warning("effect %s unavailable (scratch): %s", effect_id, exc)
            self._scratch_pipelines[effect_id] = None
            return None
        self._scratch_pipelines[effect_id] = result
        return result

    def _build_pipeline(self, effect_id: str, rpd=None):
        rhi, r = self.rhi(), self._res
        effect = _effects()[effect_id]
        frag = _fragment_shader(effect_id)          # may raise (compile / disk) -> caught by caller
        pbuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, effect.block_size)
        pbuf.create()
        bindings = [
            QRhiShaderResourceBinding.uniformBuffer(0, QRhiShaderResourceBinding.VertexStage, r["xbuf"]),
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pbuf),
        ]
        if effect.sampler:
            bindings.append(QRhiShaderResourceBinding.sampledTexture(
                2, QRhiShaderResourceBinding.FragmentStage, r["dummy_tex"], r["sampler"]))
        srb = rhi.newShaderResourceBindings()
        srb.setBindings(bindings)
        srb.create()
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(FLOATS_PER_VERTEX * 4)])
        layout.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float2, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float2, 8),
            QRhiVertexInputAttribute(0, 2, QRhiVertexInputAttribute.Float4, 16),
        ])
        ps = rhi.newGraphicsPipeline()
        ps.setTopology(QRhiGraphicsPipeline.Triangles)
        ps.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, _vertex_shader()),
            QRhiShaderStage(QRhiShaderStage.Fragment, frag),
        ])
        ps.setVertexInputLayout(layout)
        ps.setShaderResourceBindings(srb)
        ps.setRenderPassDescriptor(rpd or self._scene_rpd())
        blend = QRhiGraphicsPipeline.TargetBlend()
        blend.enable = True
        blend.srcColor = QRhiGraphicsPipeline.SrcAlpha
        blend.dstColor = QRhiGraphicsPipeline.OneMinusSrcAlpha
        blend.srcAlpha = QRhiGraphicsPipeline.One
        blend.dstAlpha = QRhiGraphicsPipeline.OneMinusSrcAlpha
        ps.setTargetBlends([blend])
        if not ps.create():
            raise RuntimeError("graphics pipeline creation failed")
        return (ps, srb, pbuf, effect)

    # ---- offscreen targets (post-processing: warp and/or Master Shaders) --------
    def _offscreen(self, key: str = "sceneA", shared_rpd=None):
        """Create/return (texture, renderTarget, rpd) for a named offscreen slot,
        matching the widget size. "sceneA"/"sceneB" ping-pong a chain of Master
        Shader passes; whichever is current also feeds the warp pass (or, with no
        warp configured, is blitted through an identity "warp" mesh).

        `shared_rpd`, when given, is used instead of a freshly-derived one: lets
        many same-format offscreen targets (the per-shape filter scratch textures,
        one per filtered shape -- see `_shape_scratch()`) share one render-pass
        descriptor so pipelines built against it stay valid across all of them,
        instead of needing a separate pipeline per target instance."""
        rhi = self.rhi()
        size = self.renderTarget().pixelSize()
        slot = f"offscreen_{key}"
        off = self._res.get(slot)
        if off is not None and off[3] == (size.width(), size.height()):
            return off
        if off is not None:
            off[0].destroy()
            off[1].destroy()
            if shared_rpd is None:
                off[2].destroy()
        tex = rhi.newTexture(QRhiTexture.RGBA8, size, 1, QRhiTexture.RenderTarget)
        tex.create()
        rt = rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(QRhiColorAttachment(tex)))
        rpd = shared_rpd or rt.newCompatibleRenderPassDescriptor()
        rt.setRenderPassDescriptor(rpd)
        rt.create()
        off = (tex, rt, rpd, (size.width(), size.height()))
        self._res[slot] = off
        return off

    def _canonical_scratch_rpd(self):
        """One render-pass descriptor shared by every per-shape filter scratch
        target (`_shape_scratch()`), all identical RGBA8/1-sample offscreen
        textures -- so a single scratch-pipeline cache (`_scratch_pipeline_for`)
        works for all of them instead of needing one pipeline per shape."""
        owner = self._res.get("scratch_rpd_owner")
        if owner is not None:
            return owner[2]
        rhi = self.rhi()
        tex = rhi.newTexture(QRhiTexture.RGBA8, QSize(4, 4), 1, QRhiTexture.RenderTarget)
        tex.create()
        rt = rhi.newTextureRenderTarget(QRhiTextureRenderTargetDescription(QRhiColorAttachment(tex)))
        rpd = rt.newCompatibleRenderPassDescriptor()
        rt.setRenderPassDescriptor(rpd)
        rt.create()
        self._res["scratch_rpd_owner"] = (tex, rt, rpd)
        return rpd

    def _shape_scratch(self, shape_id: str):
        """Offscreen target holding one filtered shape's own base content (its
        other active categories, rendered there instead of the main scene target)
        for its filter effect to sample as `source` -- see `_render_shape_scratch()`
        and the "shape filter" branch in `render()`. Persistent & keyed by shape
        id so multiple filtered shapes in one frame don't clobber each other."""
        return self._offscreen(f"shape_scratch_{shape_id}", shared_rpd=self._canonical_scratch_rpd())

    def _scene_rpd(self):
        if self._post_active:
            return self._offscreen("sceneA")[2]
        return self.renderTarget().renderPassDescriptor()

    def _scene_target(self):
        if self._post_active:
            return self._offscreen("sceneA")[1]
        return self.renderTarget()

    def _warp_pipeline(self):
        """Pipeline only -- no texture is bound here. `_warp_pass()` builds a fresh
        QRhiShaderResourceBindings every frame bound to whatever the actual source
        texture is (same "layout-compatible srb swapped at draw time" pattern the
        per-shape draws already use), so a resize recreating an offscreen texture
        (which happens routinely: `showFullScreen()` commonly paints once at a
        smaller pre-fullscreen geometry first) can never leave this pipeline
        sampling a freed texture -- the bug a once-built, texture-bound srb had."""
        rhi, r = self.rhi(), self._res
        if "warp_ps" in r:
            return r["warp_ps"]
        wp = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, WARP_PARAMS_BYTES)
        wp.create()
        srb = rhi.newShaderResourceBindings()   # creation-time-only, to let the pipeline build
        srb.setBindings([
            QRhiShaderResourceBinding.sampledTexture(0, QRhiShaderResourceBinding.FragmentStage,
                                                     r["dummy_tex"], r["sampler"]),
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, wp),
        ])
        srb.create()
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(4 * 4)])      # dest.xy, uv.xy
        layout.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float2, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float2, 8),
        ])
        ps = rhi.newGraphicsPipeline()
        ps.setTopology(QRhiGraphicsPipeline.Triangles)
        ps.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, _warp_vertex_shader()),
            QRhiShaderStage(QRhiShaderStage.Fragment, _warp_fragment_shader()),
        ])
        ps.setVertexInputLayout(layout)
        ps.setShaderResourceBindings(srb)
        ps.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        ps.create()
        r["warp_ps"] = (ps, wp)
        return r["warp_ps"]

    # ---- Master Shaders (full-frame post-processing, independent of sequence) ---
    def _master_pipeline_for(self, effect_id: str):
        if effect_id in self._pipelines:
            return self._pipelines[effect_id]
        try:
            result = self._build_master_pipeline(effect_id)
        except Exception as exc:
            log.warning("master shader %s unavailable: %s", effect_id, exc)
            self._pipelines[effect_id] = None
            return None
        self._pipelines[effect_id] = result
        return result

    def _build_master_pipeline(self, effect_id: str):
        rhi, r = self.rhi(), self._res
        effect = _master_effects()[effect_id]
        frag = QShader.fromSerialized(sl.bake(sl.build_fragment_source(effect), "fragment"))
        pbuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, effect.block_size)
        pbuf.create()
        bindings = [QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pbuf)]
        if effect.sampler:
            bindings.append(QRhiShaderResourceBinding.sampledTexture(
                2, QRhiShaderResourceBinding.FragmentStage, r["dummy_tex"], r["sampler"]))
        srb = rhi.newShaderResourceBindings()
        srb.setBindings(bindings)
        srb.create()
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(4 * 4)])      # position.xy, uv.xy
        layout.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float2, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float2, 8),
        ])
        ps = rhi.newGraphicsPipeline()
        ps.setTopology(QRhiGraphicsPipeline.Triangles)
        ps.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, _fullscreen_vertex_shader()),
            QRhiShaderStage(QRhiShaderStage.Fragment, frag),
        ])
        ps.setVertexInputLayout(layout)
        ps.setShaderResourceBindings(srb)
        ps.setRenderPassDescriptor(self._offscreen("sceneA")[2])
        if not ps.create():
            raise RuntimeError("master shader pipeline creation failed")
        return (ps, effect)

    def render(self, cb) -> None:
        rhi = self.rhi()
        size = self.renderTarget().pixelSize()
        cw, ch = self.project.canvas
        canvas_aspect = cw / max(ch, 1)
        aspect = canvas_aspect   # rotation correction uses the canvas aspect, not the widget's
        t = self._fixed_time if self._fixed_time is not None else time.monotonic() - self._t0
        clock = Clock(seconds=t, beats=t * self.project.bpm / 60.0)
        # letterbox the canvas inside the widget so GPU render matches the editor overlay
        mvp = rhi.clipSpaceCorrMatrix() * _canvas_matrix(size.width(), size.height(), canvas_aspect, self._zoom,
                                                         self._view_center)
        mvp_bytes = struct.pack("<16f", *mvp.data())
        master = _clamp01(self.project.master_opacity)
        if (self._show is not None and self._show.play_state == "Paused"
                and self.project.timeline_pause_opacity is not None):
            master = _clamp01(self.project.timeline_pause_opacity)   # Timeline settings: paused override

        master_chain = [slot for slot in self.project.master_shaders if slot.enabled]
        post_active = self._warp or bool(master_chain) or self._clip_active()
        if post_active != self._post_active:
            self._pipelines = {}     # per-shape pipelines were built against the old target's rpd
        self._post_active = post_active

        batch = rhi.nextResourceUpdateBatch()
        if not self._res.get("dummy_uploaded"):
            batch.uploadTexture(self._res["dummy_tex"],
                                _texture_upload(self._res["dummy_tex"], 2, 2, b"\xff" * 16))
            self._res["dummy_uploaded"] = True
        frame = (clock, aspect, mvp_bytes, t, size)
        tr = self._show.transition_state() if self._show is not None else None
        tr_built = self._transition_pipeline_for(tr[3]) if tr is not None and tr[3] != "none" else None
        scene_target = self._scene_target()
        if tr_built is not None:
            # real transition: render the outgoing and incoming sequences into their own
            # textures, then blend them with the transition shader into the scene target
            from_sid, to_sid, progress, _tid = tr
            scratch_rpd = self._canonical_scratch_rpd()
            sides = []
            for key, sid in (("trFrom", from_sid), ("trTo", to_sid)):
                draws = self._background_draws(batch, frame, scratch=True)
                draws += self._collect_draws(cb, batch, sid, master, frame, scratch=True) if sid else []
                sides.append((self._offscreen(key, shared_rpd=scratch_rpd), draws))
            for i, ((tex, rt, _rpd, _sz), draws) in enumerate(sides):
                self._run_draws(cb, rt, draws, size, batch if i == 0 else None)
            to_seq = self.project.sequences.get(to_sid)
            stored = to_seq.transition_params.get(_tid) if to_seq is not None else None
            self._transition_pass(cb, scene_target, size, tr_built, sides[0][0][0], sides[1][0][0],
                                  progress, t, _tid, stored)
        else:
            draws = self._background_draws(batch, frame)   # (ps, srb, vbuf, count); bg first = underneath
            for layer_sid, layer_op in self._render_layers():
                draws.extend(self._collect_draws(cb, batch, layer_sid, master * layer_op, frame))
            self._run_draws(cb, scene_target, draws, size, batch)

        if post_active:
            current_key = "sceneA"
            for i, slot in enumerate(master_chain):
                built = self._master_pipeline_for(slot.effect_id)
                if built is None:
                    continue
                next_key = "sceneB" if current_key == "sceneA" else "sceneA"
                self._master_pass(cb, size, slot, built, current_key, next_key, t)
                current_key = next_key
            self._warp_pass(cb, size, self._offscreen(current_key)[0])

        # release this frame's transient buffers after submit
        for b in self._res.pop("frame_bufs", []):
            b.destroy()
        if self._animate:
            self.update()

    def _collect_draws(self, cb, batch, seq_id, layer_master, frame, scratch: bool = False) -> list:
        """Draw tuples for every visible shape of one sequence. `scratch` builds them
        against the offscreen scratch render-pass (used when the sequence is rendered
        into its own texture for a transition) instead of the scene target."""
        clock, aspect, mvp_bytes, t, size = frame
        rhi = self.rhi()
        pipe = self._scratch_pipeline_for if scratch else self._pipeline_for
        draws: list = []
        seq: Sequence = self.project.sequences.get(seq_id)
        if seq is None:
            return draws
        for group in seq.groups:
            if not group.visible:
                continue
            g_op = _clamp01(group.opacity.evaluate(clock)) * layer_master
            for sid in group.shape_ids:
                shape = self.project.maps[seq.map_id].shapes.get(sid)
                if shape is None or not shape.visible:
                    continue
                active = _active_effects(shape)
                mat_tex = (self._material_texture(shape.material_name, batch)
                           if shape.material_name else None)
                if not active and not shape.mask and mat_tex is None:
                    active = [("plain", _GUIDE_STATE)]
                cx, cy = shape.effective_center()
                rx, ry, rz, persp = _rotation_params(shape, clock)
                ctx = (cx, cy, aspect, persp, rx, ry, rz, mvp_bytes, clock, g_op, t, size)

                # A chosen shader with an "inputImage" input (a real post-processing
                # filter, picked for this one shape via the Shaders panel) needs to
                # sample the shape's OWN other content, not the raw scene -- unlike
                # `media.texture` (also sampler=True, but that just means "show the
                # assigned media_id", not "filter whatever's already drawn here").
                base_active, filt_cat, filt_state, filt_effect = [], None, None, None
                for cat, state in active:
                    eff = _effects().get(state.effect)
                    if eff is None:
                        continue
                    if eff.sampler and state.effect != "media.texture":
                        filt_cat, filt_state, filt_effect = cat, state, eff
                    else:
                        base_active.append((cat, state, eff))

                if mat_tex is not None:
                    built = pipe("material.pbr")
                    if built is not None:
                        draws.extend(self._draw_entries_for(
                            rhi, batch, shape, _material_state(shape), _effects()["material.pbr"],
                            built[0], ctx, source_tex=mat_tex))

                for cat, state, effect in base_active:
                    built = pipe(state.effect)
                    if built is None:
                        continue
                    ps = built[0]
                    draws.extend(self._draw_entries_for(rhi, batch, shape, state, effect, ps, ctx))

                if filt_state is not None:
                    built = pipe(filt_state.effect)
                    if built is not None:
                        ps = built[0]
                        scratch_tex = self._render_shape_scratch(cb, shape, base_active, ctx)
                        draws.extend(self._draw_entries_for(rhi, batch, shape, filt_state, filt_effect,
                                                            ps, ctx, source_tex=scratch_tex))

        return draws

    def _run_draws(self, cb, target, draws, size, batch) -> None:
        cb.beginPass(target, QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
        for ps, sb, vbuf, count in draws:
            cb.setGraphicsPipeline(ps)
            cb.setShaderResources(sb)
            cb.setVertexInput(0, [(vbuf, 0)])
            cb.draw(count)
        cb.endPass()

    # ---- sequence transitions ----------------------------------------------------
    def _transition_pipeline_for(self, tid: str):
        key = ("transition", tid)
        if key in self._pipelines:
            return self._pipelines[key]
        try:
            result = self._build_transition_pipeline(tid)
        except Exception as exc:
            log.warning("transition %s unavailable: %s", tid, exc)
            result = None
        self._pipelines[key] = result
        return result

    def _build_transition_pipeline(self, tid: str):
        from vmapper.render import transitions
        rhi, r = self.rhi(), self._res
        frag = QShader.fromSerialized(transitions.baked_fragment(transitions.normalize_id(tid)))
        pbuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, transitions.PARAMS_BLOCK_SIZE)
        pbuf.create()
        srb = rhi.newShaderResourceBindings()       # creation-time layout only
        srb.setBindings([
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pbuf),
            QRhiShaderResourceBinding.sampledTexture(2, QRhiShaderResourceBinding.FragmentStage,
                                                     r["dummy_tex"], r["sampler"]),
            QRhiShaderResourceBinding.sampledTexture(3, QRhiShaderResourceBinding.FragmentStage,
                                                     r["dummy_tex"], r["sampler"]),
        ])
        srb.create()
        layout = QRhiVertexInputLayout()
        layout.setBindings([QRhiVertexInputBinding(4 * 4)])      # position.xy, uv.xy
        layout.setAttributes([
            QRhiVertexInputAttribute(0, 0, QRhiVertexInputAttribute.Float2, 0),
            QRhiVertexInputAttribute(0, 1, QRhiVertexInputAttribute.Float2, 8),
        ])
        ps = rhi.newGraphicsPipeline()
        ps.setTopology(QRhiGraphicsPipeline.Triangles)
        ps.setShaderStages([
            QRhiShaderStage(QRhiShaderStage.Vertex, _fullscreen_vertex_shader()),
            QRhiShaderStage(QRhiShaderStage.Fragment, frag),
        ])
        ps.setVertexInputLayout(layout)
        ps.setShaderResourceBindings(srb)
        ps.setRenderPassDescriptor(self._scene_rpd())
        if not ps.create():
            raise RuntimeError("transition pipeline creation failed")
        r.setdefault("pipeline_srbs", []).append((srb, pbuf))   # keep the layout objects alive
        return ps

    def _transition_pass(self, cb, target, size, ps, from_tex, to_tex, progress: float, t: float,
                         tid: str = "fade", params: dict | None = None) -> None:
        from vmapper.render import transitions
        rhi = self.rhi()
        quad = _fullscreen_quad()
        vbuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(quad) * 4)
        vbuf.create()
        pbuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, transitions.PARAMS_BLOCK_SIZE)
        pbuf.create()
        batch = rhi.nextResourceUpdateBatch()
        batch.uploadStaticBuffer(vbuf, struct.pack(f"<{len(quad)}f", *quad))
        ratio = size.width() / max(size.height(), 1)
        batch.updateDynamicBuffer(pbuf, 0, transitions.PARAMS_BLOCK_SIZE,
                                  transitions.pack_params(tid, _clamp01(progress), ratio, t, params))
        sb = rhi.newShaderResourceBindings()
        sb.setBindings([
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pbuf),
            QRhiShaderResourceBinding.sampledTexture(2, QRhiShaderResourceBinding.FragmentStage,
                                                     from_tex, self._res["sampler"]),
            QRhiShaderResourceBinding.sampledTexture(3, QRhiShaderResourceBinding.FragmentStage,
                                                     to_tex, self._res["sampler"]),
        ])
        sb.create()
        self._res.setdefault("frame_bufs", []).extend([vbuf, pbuf, sb])
        cb.beginPass(target, QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
        cb.setGraphicsPipeline(ps)
        cb.setShaderResources(sb)
        cb.setVertexInput(0, [(vbuf, 0)])
        cb.draw(len(quad) // 4)
        cb.endPass()

    def _draw_entries_for(self, rhi, batch, shape, state, effect, ps, ctx, source_tex=None):
        """Build (ps, sb, vbuf, count) draw tuples for every "Duplications"
        instance of `state`'s effect on `shape`. `source_tex`, when given,
        overrides the sampler binding (a per-shape filter sampling its scratch
        content instead of `state.media_id`) -- see the "shape filter" branch in
        `render()` and `_render_shape_scratch()`."""
        cx, cy, aspect, persp, rx, ry, rz, mvp_bytes, clock, g_op, t, size = ctx
        values = _effect_values(effect, state, clock, g_op)
        values["time"] = t
        values["resolution"] = (float(size.width()), float(size.height()))
        xform = (mvp_bytes + struct.pack("<4f", cx, cy, aspect, persp)
                + struct.pack("<4f", rx, ry, rz, 0.0))
        instances = max(1, int(getattr(state, "instances", 1)))
        inner_offset = float(getattr(state, "inner_offset", 1.0))
        entries = []
        for inst in range(instances):
            factor = (1.0 if instances == 1 else
                     1.0 - (inst / instances) * (1.0 - inner_offset))
            verts = _shape_vertices(shape, (cx, cy), factor)
            if not verts:
                continue
            vbuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(verts) * 4)
            vbuf.create()
            batch.uploadStaticBuffer(vbuf, struct.pack(f"<{len(verts)}f", *verts))
            self._res.setdefault("frame_bufs", []).append(vbuf)
            # per-draw uniform buffers (shared ones would be overwritten within a frame)
            pb = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, effect.block_size)
            pb.create()
            xb = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, XFORM_BYTES)
            xb.create()
            batch.updateDynamicBuffer(pb, 0, effect.block_size, effect.pack(values))
            batch.updateDynamicBuffer(xb, 0, XFORM_BYTES, xform)
            sb_bindings = [
                QRhiShaderResourceBinding.uniformBuffer(0, QRhiShaderResourceBinding.VertexStage, xb),
                QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pb),
            ]
            if effect.sampler:
                tex = source_tex if source_tex is not None else self._texture_for(state.media_id, batch)
                sb_bindings.append(QRhiShaderResourceBinding.sampledTexture(
                    2, QRhiShaderResourceBinding.FragmentStage, tex, self._res["sampler"]))
            sb = rhi.newShaderResourceBindings()
            sb.setBindings(sb_bindings)
            sb.create()
            self._res["frame_bufs"] += [pb, xb, sb]
            entries.append((ps, sb, vbuf, len(verts) // FLOATS_PER_VERTEX))
        return entries

    def _render_shape_scratch(self, cb, shape, base_active, ctx):
        """Render `shape`'s own non-filter content (`base_active`: its OTHER
        active categories, already resolved to (cat, state, effect) triples) into
        its persistent per-shape scratch target instead of the main scene target,
        for a chosen filter effect to then sample as `source` -- see the "shape
        filter" branch in `render()`. Cleared to transparent so a shape with
        nothing else active just filters blank content, rather than crashing or
        sampling stale data."""
        rhi = self.rhi()
        tex, rt, _rpd, size = self._shape_scratch(shape.id)
        batch = rhi.nextResourceUpdateBatch()
        entries = []
        for cat, state, effect in base_active:
            built = self._scratch_pipeline_for(state.effect)
            if built is None:
                continue
            entries.extend(self._draw_entries_for(rhi, batch, shape, state, effect, built[0], ctx))
        cb.beginPass(rt, QColor(0, 0, 0, 0), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setViewport(QRhiViewport(0, 0, size[0], size[1]))
        for ps, sb, vbuf, count in entries:
            cb.setGraphicsPipeline(ps)
            cb.setShaderResources(sb)
            cb.setVertexInput(0, [(vbuf, 0)])
            cb.draw(count)
        cb.endPass()
        return tex

    def _master_pass(self, cb, size, slot, built, source_key: str, dest_key: str, t: float) -> None:
        """One Master Shader full-frame pass: `source_key`'s texture -> `dest_key`'s target."""
        rhi = self.rhi()
        ps, effect = built
        dest_tex, dest_rt, dest_rpd, _sz = self._offscreen(dest_key)
        source_tex = self._offscreen(source_key)[0]
        quad = _fullscreen_quad()
        vbuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(quad) * 4)
        vbuf.create()
        pbuf = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, effect.block_size)
        pbuf.create()
        batch = rhi.nextResourceUpdateBatch()
        batch.uploadStaticBuffer(vbuf, struct.pack(f"<{len(quad)}f", *quad))
        values = dict(slot.params)
        values["time"] = t
        values["resolution"] = (float(size.width()), float(size.height()))
        batch.updateDynamicBuffer(pbuf, 0, effect.block_size, effect.pack(values))
        bindings = [QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, pbuf)]
        if effect.sampler:
            bindings.append(QRhiShaderResourceBinding.sampledTexture(
                2, QRhiShaderResourceBinding.FragmentStage, source_tex, self._res["sampler"]))
        sb = rhi.newShaderResourceBindings()
        sb.setBindings(bindings)
        sb.create()
        self._res.setdefault("frame_bufs", []).extend([vbuf, pbuf, sb])
        cb.beginPass(dest_rt, QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
        cb.setGraphicsPipeline(ps)
        cb.setShaderResources(sb)
        cb.setVertexInput(0, [(vbuf, 0)])
        cb.draw(len(quad) // 4)
        cb.endPass()

    def _clip_active(self) -> bool:
        rect = self.project.scene_rect
        # clip_to_scene="always" (export) ignores the toolbar's clip toggle
        on = self._clip_to_scene == "always" or (self._clip_to_scene and rect.clip_output)
        return bool(on) and len(rect.corners) == 4

    def _clip_block(self, size) -> bytes:
        """quadA, quadB, clipOn for warp.frag: the scene rectangle's corners in the
        scene texture's uv space (same letterbox / zoom / pan as the scene pass)."""
        if not self._clip_active():
            return struct.pack("<12f", *([0.0] * 12))
        cw, ch = self.project.canvas
        canvas_aspect = cw / max(ch, 1)
        w, h = max(size.width(), 1), max(size.height(), 1)
        sx = sy = 1.0
        if w / h > canvas_aspect:
            sx = canvas_aspect / (w / h)
        else:
            sy = (w / h) / canvas_aspect
        sx *= self._zoom
        sy *= self._zoom
        vcx, vcy = self._view_center
        uv = [(0.5 + sx * (x - vcx), 0.5 + sy * (y - vcy)) for x, y in self.project.scene_rect.corners]
        return struct.pack("<12f", *uv[0], *uv[1], *uv[2], *uv[3], 1.0, 0.0, 0.0, 0.0)

    def _warp_pass(self, cb, size, source_tex=None) -> None:
        """Final post-processing pass, writing to the real render target: applies
        `project.warp` if enabled, or otherwise just an identity full-frame blit of
        `source_tex` (reached when Master Shaders ran but no warp is configured)."""
        rhi = self.rhi()
        if source_tex is None:
            source_tex = self._offscreen("sceneA")[0]
        if self._warp:
            warp = self.project.warp
            verts = _warp_mesh(warp)
            se, gamma = warp.soft_edge, warp.soft_gamma
        else:
            # warp.vert expects "dest" in 0..1 (it does its own y-flip to clip space),
            # not _fullscreen_quad()'s clip-space corners -- an identity 0..1 quad.
            verts = [0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0,
                    0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 0.0, 1.0, 0.0, 1.0]
            se, gamma = (0.0, 0.0, 0.0, 0.0), 1.0
        vbuf = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(verts) * 4)
        vbuf.create()
        ps, wp = self._warp_pipeline()
        batch = rhi.nextResourceUpdateBatch()
        batch.uploadStaticBuffer(vbuf, struct.pack(f"<{len(verts)}f", *verts))
        batch.updateDynamicBuffer(wp, 0, WARP_PARAMS_BYTES, struct.pack("<4f", se[0], se[1], se[2], se[3])
                                  + struct.pack("<4f", gamma, 0, 0, 0) + self._clip_block(size))
        srb = rhi.newShaderResourceBindings()   # fresh every frame: never sample a freed texture
        srb.setBindings([
            QRhiShaderResourceBinding.sampledTexture(0, QRhiShaderResourceBinding.FragmentStage,
                                                     source_tex, self._res["sampler"]),
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, wp),
        ])
        srb.create()
        self._res.setdefault("frame_bufs", []).extend([vbuf, srb])
        cb.beginPass(self.renderTarget(), QColor(0, 0, 0, 255), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
        cb.setGraphicsPipeline(ps)
        cb.setShaderResources(srb)
        cb.setVertexInput(0, [(vbuf, 0)])
        cb.draw(len(verts) // 4)
        cb.endPass()

    def _texture_for(self, media_id, batch):
        """Return a QRhiTexture for the media id, uploading the current frame; fallback = white."""
        rhi = self.rhi()
        frame = None
        if media_id == BG_MEDIA_ID:
            return self._background_texture(batch)
        if self._media is not None and media_id is not None:
            src = self._media.get(media_id)
            if src is not None:
                frame = src.frame()
        if frame is None:
            return self._res["dummy_tex"]
        w, h, data = frame
        entry = self._textures.get(media_id)
        if entry is None or entry[1] != (w, h):
            if entry is not None:
                entry[0].destroy()
            tex = rhi.newTexture(QRhiTexture.RGBA8, QSize(w, h), 1)
            tex.create()
            self._textures[media_id] = (tex, (w, h), None)
        tex = self._textures[media_id][0]
        upload = _texture_upload(tex, w, h, data)
        batch.uploadTexture(tex, upload)
        return tex

    def _background_texture(self, batch):
        got = getattr(self, "_bg_current", None)
        if got is None:
            return self._res["dummy_tex"]
        key, (w, h, data) = got
        entry = self._textures.get(BG_MEDIA_ID)
        if entry is None or entry[1] != (w, h):
            if entry is not None:
                entry[0].destroy()
            tex = self.rhi().newTexture(QRhiTexture.RGBA8, QSize(w, h), 1)
            tex.create()
            entry = self._textures[BG_MEDIA_ID] = (tex, (w, h), None)
        if entry[2] != key:                      # only upload a new picture / camera frame
            batch.uploadTexture(entry[0], _texture_upload(entry[0], w, h, data))
            self._textures[BG_MEDIA_ID] = (entry[0], (w, h), key)
        return entry[0]

    def _material_texture(self, name: str, batch):
        """Cached GPU texture for a bundled material: its albedo map multiplied
        by its ambient-occlusion map (when present), downscaled to MATERIAL_TEX_SIZE.
        Returns None if the material or its albedo can't be loaded."""
        if name in self._mat_textures:
            return self._mat_textures[name]
        tex = None
        data = _bake_material_image(name)
        if data is not None:
            tex = self.rhi().newTexture(QRhiTexture.RGBA8, QSize(MATERIAL_TEX_SIZE, MATERIAL_TEX_SIZE), 1)
            tex.create()
            batch.uploadTexture(tex, _texture_upload(tex, MATERIAL_TEX_SIZE, MATERIAL_TEX_SIZE, data))
        self._mat_textures[name] = tex
        return tex

    def releaseResources(self) -> None:
        for tex in self._mat_textures.values():
            if tex is not None:
                tex.destroy()
        self._mat_textures = {}
        for tex, _s, _sig in self._textures.values():
            tex.destroy()
        self._textures = {}
        self._res = {}
        self._pipelines = {}
        self._scratch_pipelines = {}


MATERIAL_TEX_SIZE = 512


@lru_cache(maxsize=32)
def _bake_material_image(name: str) -> bytes | None:
    """RGBA8 bytes (MATERIAL_TEX_SIZE squared) of `<name>-albedo` x `<name>-ao`."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from vmapper.ui.materials import discover_materials
    mat = discover_materials().get(name)
    if mat is None:
        return None

    def load(suffix: str):
        for p in sorted(mat.path.iterdir()):
            if p.stem.lower().endswith(suffix) and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                img = QImage(str(p))
                if not img.isNull():
                    return img.scaled(MATERIAL_TEX_SIZE, MATERIAL_TEX_SIZE,
                                      Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation
                                      ).convertToFormat(QImage.Format.Format_RGBA8888)
        return None
    albedo = load("albedo")
    if albedo is None:
        return None
    ao = load("-ao")
    if ao is not None:
        p = QPainter(albedo)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.drawImage(0, 0, ao)
        p.end()
    return bytes(albedo.constBits())


def _material_state(shape) -> CategoryState:
    """Synthetic (never persisted) category state that draws `shape`'s 3D Texture."""
    metallic = 1.0 if shape.material_finish == "metallic" else 0.0
    vals = {"tiles": 100.0 / max(shape.material_size, 1.0),
            "weight": max(0.0, min(1.0, shape.material_weight / 100.0)),
            "roughness": max(0.0, min(1.0, shape.material_roughness / 100.0)),
            "metallic": metallic}
    return CategoryState(enabled=True, effect="material.pbr",
                         params={"material.pbr": {k: AnimParam(value=v) for k, v in vals.items()}})


WARP_PARAMS_BYTES = 80        # softEdge, gamma, quadA, quadB, clipOn (5 x vec4)


def _solid_texture(rhi):
    """2x2 white texture used when a sampler effect has no assigned media."""
    tex = rhi.newTexture(QRhiTexture.RGBA8, QSize(2, 2), 1)
    tex.create()
    return tex   # uploaded white below via _upload_white once a batch exists


def _texture_upload(tex, w, h, data):
    sub = QRhiTextureSubresourceUploadDescription(data)
    return QRhiTextureUploadDescription(QRhiTextureUploadEntry(0, 0, sub))


def _clamp01(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v


BG_MEDIA_ID = "__editor_background__"
BG_MESH = 12          # rows / cols of the background mesh (perspective through the rectangle)


def _background_layer(project, iw: int, ih: int):
    """(media state, grid Shape) drawing the background picture inside the scene
    rectangle: placed like `bg_image.fit` in the rectangle's own space, the part
    outside it cropped away, mapped onto the (deformed) rectangle quad."""
    from vmapper.core.geometry import background_image_rect, quad_local_size, quad_mapper
    from vmapper.core.model import Shape
    bg = project.bg_image
    rect = project.scene_rect.ensure(project.canvas)
    lw, lh = quad_local_size(rect.corners, project.canvas)
    x, y, w, h = background_image_rect((lw, lh), (iw, ih), bg.fit,
                                       (bg.custom_x, bg.custom_y, bg.custom_w, bg.custom_h))
    x0, y0, x1, y1 = max(x, 0.0), max(y, 0.0), min(x + w, lw), min(y + h, lh)
    if x1 <= x0 or y1 <= y0 or w <= 0 or h <= 0:
        return None, None
    f = quad_mapper(rect.corners)
    n = BG_MESH
    pts = [f((x0 + (x1 - x0) * c / n) / lw, (y0 + (y1 - y0) * r / n) / lh)
           for r in range(n + 1) for c in range(n + 1)]
    shape = Shape("__background__", "background", pts, "grid", grid_rows=n, grid_cols=n)
    crop = ((x0 - x) / w, (y0 - y) / h, (x1 - x0) / w, (y1 - y0) / h)
    state = CategoryState(True, "media.texture", {"media.texture": {
        "cropX": AnimParam(crop[0]), "cropY": AnimParam(crop[1]),
        "cropW": AnimParam(crop[2]), "cropH": AnimParam(crop[3]),
        "tint": AnimParam((1.0, 1.0, 1.0, _clamp01(bg.opacity)))}}, BG_MEDIA_ID)
    return state, shape


def _active_effects(obj):
    """Active (category, state) for an object that has an `.effects` dict (a Shape).

    "rotation" is deliberately excluded: it isn't a colour layer drawn on top of the
    shape like the others, it's a geometry transform applied to every draw of this
    shape (see `_rotation_params` / `render()`), so it never belongs in the draw list.
    """
    out = [(cat, st) for cat, st in obj.effects.items() if cat != "rotation" and st.enabled and st.effect]
    return sorted(out, key=lambda cs: _PRIORITY.get(cs[0], 9))


def _scale_toward(points, center, factor: float):
    """Uniformly scale `points` towards `center` by `factor` (1.0 = unchanged)."""
    cx, cy = center
    return [(cx + (x - cx) * factor, cy + (y - cy) * factor) for x, y in points]


def _shape_vertices(shape, center, factor: float) -> list[float]:
    """Tessellated vertices for one "Duplications" instance of `shape`: its
    points (and, for curved corners, handles) scaled towards `center` by
    `factor` before the usual fan/grid triangulation, so each instance is a
    smaller concentric copy rather than a re-rendered identical shape."""
    if factor == 1.0:
        points, handles = shape.points, shape.handles
    else:
        points = _scale_toward(shape.points, center, factor)
        handles = [[h[0] * factor, h[1] * factor, h[2] * factor, h[3] * factor] for h in shape.handles]
    if shape.kind == "grid":
        return grid_vertices(points, shape.grid_rows, shape.grid_cols, shape.tangent_mode, handles)
    return fan_vertices(points, center, shape.tangent_mode, handles)


def _rotation_params(shape, clock: Clock) -> tuple[float, float, float, float]:
    """(rotX, rotY, rotZ turns, perspective strength) from the shape's Rotation
    category, or all zeros (identity) when it's disabled -- unlike the other
    categories this is read directly rather than going through the pipeline/draws
    machinery, since it feeds the vertex xform of every draw of the shape instead
    of producing its own colour layer."""
    state = shape.effects.get("rotation")
    if state is None or not state.enabled:
        return (0.0, 0.0, 0.0, 0.0)
    effect_id = state.effect or "rotation.normal"
    params = state.params.get(effect_id, {})
    effect = _effects().get(effect_id)
    defaults = {u.name: (u.default[0] if u.default else 0.0) for u in effect.uniforms} if effect else {}

    def val(name: str) -> float:
        # params the Effects panel hasn't touched yet use the descriptor's defaults
        p = params.get(name)
        return float(p.evaluate(clock)) if p is not None else float(defaults.get(name, 0.0))
    return rotation_angles(val, clock.beats)


def rotation_angles(val, beats: float) -> tuple[float, float, float, float]:
    """Rotation effect -> (X, Y, Z turns, perspective). Each axis with "Apply on" set spins
    continuously at `frequency` turns per beat (clockwise, counter-clockwise, or swinging
    back and forth +-90 degrees), starting at its static Angle + `phaseOffset`."""
    import math
    cycle = beats * val("frequency") + val("phaseOffset")
    direction = int(round(val("direction")))
    if direction == 2:
        spin = 0.25 * math.sin(2.0 * math.pi * cycle)
    else:
        spin = cycle if direction == 0 else -cycle
    out = []
    for axis in ("X", "Y", "Z"):
        a = val(f"rot{axis}")
        if val(f"apply{axis}") >= 0.5:
            a += spin
        out.append(a)
    return (out[0], out[1], out[2], val("perspective"))


def _effect_values(effect, state, clock: Clock, group_opacity: float) -> dict:
    """Evaluate animable params for this frame; fold group opacity into mainOpacity."""
    values: dict = {}
    params = state.params.get(state.effect, {})
    for u in effect.uniforms:
        if u.name in params:
            values[u.name] = params[u.name].evaluate(clock)
    values["mainOpacity"] = group_opacity * float(values.get("mainOpacity", 1.0))
    return values
