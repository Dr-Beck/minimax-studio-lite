# Motion import CPU checks

Run with the already prepared Kimodo Python environment; no packages are installed. Set `MOCAP_FIXTURES` to a writable test directory containing these external files:

- `Samba Dancing.fbx`, https://github.com/mrdoob/three.js/blob/dev/examples/models/fbx/Samba%20Dancing.fbx
- `maya-textured.fbx`, downloaded from https://github.com/ufbx/ufbx/blob/main/data/maya_textured_cube_7500_ascii.fbx
- `native77.npz`, `soma-t.bvh` and `soma-seed.bvh`, generated together for a numerical round trip using Kimodo's exporter. Their source motion is the Kimodo demo; use the same first 20 frames for both BVH exports.

These third-party test fixtures are not part of this source tree; verify their redistribution rights separately. The Kimodo source beside the interpreter's environment must contain its original `kimodo/assets/demo/examples/kimodo-soma-rp/06_root_waypoints/motion.npz`.

From a PowerShell session, set `$env:MOCAP_FIXTURES` to the fixtures directory, then run each command with the actual Kimodo interpreter path:

```powershell
& $kimodoPython -B tests/test_mocap_native.py
& $kimodoPython -B tests/test_mocap_timing.py
& $kimodoPython -B tests/test_mocap_pose_worker.py
& $kimodoPython -B tests/test_mocap_converter_contract.py
& $kimodoPython -B tests/test_mocap_soma_bvh.py
```

The contract check makes a temporary modified copy of the textured FBX, strips embedded images, and points image records at a loopback URL. The reader reports that it discarded the image loads; no image loader or fetch is invoked. It also checks rejection of an unknown skeleton and discovery of the one usable Samba take. These are CPU checks, not a visual, GPU, H3, or clean-install acceptance test. The BVH round trip is not an independent external sample.
