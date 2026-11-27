// A tile swept in from one side of each face, independently: uses the shape's own
// bbox-normalised uv, so every face in the group has its own tile/phase.
vec4 effect(vec2 uv) {
    float t = alongAngle(uv, swipeAngle);
    float edge = fract(time * swipeSpeed);
    float soft = max(swipeSmooth * 0.5, fwidth(t));
    float a = 1.0 - smoothstep(edge - soft, edge + soft, t);
    return vec4(swipeColor.rgb, swipeColor.a * a);
}
