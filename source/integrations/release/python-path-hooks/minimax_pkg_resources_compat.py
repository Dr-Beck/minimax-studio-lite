"""Make pip's complete vendored pkg_resources available to older packages.

setuptools 83 no longer provides pkg_resources, but imageio-ffmpeg 0.4.9
still imports it. Only use the bundled implementation when normal imports
cannot find the real module. Nothing is imported from pip until it is needed.
"""
import importlib
import importlib.abc
import importlib.util
import sys


class _VendoredResources(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "pkg_resources":
            return importlib.util.spec_from_loader(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        return importlib.import_module("pip._vendor.pkg_resources")

    def exec_module(self, module):
        pass


# Appending preserves precedence of a subsequently installed real package.
sys.meta_path.append(_VendoredResources())
