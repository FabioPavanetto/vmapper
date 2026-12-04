<div align="center">

# vmapper

**Turn any wall, object or stage into a canvas of light.**
Open-source projection mapping and VJ software, written in Python.

<a href="https://paypal.me/FabioPav/2">
  <img src="https://img.shields.io/badge/☕_If_you_like_this_work-buy_me_a_coffee-ffb000?style=for-the-badge&logo=paypal&logoColor=white&labelColor=003087" alt="If you like this work, buy me a coffee" />
</a>

<br/><br/>

<a href="https://github.com/FabioPavanetto/vmapper/releases/latest">
  <img src="https://img.shields.io/badge/Download-macOS_app-39c0ff?style=for-the-badge&logo=apple&logoColor=white" alt="Download the macOS app" />
</a>

<br/><br/>

![vmapper screenshot](docs/screenshot.png)

</div>

---

## Why vmapper?

You point a projector at something real: a building, a stage set, a pile of boxes. vmapper lets you **draw shapes on top of it, fill them with animated effects, and play them in sync with music**. No coding and no rendering farm. Everything plays live on the GPU.

- 🎯 **Map fast.** Frame the surface with your camera, press *Detect objects*, and every surface becomes its own shape, already filled with its real colour.
- 🎨 **Fill with life.** Stripes, hypnotic rings, mosaics, gradients, snakes, borders, materials, videos, live cameras and GLSL shaders.
- 🎵 **Play to the beat.** Sequences, a cue timeline, audio tracks, BPM sync and audio-reactive parameters.
- 📽️ **Project anywhere.** Full-screen output on any display, mesh warp, soft-edge blending, and a real-world scene size in centimetres.
- 🎬 **Share it.** Export the show as an MP4 video (with sound) or a still image.

---

## Features

### 🔷 Shapes and mapping
- Rectangle, ellipse, triangle, free **bezier pen** and **warp grid** tools.
- Every point has **corner / symmetric / asymmetric** bezier handles, grids included (rounded corners, curved grid lines).
- Drag an outer grid corner to **corner-pin** the whole grid. Shift / Cmd resize any object proportionally or freely.
- **Magnet snap and point welding**: glue the corners of neighbouring shapes together.
- **Scene rectangle**: the real-world area (in cm) you are mapping. Zoom, fit, centre and deform it. Objects inside follow it, and the output can be clipped to it.
- **Layers and groups** with blend modes, opacity, lock and visibility. Multiple **maps** per project, exportable as `.vmmap` files.

### ✨ Automatic object detection
- Use a **background image or a live camera** as a tracing reference, placed inside the scene rectangle. Distort the rectangle to line it up with reality.
- **Detect objects**: finds the main surfaces of the picture by edges, brightness or colour, with a live preview and tuning sliders.
- Each surface becomes a **separate object**, filled automatically with its **dominant colour**.
- **Merge** several objects into one, or **Split** a shape along a line (or a grid into its cells).

### 🌈 Effects
- 28 built-in effects across categories: **Colour, Fill, Border, Line, Structure, Snake, Rotation, Media and Material**.
- Every parameter is **animatable**: sine, triangle, square, saw, noise or **audio-reactive** (bass / mid / high), in seconds or in beats.
- **Duplications**: concentric copies of any effect.
- **Rotation** in 3D (X / Y / Z) with perspective, spinning in sync with the tempo.
- **PBR materials** (wood, metal, stone, fabric…) with weight, roughness and finish. Drop material folders into `render/materials/` (see *Materials* below).
- **ISF / GLSL shaders**: use generators and filters per shape, or chain them as **master shaders** over the whole output. Import your own.

### 🎞️ Media
- A **media library** in the Sources panel: images, videos, cameras, plus **NDI** and **Syphon** inputs. They list the senders found on your network / Mac, so you pick one and press *Use* (works with OBS, vMix, Resolume, TouchDesigner…).
- **Collect media files**: copies everything a project uses into one folder, so the project becomes portable.

### ⏱️ Show control
- A **Sequencer** grid of sequences, each one a full look. Sequences can be copied, tagged with colours and kept as drafts.
- 63 **transitions** with adjustable parameters and a live preview.
- A **Timeline** with cues (play, pause, stop, jump), loop, pause opacity and a timeline audio track with waveform.
- **Per-sequence audio** that starts when the sequence plays.
- **Autopilot**: plays sequences automatically by time, beats or end of media.
- **Audio analysis** (FFT bass / mid / high bands), **tap tempo** and BPM.
- **MIDI, OSC and Art-Net** control.

### 📽️ Output
- Full-screen or windowed output on any screen, with **identify displays**.
- **Mesh warp** and **soft-edge blending** for curved surfaces and multi-projector setups.
- **Export as video** (MP4, H.264 + AAC, with the timeline and sequence audio mixed in), or **as an image**. Only what lies inside the scene rectangle is exported.

### 🛟 Comfortable to work with
- Unlimited **undo / redo**, automatic backups and autosave.
- Dark, dockable interface: Layers, Properties, Effects / Sources / Shaders, Sequencer, Timeline, Audio.

---

## Download and play

No Python, no terminal. Just download the app and start mapping.

1. Go to the [**Releases**](https://github.com/FabioPavanetto/vmapper/releases/latest) page and download `vmapper-1.0.0-macos-arm64.zip`.
2. Unzip it and drag **vmapper.app** into your *Applications* folder.
3. The first time, **right-click › Open** (then *Open* again). The app is not notarized by Apple yet, so a plain double-click is blocked once.
   If macOS still refuses, run: `xattr -dr com.apple.quarantine /Applications/vmapper.app`

> The ready-made app is for **macOS 12+ on Apple Silicon** (M1 or later). On Intel Macs, Linux or Windows, install from source (below).
> PBR materials are not bundled. See *Materials* below.

---

## Installation from source

### Requirements
- **Python 3.11+**
- A GPU with Metal, Vulkan, Direct3D or OpenGL support
- Developed and tested on **macOS** (Apple Silicon). Linux and Windows should work through Qt, but are not tested yet.

### Quick start

```bash
git clone https://github.com/FabioPavanetto/vmapper.git
cd vmapper
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[vision]"         # core app + object detection / merge / split
vmapper                            # or: python -m vmapper.app
```

NDI and Syphon (macOS) input are installed with the app: no extra runtime to download.

### Optional extras

| Extra    | Command                            | Enables                                   |
|----------|------------------------------------|-------------------------------------------|
| `vision` | `pip install -e ".[vision]"`       | Detect objects, Merge, Split (OpenCV)     |
| `midi`   | `pip install -e ".[midi]"`         | MIDI control (python-rtmidi)              |

### Materials

PBR textures are large, so they are not stored in the repository or bundled in the app. Put each material in its own folder:

- **app download:** `~/Library/Application Support/vmapper/materials/<name>/`
- **from source:** `render/materials/<name>/`

Name the maps `<name>-albedo.png`, `<name>-ao.png`, `<name>-normal-ogl.png`, `<name>-roughness.png`, `<name>-metallic.png`, `<name>-height.png` and `<name>-preview.png`. Only the albedo map is required. They appear in *Properties › Texture*. Imported ISF shaders go to the same `vmapper` folder (in `user_effects/`) in the app.

> On macOS the first time you use a camera, the system asks for permission for your terminal / Python. Allow it in *System Settings › Privacy & Security › Camera*.

---

## Your first mapping in 5 minutes

1. **Set the scene.** Click the green *Scene size* button, enter the real size of your surface in cm, and drag the green corners over it.
2. **Frame it.** *View › Image Settings…*: pick a photo, or choose **Camera** and select the camera pointed at the surface.
3. **Detect.** Press the blue **Detect objects** button (top right), tune the sliders, then *Create objects*.
4. **Fill.** Select an object and pick effects in the *Effects* panel. Animate any parameter to the beat.
5. **Play.** *Output › Fullscreen* and pick the projector's screen, then build sequences and cues on the Timeline.
6. **Share.** *File › Export As Video…* to record the show.

---

## Project layout

```
app.py       entry point (vmapper.app:main)
core/        model, geometry, animation, playback, audio, vision
render/      GPU scene renderer (QRhi), shaders, effects, transitions, exporter
ui/          main window, canvas, panels, dialogs
io/          MIDI, OSC, Art-Net
```

---

<div align="center">

**Made with ❤️ and a lot of coffee.**
If vmapper lights up your project, [☕ buy me a coffee](https://paypal.me/FabioPav/2).

</div>
