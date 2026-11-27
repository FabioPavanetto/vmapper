// Fills from the outline inward (complement of Inside).
vec4 effect(vec2 uv) {
    float edge = 1.0 - clamp(fillPercentage, 0.0, 1.0);
    float soft = max(outsideSmooth * 0.5, fwidth(R_));
    float a = smoothstep(edge - soft, edge + soft, R_);
    return vec4(outsideColor.rgb, outsideColor.a * a);
}
