// Two independent layers of parallel stripes (own colour/width/spacing/angle/speed
// each), composited with the second layer over the first.
float stripeAlpha(vec2 uv, float widthP, float spacing, float angle, float speed) {
    float period = mix(0.02, 0.5, clamp(spacing, 0.0, 1.0));
    float x = alongAngle(uv, angle) / period + time * speed;
    float phase = fract(x);
    float duty = clamp(widthP, 0.0, 1.0);
    float inside = bandAA(phase, 0.0, duty) + bandAA(phase + 1.0, 1.0, 1.0 + duty);
    return clamp(inside, 0.0, 1.0);
}

vec4 effect(vec2 uv) {
    float a1 = stripeAlpha(uv, dsWidth1, dsSpacing1, dsAngle1, dsSpeed1) * dsColor1.a;
    float a2 = stripeAlpha(uv, dsWidth2, dsSpacing2, dsAngle2, dsSpeed2) * dsColor2.a;
    vec3 rgb = mix(dsColor1.rgb, dsColor2.rgb, a2);
    float a = a1 + a2 * (1.0 - a1);
    return vec4(rgb, a);
}
