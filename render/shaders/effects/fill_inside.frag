// Fills from the centre outward up to `fillPercentage` of the radius (r: 0 centre -> 1 outline).
vec4 effect(vec2 uv) {
    float edge = clamp(fillPercentage, 0.0, 1.0);
    float soft = max(insideSmooth * 0.5, fwidth(R_));
    float a = 1.0 - smoothstep(edge - soft, edge + soft, R_);
    return vec4(insideColor.rgb, insideColor.a * a);
}
