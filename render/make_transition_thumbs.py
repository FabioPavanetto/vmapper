"""Render the Transition picker thumbnails (vmapper/render/transition_thumbs/*.png).

    python -m vmapper.render.make_transition_thumbs [--check]

Each thumbnail is the real transition shader at 50 % between two simple scenes of our
own (orange with a dark triangle -> dark grey with an orange circle). `--check` also
verifies every transition starts on the "from" image and ends on the "to" image.
"""
from __future__ import annotations

import sys

THUMB_W, THUMB_H = 240, 135
FROM_BG, FROM_FG = (1.0, 0.68, 0.0, 1.0), (0.24, 0.24, 0.24, 1.0)
TO_BG, TO_FG = (0.24, 0.24, 0.24, 1.0), (1.0, 0.68, 0.0, 1.0)
# transitions that look empty exactly at 50 % (e.g. pass through black) get a better frame
THUMB_PROGRESS = {"circle": 0.35, "fade_color": 0.35, "kaleidoscope": 0.3, "rotate_scale_fade": 0.3,
                  "tv_static": 0.2, "linear_blur": 0.4, "pixelize": 0.3}


def _plain(shape, rgba) -> None:
    from vmapper.core.anim import AnimParam
    cat = shape.category("plain")
    cat.enabled = True
    cat.effect = "plain.normal"
    cat.params["plain.normal"] = {"plainColor": AnimParam(value=rgba)}


def demo_project():
    """(project, from_sequence, to_sequence) used for thumbnails and render tests."""
    from vmapper.core.geometry import ellipse_points, regular_polygon
    from vmapper.core.model import Project
    p = Project.new()
    m = next(iter(p.maps.values()))
    a = p.sequences[p.grid.ordered()[0]]
    b = p.add_sequence("To")
    full = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for seq, bg, fg, glyph in (
            (a, FROM_BG, FROM_FG, regular_polygon(0.3, 0.5, 0.3, 3)),
            (b, TO_BG, TO_FG, ellipse_points(0.7, 0.5, 0.3 * 9 / 16, 0.3, 48))):
        back = m.add_shape(full, "bg")
        front = m.add_shape(glyph, "glyph")
        _plain(back, bg)
        _plain(front, fg)
        seq.groups[0].shape_ids = [back.id, front.id]
    return p, a, b


class TransitionRenderer:
    """Renders the demo scene mid-transition through the real SceneView path."""

    def __init__(self, width: int = THUMB_W, height: int = THUMB_H) -> None:
        from vmapper.core.playback import Show
        from vmapper.render.scene_view import SceneView
        self.project, self.a, self.b = demo_project()
        self.show = Show(self.project)
        self.view = SceneView(self.project, show=self.show, animate=False, fixed_time=0.0)
        self.view.resize(width, height)
        self.view.show()
        self._pump(0.3)

    @staticmethod
    def _pump(seconds: float) -> None:
        import time
        from PySide6.QtWidgets import QApplication
        end = time.time() + seconds
        while time.time() < end:
            QApplication.processEvents()

    def render(self, tid: str, progress: float, params: dict | None = None):
        """QImage of transition `tid` at `progress` (None = the plain "from" scene),
        optionally with non-default parameter values."""
        self.show.display(self.a.id, immediate=True)
        if tid is not None:
            self.b.transition_params = {tid: params} if params else {}
            self.b.transition = tid
            self.b.transition_duration = 1.0
            self.show.display(self.b.id)
            self.show._transition_t = progress
        self.view.update()
        return self.view.grabFramebuffer()

    def render_to(self):
        self.show.display(self.b.id, immediate=True)
        return self.view.grabFramebuffer()

    def close(self) -> None:
        self.view.close()


def image_diff(a, b) -> float:
    """Mean absolute RGB difference (0..255) between two same-size images."""
    import numpy as np
    from PySide6.QtGui import QImage

    def arr(img):
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        buf = np.frombuffer(bytes(img.constBits()), dtype=np.uint8)
        return buf.reshape(img.height(), img.bytesPerLine())[:, :img.width() * 4] \
            .reshape(img.height(), img.width(), 4)[..., :3].astype(np.float32)
    return float(np.abs(arr(a) - arr(b)).mean())


def _none_thumbnail(path) -> None:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPen
    img = QImage(THUMB_W * 2, THUMB_H * 2, QImage.Format.Format_RGB32)
    img.fill(QColor("#141414"))
    qp = QPainter(img)
    qp.setRenderHint(QPainter.RenderHint.Antialiasing)
    qp.setPen(QPen(QColor("#e5243b"), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    qp.drawLine(QPointF(img.width() * 0.2, img.height() * 0.8), QPointF(img.width() * 0.8, img.height() * 0.2))
    qp.end()
    img.save(str(path))


def main(argv: list[str]) -> int:
    from PySide6.QtWidgets import QApplication
    from vmapper.render import transitions as tr
    app = QApplication.instance() or QApplication(sys.argv)   # noqa: F841 (kept alive)
    tr.THUMB_DIR.mkdir(parents=True, exist_ok=True)
    r = TransitionRenderer()
    failures = []
    ref_from = r.render(None, 0.0) if "--check" in argv else None
    ref_to = r.render_to() if "--check" in argv else None
    for tid in tr.TRANSITIONS:
        if tid == tr.NONE:
            _none_thumbnail(tr.TRANSITIONS[tid].thumbnail)
            continue
        r.render(tid, THUMB_PROGRESS.get(tid, 0.5)).save(str(tr.TRANSITIONS[tid].thumbnail))
        if ref_from is not None:
            d0 = image_diff(r.render(tid, 0.0), ref_from)
            d1 = image_diff(r.render(tid, 0.9999), ref_to)
            if d0 > 3.0 or d1 > 3.0:
                failures.append((tid, round(d0, 2), round(d1, 2)))
    r.close()
    for f in failures:
        print("endpoint mismatch", f)
    print(f"{len(tr.TRANSITIONS)} thumbnails in {tr.THUMB_DIR}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
