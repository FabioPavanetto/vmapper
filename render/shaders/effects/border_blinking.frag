// Same ring as Border/Basic, but it alternates between shown and hidden ("blinking").
vec4 effect(vec2 uv) {
    float d = 1.0 - R_;
    float start = clamp(innerOffset, 0.0, 0.95);
    float a = bandAA(d, start, start + max(borderThickness, 1e-4));
    float on = step(0.5, fract(time * blinkSpeed));
    return vec4(borderColor.rgb, borderColor.a * a * on);
}
