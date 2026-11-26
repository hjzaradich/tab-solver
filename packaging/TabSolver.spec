# PyInstaller spec for Tab Solver: a one-folder, windowed app (dist/TabSolver/TabSolver.exe).
# All paths are relative to this file (SPECPATH), so it works from any current directory.
import os
import sys

from PyInstaller.config import CONF  # CONF["workpath"] is the --workpath folder

sys.path.insert(0, os.path.join(SPECPATH, "..", "src"))
from tabapp import __version__  # noqa: E402

SRC = os.path.join(SPECPATH, "..", "src")

# Windows shows these in the file's Properties dialog and in Task Manager.
import re  # noqa: E402

# "0.2.0rc1" -> (0, 2, 0, 0): leading digits of each of the first three parts, padded to four numbers.
_parts = [int((re.match(r"\d+", p) or [0])[0]) for p in __version__.split(".")[:3]]
_v = tuple(_parts + [0] * (4 - len(_parts)))
VERSION_FILE = os.path.join(CONF["workpath"], "version_info.txt")
os.makedirs(CONF["workpath"], exist_ok=True)
with open(VERSION_FILE, "w", encoding="utf-8") as _f:
    _f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={_v}, prodvers={_v}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Tab Solver'),
      StringStruct('FileDescription', 'Tab Solver'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'TabSolver'),
      StringStruct('OriginalFilename', 'TabSolver.exe'),
      StringStruct('ProductName', 'Tab Solver'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""")

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[SRC],
    datas=[
        (os.path.join(SRC, "tabapp", "web"), "tabapp/web"),
        (os.path.join(SRC, "tabapp", "samples"), "tabapp/samples"),
    ],
    # GUI stacks pywebview can pull in but the Windows build does not use.
    excludes=["PyQt5", "PyQt6", "PySide2", "PySide6", "gi", "cefpython3", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,  # onedir: the rest goes into COLLECT
    name="TabSolver",
    console=False,
    upx=False,  # UPX-packed executables draw antivirus false positives
    icon=os.path.join(SPECPATH, "icon.ico"),
    version=VERSION_FILE,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TabSolver", upx=False)
