/*{
  "DESCRIPTION": "vmapper example plasma (original, ISF format)",
  "CREDIT": "vmapper",
  "CATEGORIES": ["generative"],
  "INPUTS": [
    { "NAME": "speed", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.0, "MAX": 4.0 },
    { "NAME": "scale", "TYPE": "float", "DEFAULT": 6.0, "MIN": 1.0, "MAX": 20.0 },
    { "NAME": "tint", "TYPE": "color", "DEFAULT": [0.2, 0.6, 1.0, 1.0] }
  ]
}*/
void main() {
    vec2 p = isf_FragNormCoord * scale;
    float t = TIME * speed;
    float v = sin(p.x + t) + sin(p.y + t) + sin(p.x + p.y + t) + sin(length(p) + t);
    v *= 0.25;
    vec3 col = 0.5 + 0.5 * cos(vec3(0.0, 2.0, 4.0) + v * 3.14159);
    gl_FragColor = vec4(col * tint.rgb, 1.0);
}
