// 3D Texture material: tiled albedo (ambient occlusion pre-multiplied on the CPU) plus a
// soft fake specular sheen driven by roughness / metallic finish.
vec4 effect(vec2 uv) {
    vec2 c = vec2(vCanvas.x * 1.7778, vCanvas.y) * tiles;
    vec3 albedo = texture(source, fract(c)).rgb;   // sampler clamps, so wrap by hand
    float gloss = (1.0 - roughness);
    float sheen = gloss * gloss * smoothstep(0.55, 0.0, distance(uv, vec2(0.3, 0.25)));
    vec3 spec = mix(vec3(1.0), albedo * 1.6, metallic) * sheen * (0.35 + 0.5 * metallic);
    vec3 base = mix(albedo, albedo * albedo * 1.3, metallic * 0.6);
    return vec4(clamp((base + spec) * weight, 0.0, 1.0), 1.0);
}
