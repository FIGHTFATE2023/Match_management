from pathlib import Path

root = Path(SPECPATH)
source = root / "source"
a = Analysis([str(source / "launch_configurator.py")],
    pathex=[str(source), str(source / "tools")],
    binaries=[], datas=[(str(root / "community-source.json"), "."), (str(source / "examples"), "examples")],
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[str(root / "community_source_binding.py")],
    excludes=["numpy", "pandas", "scipy", "matplotlib", "IPython", "pytest"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EventConfigurator",
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False, version=str(root.parent / "version_info.txt"))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="EventConfigurator")
