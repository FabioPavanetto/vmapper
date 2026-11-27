// Parallel stripes across the shape; `width` is the duty cycle, `spacing` sets the period.
vec4 effect(vec2 uv) {
    float period = mix(0.02, 0.5, clamp(spacing, 0.0, 1.0));   // bbox fraction per stripe
    float x = alongAngle(uv, angle) / period + time * speed;
    float phase = fract(x);
    float duty = clamp(width, 0.0, 1.0);
    float inside = bandAA(phase, 0.0, duty) + bandAA(phase + 1.0, 1.0, 1.0 + duty);
    return vec4(inColor.rgb, inColor.a * clamp(inside, 0.0, 1.0));
}
