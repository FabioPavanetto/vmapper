/*{
  "DESCRIPTION": "CRT-style scanlines with a slight red-channel offset",
  "CATEGORIES": ["Stylize"],
  "INPUTS": [
    {"NAME": "inputImage", "TYPE": "image"},
    {"NAME": "lineCount", "TYPE": "float", "DEFAULT": 240.0, "MIN": 20.0, "MAX": 800.0, "LABEL": "Lines"},
    {"NAME": "strength", "TYPE": "float", "DEFAULT": 0.4, "MIN": 0.0, "MAX": 1.0, "LABEL": "Strength"}
  ]
}*/
// Original clean-room filter.
void main() {
    vec2 uv = isf_FragNormCoord;
    vec4 c = IMG_NORM_PIXEL(inputImage, uv);
    float line = sin(uv.y * lineCount * PI) * 0.5 + 0.5;
    float shade = mix(1.0, line, clamp(strength, 0.0, 1.0));
    vec4 rOff = IMG_NORM_PIXEL(inputImage, uv + vec2(0.0015, 0.0));
    vec3 rgb = vec3(mix(c.r, rOff.r, 0.5), c.g, c.b);
    gl_FragColor = vec4(rgb * shade, c.a);
}
