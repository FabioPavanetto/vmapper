// Per-triangle sparkle: each outline triangle twinkles on its own phase.
vec4 effect(vec2 uv) {
    float seed = hash11(floor(T_ * 256.0) + 1.0);
    float tw = 0.5 + 0.5 * sin((time * mosaicSparkleFrequency + seed) * TAU);
    return vec4(mosaicColor.rgb, mosaicColor.a * tw);
}
