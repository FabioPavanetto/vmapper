#version 440
layout(location = 0) in vec2 vUv;
layout(location = 0) out vec4 fragColor;
layout(binding = 0) uniform sampler2D scene;
layout(std140, binding = 1) uniform WarpParams {
    vec4 softEdge;     // L, R, T, B feather widths (0..0.5)
    vec4 gamma;        // x = soft-edge gamma
    vec4 quadA;        // scene rectangle corners 0, 1 (source uv) -- projection clip
    vec4 quadB;        // corners 2, 3
    vec4 clipOn;       // x > 0.5: show only what is inside the quad
};
bool insideQuad(vec2 p) {
    vec2 q[4] = vec2[4](quadA.xy, quadA.zw, quadB.xy, quadB.zw);
    bool inside = false;
    for (int i = 0, j = 3; i < 4; j = i++) {
        if (((q[i].y > p.y) != (q[j].y > p.y)) &&
            (p.x < (q[j].x - q[i].x) * (p.y - q[i].y) / (q[j].y - q[i].y) + q[i].x))
            inside = !inside;
    }
    return inside;
}
float edgeFeather(float x, float w) {
    if (w <= 0.0) return 1.0;
    return clamp(x / w, 0.0, 1.0);
}
void main() {
    vec4 c = texture(scene, vUv);
    if (clipOn.x > 0.5 && !insideQuad(vUv)) c = vec4(0.0, 0.0, 0.0, 1.0);   // off the surface: black
    float a = 1.0;
    a *= edgeFeather(vUv.x, softEdge.x);           // left
    a *= edgeFeather(1.0 - vUv.x, softEdge.y);     // right
    a *= edgeFeather(vUv.y, softEdge.z);           // top
    a *= edgeFeather(1.0 - vUv.y, softEdge.w);     // bottom
    a = pow(a, max(gamma.x, 0.01));
    fragColor = vec4(c.rgb * a, c.a * a);
}
