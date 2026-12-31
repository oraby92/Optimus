"""The real volume, read from and set in Windows instead of guessed from key taps."""

from __future__ import annotations

import contextlib
import ctypes
import sys
from typing import Any

if sys.platform != "win32":
    raise ImportError("the volume is read from Windows")

from ultron.server import desktop_control  # noqa: F401 -- first: it sets the COM mode

import comtypes  # isort: skip
from comtypes import COMMETHOD, GUID, HRESULT  # isort: skip

_FLOAT, _UINT, _INT, _VOID = (
    ctypes.c_float,
    ctypes.c_uint,
    ctypes.c_int,
    ctypes.c_void_p,
)


def _method(name: str, *takes: Any, gives: Any = None) -> Any:
    """One COM method. Windows finds it by its place in the list, not by its name."""
    args = [(["in"], kind, f"a{n}") for n, kind in enumerate(takes)]
    if gives is not None:
        args.append((["out"], ctypes.POINTER(gives), "out"))
    return COMMETHOD([], HRESULT, name, *args)


class _Volume(comtypes.IUnknown):
    """IAudioEndpointVolume, up to the last method used here."""

    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = (
        _method("RegisterControlChangeNotify", _VOID),
        _method("UnregisterControlChangeNotify", _VOID),
        _method("GetChannelCount", gives=_UINT),
        _method("SetMasterVolumeLevel", _FLOAT, _VOID),
        _method("SetMasterVolumeLevelScalar", _FLOAT, _VOID),
        _method("GetMasterVolumeLevel", gives=_FLOAT),
        _method("GetMasterVolumeLevelScalar", gives=_FLOAT),
        _method("SetChannelVolumeLevel", _UINT, _FLOAT, _VOID),
        _method("SetChannelVolumeLevelScalar", _UINT, _FLOAT, _VOID),
        _method("GetChannelVolumeLevel", _UINT, gives=_FLOAT),
        _method("GetChannelVolumeLevelScalar", _UINT, gives=_FLOAT),
        _method("SetMute", _INT, _VOID),
        _method("GetMute", gives=_INT),
    )


class _Device(comtypes.IUnknown):
    """IMMDevice"""

    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = (
        _method(
            "Activate",
            ctypes.POINTER(GUID),
            _UINT,
            _VOID,
            gives=ctypes.POINTER(comtypes.IUnknown),
        ),
    )


class _Devices(comtypes.IUnknown):
    """IMMDeviceEnumerator"""

    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = (
        _method("EnumAudioEndpoints", _UINT, _UINT, gives=_VOID),
        _method("GetDefaultAudioEndpoint", _UINT, _UINT, gives=ctypes.POINTER(_Device)),
    )


def _now() -> Any:
    """The volume of the speakers in use at this moment."""
    # 0 (multithreaded) is how screen reading sets a thread up; another mode would stay
    # on this thread and break the screen jobs that run on it later.
    with contextlib.suppress(OSError):  # already set up otherwise
        comtypes.CoInitializeEx(0)
    devices = comtypes.CoCreateInstance(
        GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
        _Devices,
        comtypes.CLSCTX_INPROC_SERVER,
    )
    speakers = devices.GetDefaultAudioEndpoint(0, 1)
    found = speakers.Activate(ctypes.byref(_Volume._iid_), 23, None)
    return found.QueryInterface(_Volume)


def put(level: int | None = None, muted: bool | None = None) -> tuple[int, bool]:
    """Set what is given and return (0-100, muted) as Windows really has it now.
    OSError when there is no sound device."""
    try:
        v = _now()
        if level is not None:
            v.SetMasterVolumeLevelScalar(max(0, min(level, 100)) / 100, None)
        if muted is not None:
            v.SetMute(int(muted), None)
        return round(v.GetMasterVolumeLevelScalar() * 100), bool(v.GetMute())
    except comtypes.COMError as exc:
        raise OSError(f"no sound device: {exc}") from exc


def get() -> tuple[int, bool]:
    """(0-100, muted)."""
    return put()
