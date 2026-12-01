"""Sequence transitions: the catalog shown in the Transition picker, and the GLSL that
blends the outgoing sequence ("from") into the incoming one ("to").

Every transition is a function `vec4 transition(vec2 p)` (p = 0..1, y down) that can
call `getFromColor(uv)` / `getToColor(uv)` and read `progress` (0 -> 1) and `ratio`
(width / height). All shaders here are original implementations; at progress 0 each
returns the "from" image and at progress 1 the "to" image.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

THUMB_DIR = Path(__file__).parent / "transition_thumbs"
NONE = "none"
LEGACY = {"cut": NONE}                 # transition names used by older project files


@dataclass(frozen=True)
class Transition:
    id: str
    label: str
    body: str

    @property
    def thumbnail(self) -> Path:
        return THUMB_DIR / f"{self.id}.png"


_HEADER = """#version 440
layout(location = 0) in vec2 vUv;
layout(location = 1) in vec4 vAttr;
layout(location = 2) in vec2 vCanvas;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 1) uniform Params { float progress; float ratio; float time; float _pad; vec4 P[4]; };
layout(binding = 2) uniform sampler2D fromTex;
layout(binding = 3) uniform sampler2D toTex;
const float PI = 3.14159265358979;
vec4 getFromColor(vec2 uv) { return texture(fromTex, uv); }
vec4 getToColor(vec2 uv) { return texture(toTex, uv); }
float hash12(vec2 q) {
    vec3 p3 = fract(vec3(q.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}
float vnoise(vec2 q) {
    vec2 i = floor(q), f = fract(q);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), u.x),
               mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), u.x), u.y);
}
vec2 rot2(vec2 q, float a) { float s = sin(a), c = cos(a); return vec2(c * q.x - s * q.y, s * q.x + c * q.y); }
float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
bool inside01(vec2 q) { return q.x >= 0.0 && q.y >= 0.0 && q.x < 1.0 && q.y < 1.0; }
vec4 mixAt(vec2 q) { return mix(getFromColor(q), getToColor(q), progress); }
const vec4 BLACK = vec4(0.0, 0.0, 0.0, 1.0);
// soft-edged sweep: 1 where v is already covered at this progress (s = edge softness)
float sweep(float v, float prog, float s) {
    if (s <= 0.0001) return v < prog ? 1.0 : 0.0;
    float f = prog * (1.0 + s);
    return 1.0 - smoothstep(f - s, f, v);
}
"""

_FOOTER = """
void main() { fragColor = transition(vUv); }
"""

_T: list[tuple[str, str, str]] = [
    (NONE, "(none)", """
vec4 transition(vec2 p) { return getToColor(p); }"""),
    ("angular", "Angular", """
vec4 transition(vec2 p) {
    vec2 c = p - 0.5;
    float n = fract((atan(c.y, c.x) + PI) / (2.0 * PI) + startAngle / 360.0);
    return n < progress ? getToColor(p) : getFromColor(p);
}"""),
    ("bounce", "Bounce", """
vec4 transition(vec2 p) {
    float h;
    if (progress < 0.6) { float u = progress / 0.6; h = u * u; }
    else { float u = (progress - 0.6) / 0.4; h = 1.0 - abs(sin(u * PI * bounces)) * 0.15 * (1.0 - u); }
    if (p.y < h) return getToColor(vec2(p.x, p.y - h + 1.0));
    float sh = (1.0 - smoothstep(0.0, 0.05, p.y - h)) * shadow * min(progress * 20.0, 1.0);
    return vec4(getFromColor(p).rgb * (1.0 - sh), 1.0);
}"""),
    ("bowtie", "Bowtie", """
vec4 transition(vec2 p) {
    vec2 c = p - 0.5;
    bool on = progress >= 1.0 || abs(c.y) <= abs(c.x) * tan(progress * PI * 0.499);
    return (on && progress > 0.0) ? getToColor(p) : getFromColor(p);
}"""),
    ("bowtie_horizontal", "Bowtie Horizontal", """
vec4 transition(vec2 p) {
    float v = abs(p.y - 0.5) + min(p.x, 1.0 - p.x);
    return v < progress * 1.0001 ? getToColor(p) : getFromColor(p);
}"""),
    ("bowtie_vertical", "Bowtie Vertical", """
vec4 transition(vec2 p) {
    float v = abs(p.x - 0.5) + min(p.y, 1.0 - p.y);
    return v < progress * 1.0001 ? getToColor(p) : getFromColor(p);
}"""),
    ("burn", "Burn", """
vec4 transition(vec2 p) {
    vec4 c = mix(getFromColor(p), getToColor(p), progress);
    vec3 glow = burnColor.rgb * sin(PI * progress) * intensity;
    return vec4(min(c.rgb + glow, vec3(1.0)), c.a);
}"""),
    ("cannabis_leaf", "Cannabis Leaf", """
vec4 transition(vec2 p) {
    vec2 o = (p - vec2(0.5, 0.62)) * vec2(ratio, 1.0);
    o.y = -o.y;
    float th = atan(o.y, o.x);
    float leaf = (1.0 + 0.9 * cos(8.0 * th)) * (1.0 + 0.1 * cos(24.0 * th))
               * (0.9 + 0.1 * cos(200.0 * th)) * (1.0 + sin(th));
    float m = length(o) < leaf * progress * 0.35 ? 1.0 : 0.0;
    m = max(m, smoothstep(0.8, 1.0, progress));
    return mix(getFromColor(p), getToColor(p), m);
}"""),
    ("circle", "Circle", """
vec4 transition(vec2 p) {
    float d = length((p - 0.5) * vec2(ratio, 1.0));
    float r = abs(progress * 2.0 - 1.0) * length(vec2(ratio, 1.0)) * 0.5;
    vec4 src = progress < 0.5 ? getFromColor(p) : getToColor(p);
    return d <= r ? src : vec4(background.rgb, 1.0);
}"""),
    ("circle_open", "Circle Open", """
vec4 transition(vec2 p) {
    float d = length((p - 0.5) * vec2(ratio, 1.0)) / (length(vec2(ratio, 1.0)) * 0.5);
    if (closing > 0.5) return mix(getFromColor(p), getToColor(p), sweep(1.0 - d, progress, smoothness));
    return mix(getFromColor(p), getToColor(p), sweep(d, progress, smoothness));
}"""),
    ("color_distance", "Color Distance", """
vec4 transition(vec2 p) {
    vec4 a = getFromColor(p), b = getToColor(p);
    float d = distance(a.rgb, b.rgb) / 1.7320508;
    return mix(a, b, clamp((progress - d * 0.5) / 0.5, 0.0, 1.0));
}"""),
    ("color_phase", "Color Phase", """
vec4 transition(vec2 p) {
    vec4 k = smoothstep(vec4(0.0, 0.2, 0.4, 0.0), vec4(0.6, 0.8, 1.0, 1.0), vec4(progress));
    return mix(getFromColor(p), getToColor(p), k);
}"""),
    ("crazy_parametric_fun", "Crazy Parametric Fun", """
vec4 transition(vec2 p) {
    float amt = sin(PI * progress);
    vec2 q = p + vec2(cos(p.y * frequency + progress * 12.0), sin(p.x * frequency + progress * 12.0)) * amplitude * amt;
    return mix(getFromColor(q), getToColor(q), smoothstep(0.3, 0.7, progress));
}"""),
    ("cross_hatch", "Cross Hatch", """
vec4 transition(vec2 p) {
    float tc = hash12(vec2(floor(p.x * lines * ratio), 1.0));
    float tr = hash12(vec2(floor(p.y * lines), 2.0));
    float t0 = min(tc, tr) * 0.8;
    return mix(getFromColor(p), getToColor(p), smoothstep(t0, t0 + 0.2, progress));
}"""),
    ("cross_warp", "Cross Warp", """
vec4 transition(vec2 p) {
    float x = smoothstep(0.0, 1.0, progress * 2.0 + p.x - 1.0);
    return mix(getFromColor((p - 0.5) * (1.0 - x) + 0.5), getToColor((p - 0.5) * x + 0.5), x);
}"""),
    ("cross_zoom", "Cross Zoom", """
vec4 transition(vec2 p) {
    float amt = sin(PI * progress) * strength;
    float sel = smoothstep(0.35, 0.65, progress);
    vec2 dir = p - 0.5;
    vec4 acc = vec4(0.0);
    for (int i = 0; i < 12; i++) {
        vec2 q = p - dir * (float(i) / 11.0 * amt);
        acc += mix(getFromColor(q), getToColor(q), sel);
    }
    return acc / 12.0;
}"""),
    ("cube", "Cube", """
vec4 transition(vec2 p) {
    float edge = 1.0 - progress;
    float bend = sin(PI * progress) * perspective;
    if (p.x < edge) {
        float lx = p.x / max(edge, 1e-4);
        vec2 q = vec2(lx, (p.y - 0.5) / (1.0 - bend * lx) + 0.5);
        return inside01(q) ? vec4(getFromColor(q).rgb * (1.0 - shading * progress), 1.0) : BLACK;
    }
    float lx = (p.x - edge) / max(progress, 1e-4);
    vec2 q = vec2(lx, (p.y - 0.5) / (1.0 - bend * (1.0 - lx)) + 0.5);
    return inside01(q) ? vec4(getToColor(q).rgb * (1.0 - shading + shading * progress), 1.0) : BLACK;
}"""),
    ("directional", "Directional", """
vec4 transition(vec2 p) {
    vec2 d = length(direction) > 0.0 ? normalize(direction) : vec2(0.0, 1.0);
    d = abs(d.x) > abs(d.y) ? vec2(sign(d.x), 0.0) : vec2(0.0, sign(d.y));   // slide along an axis
    vec2 q = p + d * progress;
    return inside01(q) ? getFromColor(q) : getToColor(q - d);
}"""),
    ("directional_warp", "Directional Warp", """
vec4 transition(vec2 p) {
    vec2 d = length(direction) > 0.0 ? normalize(direction) : vec2(1.0, -1.0);
    float lo = min(0.0, d.x) + min(0.0, d.y), hi = max(0.0, d.x) + max(0.0, d.y);
    float v = (dot(p, d) - lo) / max(hi - lo, 1e-4);
    float m = sweep(v, progress, smoothness);
    return mix(getFromColor((p - 0.5) * (1.0 - m) + 0.5), getToColor((p - 0.5) * m + 0.5), m);
}"""),
    ("directional_wipe", "Directional Wipe", """
vec4 transition(vec2 p) {
    vec2 d = length(direction) > 0.0 ? normalize(direction) : vec2(1.0, -1.0);
    float lo = min(0.0, d.x) + min(0.0, d.y), hi = max(0.0, d.x) + max(0.0, d.y);
    float v = (dot(p, d) - lo) / max(hi - lo, 1e-4);
    return mix(getFromColor(p), getToColor(p), sweep(v, progress, smoothness));
}"""),
    ("doom_screen", "Doom Screen", """
vec4 transition(vec2 p) {
    float off = clamp(progress * (1.0 + spread) - hash12(vec2(floor(p.x * bars), 7.0)) * spread, 0.0, 1.0);
    vec2 q = p - vec2(0.0, off);
    return q.y < 0.0 ? getToColor(p) : getFromColor(q);
}"""),
    ("doorway", "Doorway", """
vec4 transition(vec2 p) {
    float hw = progress * 0.5;
    if (p.x < 0.5 - hw) return getFromColor(p + vec2(hw, 0.0));
    if (p.x > 0.5 + hw) return getFromColor(p - vec2(hw, 0.0));
    vec2 q = (p - 0.5) / (1.0 - depth + depth * progress) + 0.5;
    vec4 c = inside01(q) ? getToColor(q) : BLACK;
    return vec4(c.rgb * (0.5 + 0.5 * progress), c.a);
}"""),
    ("dreamy", "Dreamy", """
vec2 wobble(vec2 q, float amt) { return q + vec2(0.0, sin(q.x * 12.0 + amt * 8.0) * amplitude * amt); }
vec4 transition(vec2 p) {
    return mix(getFromColor(wobble(p, progress)), getToColor(wobble(p, 1.0 - progress)), progress);
}"""),
    ("fade", "Fade", """
vec4 transition(vec2 p) { return mix(getFromColor(p), getToColor(p), progress); }"""),
    ("fade_color", "Fade Color", """
vec4 transition(vec2 p) {
    vec4 mid = vec4(fadeColor.rgb, 1.0);
    return progress < 0.5 ? mix(getFromColor(p), mid, progress * 2.0)
                          : mix(mid, getToColor(p), progress * 2.0 - 1.0);
}"""),
    ("fade_grayscale", "Fade Grayscale", """
vec4 transition(vec2 p) {
    vec4 c = mix(getFromColor(p), getToColor(p), smoothstep(0.25, 0.75, progress));
    return vec4(mix(c.rgb, vec3(luma(c.rgb)), sin(PI * progress) * intensity), c.a);
}"""),
    ("film_burn", "Film Burn", """
vec4 transition(vec2 p) {
    float n = vnoise(p * vec2(ratio, 1.0) * 3.0 + vec2(progress * 1.5, 0.0));
    float m = smoothstep(0.2, 0.8, progress * 1.6 - 0.3 + (n - 0.5) * 0.6);
    vec4 c = mix(getFromColor(p), getToColor(p), m);
    float glow = 1.0 - abs(m * 2.0 - 1.0);
    return vec4(clamp(c.rgb + glow * burnColor.rgb * 0.9, 0.0, 1.0), c.a);
}"""),
    ("fly_eye", "Fly Eye", """
vec4 transition(vec2 p) {
    vec2 cell = fract(p * vec2(ratio, 1.0) * lenses) - 0.5;
    return mixAt(p + cell * strength * sin(PI * progress));
}"""),
    ("glitch_displace", "Glitch Displace", """
vec4 transition(vec2 p) {
    float amt = sin(PI * progress);
    float off = (hash12(vec2(floor(p.y * 24.0), floor(progress * 14.0))) - 0.5) * strength * amt;
    vec2 q = p + vec2(off, 0.0);
    float sel = smoothstep(0.45, 0.55, progress);
    float s = 0.012 * amt;
    vec4 c = mix(getFromColor(q), getToColor(q), sel);
    c.r = mix(getFromColor(q + vec2(s, 0.0)), getToColor(q + vec2(s, 0.0)), sel).r;
    c.b = mix(getFromColor(q - vec2(s, 0.0)), getToColor(q - vec2(s, 0.0)), sel).b;
    return c;
}"""),
    ("glitch_memories", "Glitch Memories", """
vec4 transition(vec2 p) {
    float amt = sin(PI * progress);
    vec2 block = floor(p * vec2(16.0, 9.0));
    vec2 jitter = (vec2(hash12(block + floor(progress * 20.0)), hash12(block * 1.7 + 3.0)) - 0.5) * 0.04 * amt;
    vec2 q = p + jitter;
    float s = strength * amt;
    return vec4(mixAt(q + vec2(s, 0.0)).r, mixAt(q).g, mixAt(q - vec2(s, 0.0)).b, 1.0);
}"""),
    ("grid_flip", "Grid Flip", """
vec4 transition(vec2 p) {
    vec2 n = max(floor(cells), vec2(1.0));
    vec2 id = floor(p * n), lc = fract(p * n);
    float local = clamp((progress - hash12(id) * 0.5) / 0.5, 0.0, 1.0);
    float w = abs(cos(local * PI));
    float cx = (lc.x - 0.5) / max(w, 1e-3) + 0.5;
    if (cx < 0.0 || cx > 1.0) return vec4(background.rgb, 1.0);
    vec2 q = (id + vec2(cx, lc.y)) / n;
    return local < 0.5 ? getFromColor(q) : getToColor(q);
}"""),
    ("heart", "Heart", """
float heartF(vec2 o) { float t = o.x * o.x + o.y * o.y - 1.0; return t * t * t - o.x * o.x * o.y * o.y * o.y; }
vec4 transition(vec2 p) {
    vec2 o = (p - vec2(0.5, 0.45)) * vec2(ratio, 1.0);
    o.y = -o.y;
    o /= max(progress * 1.8, 1e-4);
    float m = heartF(o) < 0.0 ? 1.0 : 0.0;
    m = max(m, smoothstep(0.9, 1.0, progress));
    return mix(getFromColor(p), getToColor(p), m);
}"""),
    ("inverted_page_curl", "Inverted Page Curl", """
vec4 transition(vec2 p) {
    const float w = 0.18;
    vec2 dir = normalize(vec2(1.0, 0.35));
    float pos = dot(p, dir);
    float f = mix(dot(vec2(1.0), dir) + 0.02, -w - 0.02, progress);
    if (pos > f + w) return getToColor(p);
    if (pos > f) {
        vec2 m = p - dir * 2.0 * (pos - f);
        vec3 back = mix(getFromColor(m).rgb, vec3(0.92), 0.75) * (0.75 + 0.25 * (pos - f) / w);
        return inside01(m) ? vec4(back, 1.0) : getToColor(p);
    }
    float sh = smoothstep(f - 0.08, f, pos) * 0.35 * sin(PI * progress);
    return vec4(getFromColor(p).rgb * (1.0 - sh), 1.0);
}"""),
    ("kaleidoscope", "Kaleidoscope", """
vec4 transition(vec2 p) {
    vec2 c = (p - 0.5) * vec2(ratio, 1.0);
    float r = length(c), seg = 2.0 * PI / max(floor(segments), 2.0);
    float a = abs(mod(atan(c.y, c.x), seg) - seg * 0.5) + progress * speed;
    vec2 k = vec2(cos(a), sin(a)) * r / vec2(ratio, 1.0) + 0.5;
    return mixAt(mix(p, k, sin(PI * progress)));
}"""),
    ("linear_blur", "Linear Blur", """
vec4 transition(vec2 p) {
    float amt = sin(PI * progress) * intensity;
    vec4 a = vec4(0.0), b = vec4(0.0);
    for (int i = -6; i <= 6; i++) {
        vec2 q = p + vec2(float(i) / 6.0 * amt, 0.0);
        a += getFromColor(q);
        b += getToColor(q);
    }
    return mix(a / 13.0, b / 13.0, progress);
}"""),
    ("luminance_melt", "Luminance Melt", """
vec4 transition(vec2 p) {
    float drop = progress * (0.7 + 0.6 * hash12(vec2(floor(p.x * max(columns, 1.0)), 3.0)))
               * (0.8 + 0.4 * luma(getFromColor(p).rgb)) * 1.8;
    vec2 q = p - vec2(0.0, drop);
    return q.y < 0.0 ? getToColor(p) : getFromColor(q);
}"""),
    ("morph", "Morph", """
vec4 transition(vec2 p) {
    vec2 off = (getFromColor(p).rg - getToColor(p).rg) * strength;
    return mix(getFromColor(p + off * progress), getToColor(p - off * (1.0 - progress)), progress);
}"""),
    ("mosaic", "Mosaic", """
vec4 transition(vec2 p) {
    vec2 n = max(floor(tiles), vec2(1.0));
    vec2 id = floor(p * n), lc = fract(p * n);
    float h = hash12(id);
    vec2 d = h < 0.25 ? vec2(1.0, 0.0) : h < 0.5 ? vec2(-1.0, 0.0) : h < 0.75 ? vec2(0.0, 1.0) : vec2(0.0, -1.0);
    vec2 lf = lc + d * smoothstep(0.0, 1.0, progress);
    return inside01(lf) ? getFromColor((id + lf) / n) : getToColor((id + lf - d) / n);
}"""),
    ("multiply_blend", "Multiply Blend", """
vec4 transition(vec2 p) {
    vec4 a = getFromColor(p), b = getToColor(p), m = a * b;
    return progress < 0.5 ? mix(a, m, progress * 2.0) : mix(m, b, progress * 2.0 - 1.0);
}"""),
    ("perlin", "Perlin", """
vec4 transition(vec2 p) {
    vec2 q = p * vec2(ratio, 1.0);
    float n = vnoise(q * scale) * 0.65 + vnoise(q * scale * 2.2) * 0.35;
    float s = max(smoothness, 0.001);
    float f = progress * (1.0 + 4.0 * s) - 2.0 * s;
    return mix(getFromColor(p), getToColor(p), smoothstep(n - s, n + s, f));
}"""),
    ("pinwheel", "Pinwheel", """
vec4 transition(vec2 p) {
    vec2 c = p - 0.5;
    float f = fract((atan(c.y, c.x) + progress * speed) / (2.0 * PI) * max(floor(blades), 1.0));
    return f < progress ? getToColor(p) : getFromColor(p);
}"""),
    ("pixelize", "Pixelize", """
vec4 transition(vec2 p) {
    float cell = mix(1.0 / 800.0, 1.0 / max(squares, 2.0), sin(PI * progress));
    vec2 cs = vec2(cell, cell * ratio);
    vec2 q = (floor(p / cs) + 0.5) * cs;
    return mix(getFromColor(q), getToColor(q), smoothstep(0.4, 0.6, progress));
}"""),
    ("polar_function", "Polar Function", """
vec4 transition(vec2 p) {
    vec2 o = (p - 0.5) * vec2(ratio, 1.0);
    float r = progress * 1.8 * (0.8 + 0.2 * cos(floor(segments) * atan(o.y, o.x)));
    return length(o) < r ? getToColor(p) : getFromColor(p);
}"""),
    ("polka_dots_curtain", "Polka Dots Curtain", """
vec4 transition(vec2 p) {
    float d = length(fract(p * vec2(ratio, 1.0) * dots) - 0.5);
    float local = clamp(progress * 2.0 - p.x, 0.0, 1.0);
    return d < local * 0.75 ? getToColor(p) : getFromColor(p);
}"""),
    ("radial", "Radial", """
vec4 transition(vec2 p) {
    vec2 c = p - 0.5;
    float n = (atan(c.x, -c.y) + PI) / (2.0 * PI);
    return mix(getFromColor(p), getToColor(p), sweep(n, progress, smoothness));
}"""),
    ("random_squares", "Random Squares", """
vec4 transition(vec2 p) {
    float h = hash12(floor(p * max(floor(squares), vec2(1.0))));
    return mix(getFromColor(p), getToColor(p), sweep(h, progress, smoothness));
}"""),
    ("ripple", "Ripple", """
vec4 transition(vec2 p) {
    vec2 c = p - 0.5;
    float d = length(c * vec2(ratio, 1.0));
    vec2 dir = d > 0.0 ? normalize(c) : vec2(0.0);
    return mixAt(p + dir * sin(d * 45.0 - progress * speed) * amplitude * sin(PI * progress));
}"""),
    ("rotate_scale_fade", "Rotate Scale Fade", """
vec4 transition(vec2 p) {
    vec2 c = (p - 0.5) * vec2(ratio, 1.0);
    vec2 q = rot2(c, progress * 2.0 * PI * rotations) * (1.0 + scale * sin(PI * progress)) / vec2(ratio, 1.0) + 0.5;
    return inside01(q) ? mixAt(q) : vec4(background.rgb, 1.0);
}"""),
    ("simple_zoom", "Simple Zoom", """
vec4 transition(vec2 p) {
    float z = smoothstep(0.0, clamp(quickness, 0.05, 1.0), progress);
    vec4 a = getFromColor(0.5 + (p - 0.5) * (1.0 - z * 0.9));
    return mix(a, getToColor(p), smoothstep(0.6, 1.0, progress));
}"""),
    ("squares_wire", "Squares Wire", """
vec4 transition(vec2 p) {
    vec2 n = max(floor(squares), vec2(1.0));
    vec2 id = floor(p * n), lc = fract(p * n) - 0.5;
    float local = clamp(progress * 2.0 - (id.x + id.y) / max(n.x + n.y - 2.0, 1.0), 0.0, 1.0);
    return (local > 0.0 && max(abs(lc.x), abs(lc.y)) <= local * 0.5) ? getToColor(p) : getFromColor(p);
}"""),
    ("squeeze", "Squeeze", """
vec4 transition(vec2 p) {
    float h = 1.0 - progress;
    if (abs(p.y - 0.5) < h * 0.5) {
        vec2 q = vec2(p.x, (p.y - 0.5) / max(h, 1e-4) + 0.5);
        float s = 0.015 * sin(PI * progress);
        return vec4(getFromColor(q + vec2(s, 0.0)).r, getFromColor(q).g, getFromColor(q - vec2(s, 0.0)).b, 1.0);
    }
    return getToColor(p);
}"""),
    ("swap", "Swap", """
vec4 transition(vec2 p) {
    vec2 q1 = (p - vec2(0.5 - progress * 0.75, 0.5)) / (1.0 - progress * 0.4) + 0.5;
    vec2 q2 = (p - vec2(0.5 + (1.0 - progress) * 0.75, 0.5)) / (0.6 + progress * 0.4) + 0.5;
    bool in1 = inside01(q1), in2 = inside01(q2);
    if (progress < 0.5) return in1 ? getFromColor(q1) : (in2 ? getToColor(q2) : BLACK);
    return in2 ? getToColor(q2) : (in1 ? getFromColor(q1) : BLACK);
}"""),
    ("swirl", "Swirl", """
vec4 transition(vec2 p) {
    float rad = max(radius, 0.01);
    vec2 c = (p - 0.5) * vec2(ratio, 1.0);
    float r = length(c);
    if (r < rad) { float k = (rad - r) / rad; c = rot2(c, k * k * sin(PI * progress) * strength); }
    return mixAt(c / vec2(ratio, 1.0) + 0.5);
}"""),
    ("tangent_motion_blur", "Tangent Motion Blur", """
vec4 transition(vec2 p) {
    vec2 dir = normalize(vec2(1.0, -0.45));
    float amt = sin(PI * progress) * strength;
    vec4 a = vec4(0.0), b = vec4(0.0);
    for (int i = 0; i < 10; i++) {
        float k = (float(i) / 9.0 - 0.5) * amt;
        a += getFromColor(p + dir * (progress * 0.6 + k));
        b += getToColor(p - dir * ((1.0 - progress) * 0.6 + k));
    }
    return mix(a / 10.0, b / 10.0, smoothstep(0.35, 0.65, progress));
}"""),
    ("tv_static", "TV Static", """
vec4 transition(vec2 p) {
    float n = hash12(floor(p * vec2(ratio, 1.0) * 260.0) + floor(progress * 90.0) * vec2(13.1, 7.7));
    float o = clamp(offset, 0.01, 0.5);
    float amount = smoothstep(0.0, o, progress) * (1.0 - smoothstep(1.0 - o, 1.0, progress));
    vec4 base = progress < 0.5 ? getFromColor(p) : getToColor(p);
    return mix(base, vec4(vec3(n), 1.0), amount);
}"""),
    ("undulating_burn_out", "Undulating Burn Out", """
vec4 transition(vec2 p) {
    vec2 c = (p - 0.5) * vec2(ratio, 1.0);
    float d = length(c);
    float maxR = length(vec2(ratio, 1.0)) * 0.5;
    float r = progress * (maxR + 0.12) + waves * sin(atan(c.y, c.x) * 14.0 + progress * 18.0) * sin(PI * progress);
    float m = 1.0 - smoothstep(r - 0.02, r, d);
    float rim = (1.0 - smoothstep(0.0, 0.03, abs(d - r))) * sin(PI * progress);
    vec4 col = mix(getFromColor(p), getToColor(p), m);
    return vec4(clamp(col.rgb + rim * rimColor.rgb, 0.0, 1.0), col.a);
}"""),
    ("water_drop", "Water Drop", """
vec4 transition(vec2 p) {
    vec2 c = (p - 0.5) * vec2(ratio, 1.0);
    float d = length(c);
    if (d > progress * (length(vec2(ratio, 1.0)) * 0.5 + 0.02)) return getFromColor(p);
    vec2 dir = d > 0.0 ? c / d / vec2(ratio, 1.0) : vec2(0.0);
    return getToColor(p + dir * sin(d * 60.0 - progress * speed) * amplitude * (1.0 - progress));
}"""),
    ("wind", "Wind", """
vec4 transition(vec2 p) {
    float v = p.x + hash12(vec2(0.0, floor(p.y * 360.0))) * size;
    float f = progress * (1.0 + 2.0 * size);
    return mix(getFromColor(p), getToColor(p), 1.0 - smoothstep(f - size, f, v));
}"""),
    ("window_blinds", "Window Blinds", """
vec4 transition(vec2 p) {
    float stripe = fract(p.y * max(floor(blinds), 1.0));
    return mix(getFromColor(p), getToColor(p), smoothstep(stripe, stripe + 0.1, progress * 1.1));
}"""),
    ("window_slice", "Window Slice", """
vec4 transition(vec2 p) {
    float local = clamp(progress * 2.0 - p.x, 0.0, 1.0);
    return mix(getFromColor(p), getToColor(p), sweep(fract(p.x * max(floor(slices), 1.0)), local, smoothness));
}"""),
    ("wipe_down", "Wipe Down", """
vec4 transition(vec2 p) { return mix(getFromColor(p), getToColor(p), sweep(p.y, progress, smoothness)); }"""),
    ("wipe_left", "Wipe Left", """
vec4 transition(vec2 p) { return mix(getFromColor(p), getToColor(p), sweep(1.0 - p.x, progress, smoothness)); }"""),
    ("wipe_right", "Wipe Right", """
vec4 transition(vec2 p) { return mix(getFromColor(p), getToColor(p), sweep(p.x, progress, smoothness)); }"""),
    ("wipe_up", "Wipe Up", """
vec4 transition(vec2 p) { return mix(getFromColor(p), getToColor(p), sweep(1.0 - p.y, progress, smoothness)); }"""),
]

@dataclass(frozen=True)
class Param:
    """One adjustable transition parameter. `kind`: float | int | vec2 | int2 | color | bool."""
    name: str
    label: str
    kind: str
    default: tuple[float, ...]
    minimum: float = 0.0
    maximum: float = 1.0

    @property
    def size(self) -> int:
        return {"vec2": 2, "int2": 2, "color": 4}.get(self.kind, 1)

    def clamp(self, value) -> tuple[float, ...]:
        try:
            vals = tuple(float(v) for v in (value if isinstance(value, (list, tuple)) else (value,)))
        except (TypeError, ValueError):
            return self.default
        if len(vals) != self.size:
            return self.default
        if self.kind == "color":
            return tuple(min(max(v, 0.0), 1.0) for v in vals)
        if self.kind == "bool":
            return (1.0 if vals[0] >= 0.5 else 0.0,)
        out = tuple(min(max(v, self.minimum), self.maximum) for v in vals)
        return tuple(float(round(v)) for v in out) if self.kind in ("int", "int2") else out


def _f(name, label, default, lo, hi) -> Param:
    return Param(name, label, "float", (float(default),), lo, hi)


def _i(name, label, default, lo, hi) -> Param:
    return Param(name, label, "int", (float(default),), lo, hi)


def _v2(name, label, default, lo, hi, kind="vec2") -> Param:
    return Param(name, label, kind, tuple(float(v) for v in default), lo, hi)


def _c(name, label, rgb) -> Param:
    return Param(name, label, "color", (*(float(v) for v in rgb), 1.0))


def _b(name, label, default=False) -> Param:
    return Param(name, label, "bool", (1.0 if default else 0.0,))


SOFT = _f("smoothness", "Smoothness", 0.0, 0.0, 1.0)
PARAMS: dict[str, tuple[Param, ...]] = {
    "angular": (_f("startAngle", "Start angle (\u00b0)", 90.0, 0.0, 360.0),),
    "bounce": (_f("bounces", "Bounces", 2.0, 0.0, 8.0), _f("shadow", "Shadow", 0.5, 0.0, 1.0)),
    "burn": (_c("burnColor", "Color", (1.0, 0.55, 0.25)), _f("intensity", "Intensity", 0.45, 0.0, 1.0)),
    "circle": (_c("background", "Background", (0.0, 0.0, 0.0)),),
    "circle_open": (_f("smoothness", "Smoothness", 0.15, 0.0, 1.0), _b("closing", "Closing")),
    "crazy_parametric_fun": (_f("amplitude", "Amplitude", 0.06, 0.0, 0.3),
                             _f("frequency", "Frequency", 18.0, 1.0, 60.0)),
    "cross_hatch": (_f("lines", "Lines", 27.0, 2.0, 100.0),),
    "cross_zoom": (_f("strength", "Strength", 0.35, 0.0, 1.0),),
    "cube": (_f("perspective", "Perspective", 0.18, 0.0, 0.6), _f("shading", "Shading", 0.4, 0.0, 1.0)),
    "directional": (_v2("direction", "Direction", (0.0, 1.0), -1.0, 1.0),),
    "directional_warp": (_v2("direction", "Direction", (1.0, -1.0), -1.0, 1.0),
                         _f("smoothness", "Smoothness", 0.1, 0.0, 1.0)),
    "directional_wipe": (_v2("direction", "Direction", (1.0, -1.0), -1.0, 1.0),
                         _f("smoothness", "Smoothness", 0.25, 0.0, 1.0)),
    "doom_screen": (_i("bars", "Bars", 40, 1, 200), _f("spread", "Spread", 0.6, 0.0, 1.0)),
    "doorway": (_f("depth", "Depth", 0.4, 0.0, 0.9),),
    "dreamy": (_f("amplitude", "Amplitude", 0.03, 0.0, 0.2),),
    "fade_color": (_c("fadeColor", "Color", (0.0, 0.0, 0.0)),),
    "fade_grayscale": (_f("intensity", "Intensity", 1.0, 0.0, 1.0),),
    "film_burn": (_c("burnColor", "Color", (1.0, 0.55, 0.25)),),
    "fly_eye": (_f("lenses", "Lenses", 14.0, 2.0, 60.0), _f("strength", "Strength", 0.06, 0.0, 0.3)),
    "glitch_displace": (_f("strength", "Strength", 0.25, 0.0, 1.0),),
    "glitch_memories": (_f("strength", "Strength", 0.03, 0.0, 0.2),),
    "grid_flip": (_v2("cells", "Columns / rows", (6.0, 4.0), 1.0, 40.0, kind="int2"),
                  _c("background", "Background", (0.08, 0.08, 0.08))),
    "kaleidoscope": (_i("segments", "Segments", 6, 2, 24), _f("speed", "Speed", 2.0, 0.0, 10.0)),
    "linear_blur": (_f("intensity", "Intensity", 0.08, 0.0, 0.5),),
    "luminance_melt": (_i("columns", "Columns", 240, 1, 2000),),
    "morph": (_f("strength", "Strength", 0.1, 0.0, 1.0),),
    "mosaic": (_v2("tiles", "Columns / rows", (4.0, 3.0), 1.0, 20.0, kind="int2"),),
    "perlin": (_f("scale", "Scale", 5.0, 0.5, 40.0), _f("smoothness", "Smoothness", 0.1, 0.0, 0.5)),
    "pinwheel": (_i("blades", "Blades", 8, 1, 40), _f("speed", "Speed", 1.5, 0.0, 10.0)),
    "pixelize": (_f("squares", "Largest pixels (per width)", 24.0, 2.0, 200.0),),
    "polar_function": (_i("segments", "Segments", 5, 0, 24),),
    "polka_dots_curtain": (_f("dots", "Dots", 18.0, 2.0, 80.0),),
    "radial": (_f("smoothness", "Smoothness", 0.15, 0.0, 1.0),),
    "random_squares": (_v2("squares", "Columns / rows", (16.0, 9.0), 1.0, 100.0, kind="int2"), SOFT),
    "ripple": (_f("amplitude", "Amplitude", 0.02, 0.0, 0.2), _f("speed", "Speed", 30.0, 0.0, 100.0)),
    "rotate_scale_fade": (_f("rotations", "Rotations", 1.0, -5.0, 5.0), _f("scale", "Scale", 2.0, 0.0, 8.0),
                          _c("background", "Background", (0.15, 0.15, 0.15))),
    "simple_zoom": (_f("quickness", "Zoom quickness", 0.8, 0.05, 1.0),),
    "squares_wire": (_v2("squares", "Columns / rows", (16.0, 9.0), 1.0, 100.0, kind="int2"),),
    "swirl": (_f("strength", "Strength", 6.0, 0.0, 30.0), _f("radius", "Radius", 0.8, 0.05, 2.0)),
    "tangent_motion_blur": (_f("strength", "Strength", 0.12, 0.0, 0.5),),
    "tv_static": (_f("offset", "Static ramp", 0.3, 0.01, 0.5),),
    "undulating_burn_out": (_f("waves", "Waves", 0.05, 0.0, 0.2), _c("rimColor", "Rim color", (0.45, 0.1, 0.7))),
    "water_drop": (_f("amplitude", "Amplitude", 0.015, 0.0, 0.1), _f("speed", "Speed", 40.0, 0.0, 120.0)),
    "wind": (_f("size", "Size", 0.3, 0.02, 1.0),),
    "window_blinds": (_i("blinds", "Blinds", 12, 1, 100),),
    "window_slice": (_i("slices", "Slices", 10, 1, 100), SOFT),
    "wipe_down": (SOFT,), "wipe_left": (SOFT,), "wipe_right": (SOFT,), "wipe_up": (SOFT,),
}
MAX_PARAMS = 4
PARAMS_BLOCK_SIZE = 16 + 16 * MAX_PARAMS       # progress, ratio, time, pad + vec4 P[4]
TRANSITIONS: dict[str, Transition] = {tid: Transition(tid, label, body) for tid, label, body in _T}


def params_of(tid: str) -> tuple[Param, ...]:
    return PARAMS.get(normalize_id(tid), ())


def resolve_values(tid: str, stored: dict | None) -> dict[str, tuple[float, ...]]:
    """Every parameter of `tid`: the stored value (validated/clamped) or its default."""
    stored = stored or {}
    return {p.name: (p.clamp(stored[p.name]) if p.name in stored else p.default) for p in params_of(tid)}


def pack_params(tid: str, progress: float, ratio: float, time_s: float, stored: dict | None) -> bytes:
    import struct
    vals = resolve_values(tid, stored)
    slots = []
    for p in params_of(tid):
        v = list(vals[p.name]) + [0.0] * (4 - p.size)
        slots.extend(v)
    slots.extend([0.0] * (4 * MAX_PARAMS - len(slots)))
    return struct.pack("<4f", progress, ratio, time_s, 0.0) + struct.pack(f"<{4 * MAX_PARAMS}f", *slots)


def normalize_id(tid: str | None) -> str:
    """Map legacy / unknown names onto the catalog ("cut" -> "none", unknown -> "fade")."""
    tid = LEGACY.get(tid or "", tid or "fade")
    return tid if tid in TRANSITIONS else "fade"


def label(tid: str) -> str:
    return TRANSITIONS[normalize_id(tid)].label


def _param_defines(tid: str) -> str:
    swz = {1: ".x", 2: ".xy", 4: ""}
    lines = []
    for i, p in enumerate(params_of(tid)):
        lines.append(f"#define {p.name} (P[{i}]{swz[p.size]})")
    return "\n".join(lines) + "\n"


def fragment_source(tid: str) -> str:
    tid = normalize_id(tid)
    return _HEADER + _param_defines(tid) + TRANSITIONS[tid].body + _FOOTER


@lru_cache(maxsize=None)
def baked_fragment(tid: str) -> bytes:
    """qsb-compiled fragment shader for one transition (cached per process)."""
    from vmapper.render import shader_loader as sl
    return sl.bake(fragment_source(tid), "fragment")
