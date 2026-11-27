// Concentric rings pulsing outward from the shape centre, alternating filled/empty.
vec4 effect(vec2 uv) {
    float d = length(uv - 0.5) * 2.0;
    float rings = max(float(hypnoticRings), 1.0);
    float wave = fract(d * rings - time * hypnoticSpeed);
    float a = bandAA(wave, 0.0, 0.5);
    return vec4(hypnoticColor.rgb, hypnoticColor.a * a);
}
