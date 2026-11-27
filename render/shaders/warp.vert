#version 440
layout(location = 0) in vec2 dest;   // destination position in output 0..1 (y down)
layout(location = 1) in vec2 uv;      // source uv into the scene texture 0..1
layout(location = 0) out vec2 vUv;
void main() {
    vUv = uv;
    // output 0..1 (y down) -> clip (-1..1, y up)
    gl_Position = vec4(dest.x * 2.0 - 1.0, 1.0 - dest.y * 2.0, 0.0, 1.0);
}
