// Fills with one of two plain colours, flipping between them at random intervals
// (hashed step index) at roughly `changeSpeed` steps per second.
vec4 effect(vec2 uv) {
    float step_i = floor(time * changeSpeed);
    float r = hash11(step_i);
    return r < 0.5 ? randomColor1 : randomColor2;
}
