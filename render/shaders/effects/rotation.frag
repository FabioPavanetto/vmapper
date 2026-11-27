// Rotation has no colour of its own: it's a 3D (X/Y/Z turns + perspective) geometry
// transform applied directly to this shape's vertex xform by scene_view.py
// (_rotation_params), which makes every other active effect's draw follow the
// motion -- exactly like the reference app's "it affects the content of your
// faces" description. This fragment is never actually invoked: "rotation" is
// excluded from the draw list in _active_effects(); the JSON descriptor exists
// only so the Effects panel shows a Rotation category with rotX/rotY/rotZ/
// perspective parameter rows via the normal Effect/AnimParam machinery.
vec4 effect(vec2 uv) {
    return vec4(0.0);
}
