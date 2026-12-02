"""QRhiWidget that renders one shape with a descriptor-driven effect.

Reused later per mapped surface and per output window. Vertex format: 8 floats
(x, y, u, v, r, s, e, t) from vmapper.core.geometry.fan_vertices.
"""
from __future__ import annotations

import struct
import time
from functools import lru_cache

from PySide6.QtGui import (QColor, QMatrix4x4, QRhiBuffer, QRhiDepthStencilClearValue,
                           QRhiGraphicsPipeline, QRhiShaderResourceBinding, QRhiShaderStage,
                           QRhiVertexInputAttribute, QRhiVertexInputBinding,
                           QRhiVertexInputLayout, QRhiViewport, QShader)
from PySide6.QtWidgets import QRhiWidget

from vmapper.core.geometry import FLOATS_PER_VERTEX, fan_vertices, regular_polygon
from vmapper.render import shader_loader as sl

XFORM_BYTES = 64 + 16 + 16   # mat4 + centerAspect(vec4) + rotation(vec4)
_DEFAULT_SHAPE = regular_polygon(0.5, 0.5, 0.42, 4, aspect=1.0)


@lru_cache(maxsize=1)
def _vertex_shader() -> QShader:
    return QShader.fromSerialized(sl.bake(sl.vertex_source(), "vertex"))


@lru_cache(maxsize=64)
def _fragment_shader(effect_id: str, source: str) -> QShader:
    return QShader.fromSerialized(sl.bake(source, "fragment"))


class SurfaceView(QRhiWidget):
    def __init__(self, effect: sl.Effect, values: dict | None = None, animate: bool = True,
                 fixed_time: float | None = None, points=None, center=None,
                 rotation=(0.0, 0.0, 0.0), perspective: float = 0.0, parent=None) -> None:
        super().__init__(parent)
        self._effect = effect
        self._values = dict(values or {})
        self._animate = animate
        self._fixed_time = fixed_time
        self._rotation = rotation
        self._perspective = perspective
        self._t0 = time.monotonic()
        self._dirty_pipeline = True
        self._res: dict = {}
        self.set_shape(points or _DEFAULT_SHAPE, center)

    # ---- public API -----------------------------------------------------
    def set_effect(self, effect: sl.Effect, values: dict | None = None) -> None:
        self._effect = effect
        self._values = dict(values or {})
        self._dirty_pipeline = True
        self.update()

    def set_value(self, name: str, value) -> None:
        self._values[name] = value
        self.update()

    def set_shape(self, points, center=None) -> None:
        self._points = list(points)
        verts = fan_vertices(self._points, center)
        self._vertex_bytes = struct.pack(f"<{len(verts)}f", *verts)
        self._vertex_count = len(verts) // FLOATS_PER_VERTEX
        cx = sum(p[0] for p in self._points) / len(self._points) if center is None else center[0]
        cy = sum(p[1] for p in self._points) / len(self._points) if center is None else center[1]
        from vmapper.core.geometry import centroid
        self._center = center if center is not None else centroid(self._points)
        self._res.pop("vbuf", None)
        self.update()

    # ---- QRhiWidget -----------------------------------------------------
    def initialize(self, cb) -> None:
        if self._res.get("rhi") is not self.rhi():
            self._res = {"rhi": self.rhi()}
            self._dirty_pipeline = True
        rhi, r = self.rhi(), self._res
        if "xbuf" not in r:
            r["xbuf"] = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, XFORM_BYTES)
            r["xbuf"].create()
        if "vbuf" not in r:
            r["vbuf"] = rhi.newBuffer(QRhiBuffer.Immutable, QRhiBuffer.VertexBuffer, len(self._vertex_bytes))
            r["vbuf"].create()
            batch = rhi.nextResourceUpdateBatch()
            batch.uploadStaticBuffer(r["vbuf"], self._vertex_bytes)
            cb.resourceUpdate(batch)
        if self._dirty_pipeline:
            self._build_pipeline()
            self._dirty_pipeline = False

    def _build_pipeline(self) -> None:
        rhi, r = self.rhi(), self._res
        for key in ("pipeline", "srb", "pbuf"):
            old = r.pop(key, None)
            if old is not None:
                old.destroy()
        r["pbuf"] = rhi.newBuffer(QRhiBuffer.Dynamic, QRhiBuffer.UniformBuffer, self._effect.block_size)
        r["pbuf"].create()
        srb = rhi.newShaderResourceBindings()
        srb.setBindings([
            QRhiShaderResourceBinding.uniformBuffer(0, QRhiShaderResourceBinding.VertexStage, r["xbuf"]),
            QRhiShaderResourceBinding.uniformBuffer(1, QRhiShaderResourceBinding.FragmentStage, r["pbuf"]),
        ])
        srb.create()
        r["srb"] = srb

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
            QRhiShaderStage(QRhiShaderStage.Fragment,
                            _fragment_shader(self._effect.id, sl.build_fragment_source(self._effect))),
        ])
        ps.setVertexInputLayout(layout)
        ps.setShaderResourceBindings(srb)
        ps.setRenderPassDescriptor(self.renderTarget().renderPassDescriptor())
        blend = QRhiGraphicsPipeline.TargetBlend()
        blend.enable = True
        # straight alpha (QRhiWidget composites non-premultiplied; see PYTHON_REWRITE_PLAN finding)
        blend.srcColor = QRhiGraphicsPipeline.One
        blend.dstColor = QRhiGraphicsPipeline.Zero
        blend.srcAlpha = QRhiGraphicsPipeline.One
        blend.dstAlpha = QRhiGraphicsPipeline.Zero
        ps.setTargetBlends([blend])
        if not ps.create():
            raise RuntimeError("graphics pipeline creation failed")
        r["pipeline"] = ps

    def render(self, cb) -> None:
        if "vbuf" not in self._res:
            self.initialize(cb)
        if self._dirty_pipeline:
            self._build_pipeline()
            self._dirty_pipeline = False
        rhi, r = self.rhi(), self._res
        size = self.renderTarget().pixelSize()
        t = self._fixed_time if self._fixed_time is not None else time.monotonic() - self._t0

        mvp = rhi.clipSpaceCorrMatrix() * _canvas_matrix()
        aspect = size.width() / max(size.height(), 1)
        xform = struct.pack("<16f", *mvp.data()) \
            + struct.pack("<4f", self._center[0], self._center[1], aspect, self._perspective) \
            + struct.pack("<4f", self._rotation[0], self._rotation[1], self._rotation[2], 0.0)
        values = dict(self._values)
        values["time"] = t
        values["resolution"] = (float(size.width()), float(size.height()))
        batch = rhi.nextResourceUpdateBatch()
        batch.updateDynamicBuffer(r["xbuf"], 0, XFORM_BYTES, xform)
        batch.updateDynamicBuffer(r["pbuf"], 0, self._effect.block_size, self._effect.pack(values))

        cb.beginPass(self.renderTarget(), QColor(0, 0, 0, 0), QRhiDepthStencilClearValue(1.0, 0), batch)
        cb.setGraphicsPipeline(r["pipeline"])
        cb.setViewport(QRhiViewport(0, 0, size.width(), size.height()))
        cb.setShaderResources()
        cb.setVertexInput(0, [(r["vbuf"], 0)])
        cb.draw(self._vertex_count)
        cb.endPass()
        if self._animate:
            self.update()

    def releaseResources(self) -> None:
        self._res = {}


def _canvas_matrix(widget_w: float = 0.0, widget_h: float = 0.0,
                   canvas_aspect: float | None = None, zoom: float = 1.0,
                   center: tuple[float, float] = (0.5, 0.5)) -> QMatrix4x4:
    """Map canvas (0..1, y down) to clip space (-1..1, y up).

    When widget size and canvas aspect are given, the canvas is letterboxed inside
    the widget (same rule as the editor overlay) so GPU render and outline align.
    `zoom` scales around the canvas centre (0.5, 0.5), which maps to the clip-space
    origin regardless of `sx`/`sy`, so it matches `Overlay._rect()`'s own centred
    zoom without needing any extra pan bookkeeping here.
    """
    m = QMatrix4x4()
    sx, sy = 1.0, 1.0
    if canvas_aspect and widget_w > 0 and widget_h > 0:
        widget_aspect = widget_w / widget_h
        if widget_aspect > canvas_aspect:          # pillarbox (bars left/right)
            sx = canvas_aspect / widget_aspect
        else:                                       # letterbox (bars top/bottom)
            sy = widget_aspect / canvas_aspect
    sx *= zoom
    sy *= zoom
    m.scale(sx, sy)
    m.translate(-2.0 * center[0], 2.0 * center[1])     # `center` (canvas coords) -> view centre
    m.scale(2.0, -2.0)
    return m
