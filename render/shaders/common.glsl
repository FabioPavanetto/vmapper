// vmapper common fragment helpers (original work).
// Shape-space varyings provided by surface.vert:
//   vUv     bbox-normalised 0..1
//   vAttr   = (r: 0 centre -> 1 outline, s: perimeter 0..1, e: along current edge 0..1, t: triangle index 0..1)
//   vCanvas canvas position 0..1
// Params block provides: time (beats), mainOpacity, resolution.
const float PI = 3.14159265358979;
const float TAU = 6.28318530717959;
#define R_ vAttr.x
#define S_ vAttr.y
#define E_ vAttr.z
#define T_ vAttr.w

float hash11(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float hash21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

float valueNoise(float x) {
    float i = floor(x), f = fract(x);
    float u = f * f * (3.0 - 2.0 * f);
    return mix(hash11(i), hash11(i + 1.0), u);
}

vec2 rotateAround(vec2 p, vec2 c, float turns) {
    float a = turns * TAU, s = sin(a), co = cos(a);
    p -= c;
    return vec2(co * p.x - s * p.y, s * p.x + co * p.y) + c;
}

// antialiased "x below edge": 1 when x < edge, smoothed across a screen-space pixel.
float fillBelow(float x, float edge) {
    float aa = max(fwidth(x), 1e-4);
    return 1.0 - smoothstep(edge - aa, edge + aa, x);
}
float bandAA(float x, float lo, float hi) {
    float aa = max(fwidth(x), 1e-4);
    return smoothstep(lo - aa, lo + aa, x) * (1.0 - smoothstep(hi - aa, hi + aa, x));
}

// position along a direction given in turns (0 = left->right), normalised to 0..1 over the bbox.
float alongAngle(vec2 uv, float turns) {
    vec2 d = vec2(cos(turns * TAU), sin(turns * TAU));
    float lo = min(0.0, d.x) + min(0.0, d.y);
    float hi = max(0.0, d.x) + max(0.0, d.y);
    return (dot(uv, d) - lo) / max(hi - lo, 1e-5);
}

vec4 writeFragment(vec4 color) { return vec4(color.rgb, clamp(color.a, 0.0, 1.0) * mainOpacity); }
