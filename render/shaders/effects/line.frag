// A dash travelling around the outline. s is the perimeter position 0..1.
vec4 effect(vec2 uv) {
    float border = bandAA(1.0 - R_, 0.0, max(linesThickness, 1e-4));
    float n = float(max(linesDashesNumber, 1));
    float travel = fract(S_ * n - time * linesRevolutionFrequency);
    float seg = bandAA(travel, 0.0, clamp(linesLength, 0.0, 1.0));
    return vec4(linesColor.rgb, linesColor.a * border * seg);
}
