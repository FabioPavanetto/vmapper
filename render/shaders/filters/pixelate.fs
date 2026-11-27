/*{
  "DESCRIPTION": "Blocky pixelation mosaic",
  "CATEGORIES": ["Stylize"],
  "INPUTS": [
    {"NAME": "inputImage", "TYPE": "image"},
    {"NAME": "blockSize", "TYPE": "float", "DEFAULT": 0.02, "MIN": 0.002, "MAX": 0.1, "LABEL": "Block size"}
  ]
}*/
// Original clean-room filter.
void main() {
    vec2 uv = isf_FragNormCoord;
    vec2 b = vec2(max(blockSize, 0.002));
    vec2 snapped = floor(uv / b) * b + b * 0.5;
    gl_FragColor = IMG_NORM_PIXEL(inputImage, snapped);
}
