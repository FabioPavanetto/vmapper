#version 440
const float TAU_V = 6.28318530717959;
layout(location = 0) in vec2 position;   // canvas 0..1, y down
layout(location = 1) in vec2 uv;          // bbox 0..1
layout(location = 2) in vec4 attr;        // r, s, e, t
layout(location = 0) out vec2 vUv;
layout(location = 1) out vec4 vAttr;
layout(location = 2) out vec2 vCanvas;
layout(std140, binding = 0) uniform Xform {
    mat4 mvp;           // canvas(0..1) -> clip
    vec4 centerAspect;  // shape centre xy (canvas), canvas aspect w/h (z), perspective strength (w)
    vec4 rotation;      // rotation turns around x, y, z (w unused)
};
void main() {
    vUv = uv; vAttr = attr; vCanvas = position;
    vec2 c = centerAspect.xy;
    float aspect = max(centerAspect.z, 1e-4);
    // work in an aspect-corrected space centred on the shape so rotation is isotropic
    vec3 p = vec3((position.x - c.x) * aspect, position.y - c.y, 0.0);
    float ax = rotation.x * TAU_V, ay = rotation.y * TAU_V, az = rotation.z * TAU_V;
    float cx = cos(ax), sx = sin(ax);
    float cy = cos(ay), sy = sin(ay);
    float cz = cos(az), sz = sin(az);
    p = vec3(p.x, cx * p.y - sx * p.z, sx * p.y + cx * p.z);        // X
    p = vec3(cy * p.x + sy * p.z, p.y, -sy * p.x + cy * p.z);       // Y
    p = vec3(cz * p.x - sz * p.y, sz * p.x + cz * p.y, p.z);        // Z
    float w = 1.0 + p.z * centerAspect.w;
    vec2 q = vec2(p.x / aspect, p.y) / max(w, 0.05) + c;
    gl_Position = mvp * vec4(q, 0.0, 1.0);
}
