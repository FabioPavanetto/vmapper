// Two-colour gradient. mode 0 linear, 1 mirror, 2 radial, 3 angular, 4 diamond.
vec4 effect(vec2 uv) {
    float t;
    if (gradientMode == 2) {
        t = clamp(length((uv - 0.5) * 2.0), 0.0, 1.0);          // radial from centre
    } else if (gradientMode == 3) {
        t = fract(atan(uv.y - 0.5, uv.x - 0.5) / TAU + gradientAngle);  // angular
    } else if (gradientMode == 4) {
        t = clamp((abs(uv.x - 0.5) + abs(uv.y - 0.5)) * 2.0, 0.0, 1.0);  // diamond (L1 norm)
    } else {
        t = alongAngle(uv, gradientAngle);
        if (gradientMode == 1) t = 1.0 - abs(2.0 * t - 1.0);    // mirror
    }
    float split = clamp(colorsProportion, 0.001, 0.999);
    float m = t < split ? (t / split) * 0.5 : 0.5 + (t - split) / (1.0 - split) * 0.5;
    return mix(gradientColor1, gradientColor2, m);
}
