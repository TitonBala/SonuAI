import sys
import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── Linux test-env shim: Windows-only stdlib module ─────────────────────────
# actions/autostart.py and actions/game_updater.py import winreg at module
# level (correct for the Windows product).  Unit tests also run on Linux CI,
# so provide a harmless stub here — app code and the Windows build are
# untouched; any actual registry use raises OSError.
if sys.platform != "win32" and "winreg" not in sys.modules:
    import mimetypes as _mt
    _mt.init()  # Initialize stdlib mimetypes on Linux before installing winreg stub
    _wr = types.ModuleType("winreg")
    _wr.HKEY_CLASSES_ROOT = 0
    _wr.HKEY_CURRENT_USER = 1
    _wr.HKEY_LOCAL_MACHINE = 2
    _wr.KEY_READ = _wr.KEY_WRITE = _wr.KEY_ALL_ACCESS = 0
    _wr.REG_SZ = _wr.REG_EXPAND_SZ = _wr.REG_DWORD = _wr.REG_MULTI_SZ = 0
    _wr.error = OSError

    def _winreg_noop(*_a, **_k):
        raise PermissionError("winreg is Windows-only (stubbed in tests/__init__.py)")

    for _name in ("OpenKey", "CloseKey", "CreateKey", "CreateKeyEx",
                  "DeleteKey", "DeleteValue", "QueryValueEx", "QueryInfoKey",
                  "SetValueEx", "EnumKey", "EnumValue", "ExpandEnvironmentStrings"):
        setattr(_wr, _name, _winreg_noop)
    sys.modules["winreg"] = _wr
