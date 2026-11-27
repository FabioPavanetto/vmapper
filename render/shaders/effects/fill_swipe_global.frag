// A single tile swept across the whole canvas: uses vCanvas (shared position space),
// not the shape's own uv, so every face in the group shares one tile/phase.
vec4 effect(vec2 uv) {
    float t = alongAngle(vCanvas, swipeAngle);
    float edge = fract(time * swipeSpeed);
    float soft = max(swipeSmooth * 0.5, fwidth(t));
    float a = 1.0 - smoothstep(edge - soft, edge + soft, t);
    return vec4(swipeColor.rgb, swipeColor.a * a);
}
