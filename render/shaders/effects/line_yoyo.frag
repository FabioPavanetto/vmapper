// Each edge's line is tied to its start (E_ = 0): it extends out to the other end,
// then fully retracts, then repeats -- like a yoyo going down and coming back up.
vec4 effect(vec2 uv) {
    float edgeBand = bandAA(1.0 - R_, 0.0, max(linesThickness, 1e-4));
    float cyc = fract(time * linesSpeed);
    float len = cyc < 0.5 ? (cyc * 2.0) : (1.0 - (cyc - 0.5) * 2.0);
    float seg = fillBelow(E_, len);
    return vec4(linesColor.rgb, linesColor.a * edgeBand * seg);
}
