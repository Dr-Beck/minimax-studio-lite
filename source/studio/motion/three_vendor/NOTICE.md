# FBX reader dependencies

- three.js 0.180.0: https://github.com/mrdoob/three.js, MIT license in `node_modules/three/LICENSE`. Only FBXLoader and its runtime dependencies are included.
- Node.js 24.21.0 Windows x64: https://nodejs.org/, distribution license and bundled dependency notices in `NODE-LICENSE`. The executable is bundled solely to run the FBX reader without a separate installation.
- The FBX loader is executed in a separate process with a time limit and bounded JavaScript heap. Texture loading is disabled. Geometry is parsed by three.js but is not used as motion data.

This experimental importer currently supports Mixamo-style bone names and the documented BVH name profile; it does not claim general FBX compatibility. A fixed 30 FPS sampling rate is currently used for FBX.
