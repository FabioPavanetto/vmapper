// A stepped (quantised) diagonal reveal, giving a staircase silhouette.
vec4 effect(vec2 uv) {
    float diag = (uv.x + uv.y) * 0.5;
    float steps = max(float(stairSteps), 1.0);
    float stepped = floor(diag * steps) / steps;
    float edge = fract(time * stairSpeed);
    float aa = max(fwidth(stepped), 1e-4);
    float a = 1.0 - smoothstep(edge - aa, edge + aa, stepped);
    return vec4(stairColor.rgb, stairColor.a * a);
}
