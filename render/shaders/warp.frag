#version 440
layout(location = 0) in vec2 vUv;
layout(location = 0) out vec4 fragColor;
layout(binding = 0) uniform sampler2D scene;
layout(std140, binding = 1) uniform WarpParams {
    vec4 softEdge;     // L, R, T, B feather widths (0..0.5)
    vec4 gamma;        // x = soft-edge gamma
};
float edgeFeather(float x, float w) {
    if (w <= 0.0) return 1.0;
    return clamp(x / w, 0.0, 1.0);
}
void main() {
    vec4 c = texture(scene, vUv);
    float a = 1.0;
    a *= edgeFeather(vUv.x, softEdge.x);           // left
    a *= edgeFeather(1.0 - vUv.x, softEdge.y);     // right
    a *= edgeFeather(vUv.y, softEdge.z);           // top
    a *= edgeFeather(1.0 - vUv.y, softEdge.w);     // bottom
    a = pow(a, max(gamma.x, 0.01));
    fragColor = vec4(c.rgb * a, c.a * a);
}
