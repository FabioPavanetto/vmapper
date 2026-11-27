// Every edge gets its own dash that bounces back and forth between the edge's two
// ends (E_ is the 0..1 position along the current edge, from surface.vert's vAttr).
vec4 effect(vec2 uv) {
    float edgeBand = bandAA(1.0 - R_, 0.0, max(linesThickness, 1e-4));
    float pingpong = abs(fract(time * linesSpeed * 0.5) * 2.0 - 1.0);
    float halfLen = clamp(linesLength, 0.0, 1.0) * 0.5;
    float d = abs(E_ - pingpong);
    float aa = max(fwidth(E_), 1e-4);
    float seg = 1.0 - smoothstep(halfLen, halfLen + aa, d);
    return vec4(linesColor.rgb, linesColor.a * edgeBand * seg);
}
