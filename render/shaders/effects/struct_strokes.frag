// Concentric strokes travelling from centre to outline (radial structure).
vec4 effect(vec2 uv) {
    float n = float(max(strokes, 1));
    float wave = fract(R_ * n - time * speed);
    float a = bandAA(wave, 0.0, clamp(thickness, 0.0, 1.0));
    return vec4(color.rgb, color.a * a);
}
