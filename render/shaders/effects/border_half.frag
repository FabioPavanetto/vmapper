// Shows one out of two perimeter segments at a time, alternating which half is lit.
// The perimeter is divided into `segments` equal arcs (not the shape's actual edges,
// which aren't available to a fragment shader) rather than literal polygon edges.
vec4 effect(vec2 uv) {
    float d = 1.0 - R_;
    float start = clamp(innerOffset, 0.0, 0.95);
    float ring = bandAA(d, start, start + max(borderThickness, 1e-4));
    float n = float(max(segments, 2));
    float seg = floor(S_ * n);
    float phase = mod(floor(time * speed), 2.0);
    float on = mod(seg + phase, 2.0) < 1.0 ? 1.0 : 0.0;
    return vec4(borderColor.rgb, borderColor.a * ring * on);
}
