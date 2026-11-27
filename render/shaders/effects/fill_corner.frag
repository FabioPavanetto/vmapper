// Tiles grow from each bbox corner towards the middle (complement of Inside, which
// grows from the shape's own centre).
vec4 effect(vec2 uv) {
    float d0 = length(uv - vec2(0.0, 0.0));
    float d1 = length(uv - vec2(1.0, 0.0));
    float d2 = length(uv - vec2(0.0, 1.0));
    float d3 = length(uv - vec2(1.0, 1.0));
    float d = min(min(d0, d1), min(d2, d3));
    float t = clamp(d / 0.70710678, 0.0, 1.0);   // normalise by corner-to-centre distance
    float edge = clamp(fillPercentage, 0.0, 1.0);
    float soft = max(cornerSmooth * 0.5, fwidth(t));
    float a = 1.0 - smoothstep(edge - soft, edge + soft, t);
    return vec4(cornerColor.rgb, cornerColor.a * a);
}
