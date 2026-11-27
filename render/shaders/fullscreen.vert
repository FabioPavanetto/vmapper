#version 440
// Trivial full-screen-quad vertex shader for Master Shader passes: the quad is
// already in clip space, no transform needed. Still writes vUv/vAttr/vCanvas so
// the fragment side can go through the normal build_fragment_source() wrapper
// (same Effect/uniform-block/ISF convention as every other effect).
layout(location = 0) in vec2 position;  // clip space -1..1
layout(location = 1) in vec2 uv;        // 0..1
layout(location = 0) out vec2 vUv;
layout(location = 1) out vec4 vAttr;
layout(location = 2) out vec2 vCanvas;
void main() {
    vUv = uv;
    vAttr = vec4(0.0);
    vCanvas = uv;
    gl_Position = vec4(position, 0.0, 1.0);
}
