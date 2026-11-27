// A single band travels from the centre to the outline and back ("round trip"),
// unlike Strokes' several concentric waves all moving the same direction.
vec4 effect(vec2 uv) {
    float cyc = fract(time * speed);
    float pos = cyc < 0.5 ? (cyc * 2.0) : (1.0 - (cyc - 0.5) * 2.0);   // 0 -> 1 -> 0
    float a = fillBelow(abs(R_ - pos), max(thickness, 1e-4) * 0.5);
    return vec4(color.rgb, color.a * a);
}
