// Shows one out of four perimeter segments at a time, stepping through them as the
// perimeter position S_ increases (i.e. clockwise if the shape was drawn clockwise).
vec4 effect(vec2 uv) {
    float d = 1.0 - R_;
    float start = clamp(innerOffset, 0.0, 0.95);
    float ring = bandAA(d, start, start + max(borderThickness, 1e-4));
    float n = float(max(segments, 4));
    float seg = floor(S_ * n);
    float group = mod(seg, 4.0);
    float phase = mod(floor(time * speed), 4.0);
    float on = group == phase ? 1.0 : 0.0;
    return vec4(borderColor.rgb, borderColor.a * ring * on);
}
