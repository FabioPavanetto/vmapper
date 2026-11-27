// A comet of length `length` chasing around the outline, fading along its tail.
vec4 effect(vec2 uv) {
    float border = bandAA(1.0 - R_, 0.0, max(thickness, 1e-4));
    float head = fract(time * speed);
    float behind = fract(head - S_);          // 0 at head, grows backwards
    float len = clamp(length, 0.001, 1.0);
    float tail = 1.0 - smoothstep(0.0, len, behind);
    return vec4(color.rgb, color.a * border * tail);
}
