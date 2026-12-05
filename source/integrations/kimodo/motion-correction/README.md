# MotionCorrection for Windows x64 / CPython 3.12

`_motion_correction.cp312-win_amd64.pyd` is the locally built NVIDIA Kimodo
MotionCorrection extension from the existing Kimodo installation. Its 27 C++
source files match Kimodo revision `e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954`;
`source-sha256.json` is used when adapting another installation so an incompatible
source tree is replaced by the reviewed upstream revision. The exact historical
compiler invocation is not recorded. The extension and accompanying Python
wrappers are covered by the adjacent NVIDIA Apache-2.0 `LICENSE`.

The three Microsoft Visual C++ runtime DLLs were copied from this Studio's
existing `runtime/python` distribution, not from System32. They retain their
Microsoft redistribution terms and are not licensed under Apache-2.0; see the
adjacent `PYTHON-RUNTIME-LICENSE.txt` ("Microsoft Visual C Runtime Library") and
the Studio distribution's third-party notices. The extension imports `MSVCP140.dll`,
`VCRUNTIME140.dll` and `VCRUNTIME140_1.dll`. The package is for Windows x64 and
Python 3.12 only; other platforms and interpreter versions need a different build.

`run_test.py` is NVIDIA's CPU correction example from the same revision. Studio
runs it with CUDA disabled during installation before reporting completion.
