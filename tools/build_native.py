"""Compile Club's desktop, runtime and update controllers into native CPython modules."""
from pathlib import Path
import os
import sys

NATIVE_MODULES = ("bridge", "launcher.runtime", "launcher.component_updates")


def build(stage):
    from Cython.Build import cythonize
    from setuptools import Extension, setup
    modules = [Extension(name, [name.replace(".", "/") + ".py"]) for name in NATIVE_MODULES]
    extensions = cythonize(modules, build_dir=str(stage / "generated"),
                           compiler_directives={"language_level": 3, "annotation_typing": False, "binding": True})
    for extension in extensions:
        extension.sources = [str(Path(file).relative_to(stage)) for file in extension.sources]
    os.chdir(stage)
    setup(name="club-controllers", ext_modules=extensions, packages=[], py_modules=[],
          script_args=["build_ext", "--build-lib", str(stage / "native"), "--build-temp", str(stage / "objects")])


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
