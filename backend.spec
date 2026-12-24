# GTA 6 Club ships on Windows 10/11, where UCRT is an OS component. MSVC runtime
# is checked by the native desktop host before the Python service is started.
from pathlib import Path
import sys
import sysconfig

root = Path(SPECPATH)
sys.path.insert(0, str(root))
from tools.build_native import NATIVE_MODULES
native_root = Path(workpath).parents[1] / "native"
suffix = sysconfig.get_config_var("EXT_SUFFIX")
compiled = []
for name in NATIVE_MODULES:
    rel = name.replace(".", "/") + suffix
    source = native_root / rel
    if not source.is_file():
        raise ValueError("Build the native controllers with build.ps1 first: " + rel)
    compiled.append((rel, str(source), "EXTENSION"))

analysis = Analysis(["desktop/service_main.py", "bridge.py"], pathex=[str(root)], binaries=[("vendor/iroh/iroh_ffi.dll", "vendor/iroh")], datas=[("desktop/keycaps/ClubPromptArt.dll", "desktop/keycaps"), ("vendor/iroh/LICENSE-MIT", "vendor/iroh")], hiddenimports=["_cffi_backend", "encodings.idna", "vendor.iroh.iroh_ffi"],
                    hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False)
def system_runtime(entry):
    name = Path(entry[0]).name.lower()
    return (name.startswith(("api-ms-win-", "vcruntime140", "msvcp140"))
            or name == "ucrtbase.dll")

analysis.binaries = [entry for entry in analysis.binaries if not system_runtime(entry)]
analysis.binaries += compiled
# Analyze the Python originals for all transitive imports, then ship their native implementations.
analysis.pure = [entry for entry in analysis.pure if entry[0] not in NATIVE_MODULES]
analysis.scripts = [entry for entry in analysis.scripts if entry[0] != "bridge"]
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, analysis.binaries, analysis.datas, [],
          name="backend", debug=False, bootloader_ignore_signals=False, strip=False,
          upx=False, console=True)

