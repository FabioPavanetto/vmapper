// Draws the triangulation: outline + the two spokes of every centre-fan triangle.
vec4 effect(vec2 uv) {
    float th = clamp(thickness, 0.0, 1.0) * 0.15 + 0.004;
    float outline = 1.0 - smoothstep(1.0 - th, 1.0, R_);     // near outline
    outline = 1.0 - outline;
    float spoke = min(bandAA(E_, 0.0, th), 1.0) + bandAA(E_, 1.0 - th, 1.0);
    float a = max(smoothstep(1.0 - th, 1.0, R_), clamp(spoke, 0.0, 1.0));
    return vec4(color.rgb, color.a * a);
}
