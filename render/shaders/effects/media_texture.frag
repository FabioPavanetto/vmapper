// Samples the bound media texture over the shape bounding box, with a crop window.
vec4 effect(vec2 uv) {
    vec2 c = vec2(cropX, cropY) + uv * vec2(cropW, cropH);
    vec4 t = texture(source, c);
    return t * tint;
}
