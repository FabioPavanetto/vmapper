// Stroke along the outline. Distance from the outline is (1 - r); thickness in r units.
vec4 effect(vec2 uv) {
    float d = 1.0 - R_;                       // 0 at outline -> 1 at centre
    float start = clamp(innerOffset, 0.0, 0.95);
    float a = bandAA(d, start, start + max(borderThickness, 1e-4));
    return vec4(borderColor.rgb, borderColor.a * a);
}
