// Soft pulsing glow radiating from the centre.
vec4 effect(vec2 uv) {
    float n = float(max(waves, 1));
    float g = 0.5 + 0.5 * sin((R_ * n - time * speed) * TAU);
    g = pow(g, mix(8.0, 1.0, clamp(thickness, 0.0, 1.0)));
    return vec4(color.rgb, color.a * g);
}
