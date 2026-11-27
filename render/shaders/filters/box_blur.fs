/*{
  "DESCRIPTION": "Simple 5x5 box blur",
  "CATEGORIES": ["Blur"],
  "INPUTS": [
    {"NAME": "inputImage", "TYPE": "image"},
    {"NAME": "radius", "TYPE": "float", "DEFAULT": 0.003, "MIN": 0.0, "MAX": 0.02, "LABEL": "Radius"}
  ]
}*/
// Original clean-room filter (vmapper's own code, not a copy of any bundled shader).
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 sum = vec4(0.0);
    float n = 0.0;
    for (int x = -2; x <= 2; x++) {
        for (int y = -2; y <= 2; y++) {
            sum += IMG_NORM_PIXEL(inputImage, uv + vec2(float(x), float(y)) * radius);
            n += 1.0;
        }
    }
    gl_FragColor = sum / n;
}
