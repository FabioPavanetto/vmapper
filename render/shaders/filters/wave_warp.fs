/*{
  "DESCRIPTION": "Animated sine-wave UV displacement",
  "CATEGORIES": ["Distortion"],
  "INPUTS": [
    {"NAME": "inputImage", "TYPE": "image"},
    {"NAME": "amount", "TYPE": "float", "DEFAULT": 0.02, "MIN": 0.0, "MAX": 0.1, "LABEL": "Amount"},
    {"NAME": "frequency", "TYPE": "float", "DEFAULT": 8.0, "MIN": 1.0, "MAX": 40.0, "LABEL": "Frequency"},
    {"NAME": "speed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 5.0, "LABEL": "Speed"}
  ]
}*/
// Original clean-room filter.
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 offs = vec2(sin(uv.y * frequency + TIME * speed),
                     cos(uv.x * frequency + TIME * speed)) * amount;
    gl_FragColor = IMG_NORM_PIXEL(inputImage, clamp(uv + offs, 0.0, 1.0));
}
