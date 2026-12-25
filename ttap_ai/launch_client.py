"""Runs inside the game's own Python: installs the bridge, then starts the client.

Started by `python -m ttap_ai game` with the game folder as working directory.
The game's files are not modified.
"""
import os
import runpy
import sys

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    # Drop this folder (our module names must not shadow the game's), add the repo last.
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    sys.path.insert(0, os.getcwd())
    sys.path.append(os.path.dirname(here))

    # The game's config narrows plugin-path to ".", which hides the graphics driver of a
    # pip-installed Panda3D (seen on Linux). Adding the package folder is harmless elsewhere.
    import panda3d
    from panda3d.core import Filename, loadPrcFileData

    folder = Filename.fromOsSpecific(os.path.dirname(os.path.abspath(panda3d.__file__)))
    loadPrcFileData("ttap-ai", f"plugin-path {folder}")

    # The client can send crash reports to the game's developers. Not from here: an error
    # caused by the bridge would only waste their time.
    try:
        import sentry_sdk
        sentry_sdk.init = lambda *_, **__: None
    except ImportError:
        pass

    from ttap_ai.bridge.install import install

    install(int(os.environ.get("TTAP_BRIDGE_PORT", "7300")))
    os.environ["SERVICE_TO_RUN"] = "CLIENT"
    runpy.run_module("launch.launcher.launch", run_name="__main__")
