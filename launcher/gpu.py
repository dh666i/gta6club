"""Read the Windows high-performance adapter preference without starting WMI."""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import os
import re
from uuid import UUID


_GUID = ctypes.c_ubyte * 16
_FACTORY6 = _GUID.from_buffer_copy(UUID("c1b6694f-ff09-44a9-b03c-77900a0a1d17").bytes_le)
_ADAPTER1 = _GUID.from_buffer_copy(UUID("29038f61-3839-4626-91fd-086879011a05").bytes_le)
_DXGI_DEVICE = _GUID.from_buffer_copy(UUID("54ec77fa-1377-44e6-8c32-88fd5f44c84c").bytes_le)


class _Description(ctypes.Structure):
    _fields_ = [
        ("Description", wintypes.WCHAR * 128), ("VendorId", wintypes.UINT),
        ("DeviceId", wintypes.UINT), ("SubSysId", wintypes.UINT), ("Revision", wintypes.UINT),
        ("DedicatedVideoMemory", ctypes.c_size_t), ("DedicatedSystemMemory", ctypes.c_size_t),
        ("SharedSystemMemory", ctypes.c_size_t), ("LuidLow", wintypes.DWORD),
        ("LuidHigh", wintypes.LONG), ("Flags", wintypes.UINT),
    ]


class _DisplayMode(ctypes.Structure):
    # DEVMODEW. Only the current physical screen size and frequency are needed.
    _fields_ = [
        ("device", wintypes.WCHAR * 32), ("spec", wintypes.WORD), ("driver", wintypes.WORD),
        ("size", wintypes.WORD), ("extra", wintypes.WORD), ("fields", wintypes.DWORD),
        ("position_and_orientation", wintypes.DWORD * 4), ("printer_fields", wintypes.SHORT * 5),
        ("form", wintypes.WCHAR * 32), ("log_pixels", wintypes.WORD), ("bits", wintypes.DWORD),
        ("width", wintypes.DWORD), ("height", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("hz", wintypes.DWORD), ("color_and_panning", wintypes.DWORD * 8),
    ]


def primary_display():
    if os.name == "nt":
        try:
            mode = _DisplayMode()
            mode.size = ctypes.sizeof(mode)
            current = ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode))
            if current and mode.width and mode.height:
                return dict(width=mode.width, height=mode.height, hz=mode.hz if mode.hz > 1 else None)
        except (OSError, AttributeError):
            pass
    return None


def _method(obj, slot, result, *args):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(table[slot])


def _adapters():
    dll = ctypes.WinDLL("dxgi")
    create = dll.CreateDXGIFactory1
    create.argtypes = (ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
    create.restype = wintypes.LONG
    factory = ctypes.c_void_p()
    if create(ctypes.byref(_FACTORY6), ctypes.byref(factory)) < 0:
        return
    try:
        # IDXGIFactory6::EnumAdapterByGpuPreference, HIGH_PERFORMANCE.
        enumerate_adapter = _method(factory, 29, wintypes.LONG, wintypes.UINT, wintypes.UINT,
                                    ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        for index in range(32):
            adapter = ctypes.c_void_p()
            if enumerate_adapter(factory, index, 2, ctypes.byref(_ADAPTER1), ctypes.byref(adapter)) < 0:
                break
            try:
                description = _Description()
                get_desc = _method(adapter, 10, wintypes.LONG, ctypes.POINTER(_Description))
                if get_desc(adapter, ctypes.byref(description)) >= 0 and not description.Flags & 2:
                    yield adapter, description
            finally:
                _method(adapter, 2, wintypes.ULONG)(adapter)
    finally:
        _method(factory, 2, wintypes.ULONG)(factory)


def _vendor_order():
    return [description.VendorId for _, description in _adapters()]


def preferred_card():
    """Use the same high-performance adapter for tuning and configuration exports."""
    if os.name == "nt":
        try:
            for _, desc in _adapters():
                if (desc.DedicatedVideoMemory >= 1024**3 and desc.Description.strip()
                        and "virtual" not in desc.Description.casefold()):
                    return dict(name=desc.Description.strip(), vram=desc.DedicatedVideoMemory)
        except (OSError, AttributeError):
            pass
    return None


def graphics_filename(hardware):
    card = preferred_card()
    if not card:
        cards = [g for g in hardware().get("gpus", []) if g.get("name") and "virtual" not in g["name"].lower()]
        card = max(cards, key=lambda g: g.get("vram") or 0, default={})
    model = re.sub(r"(?i)\b(NVIDIA|GeForce|AMD|Radeon|Intel|GPU|Graphics)\b|\([RTM]+\)", " ", card.get("name", ""))
    model = " ".join(re.sub(r"[^a-zA-Z0-9 +_-]", " ", model).split())
    capacity = round((card.get("vram") or 0) / 1024**3)
    memory = f" {capacity}GB" if capacity else ""
    return f"{model[:32].rstrip()}{memory} 画质配置".strip()


@lru_cache(maxsize=1)
def supports_vodka():
    if os.name == "nt":
        try:
            for _, adapter in _adapters():
                if adapter.VendorId == 0x10DE:
                    return "RTX" in adapter.Description.upper()
                if adapter.VendorId == 0x1002:
                    # The Windows build lists RX 6000+ with 8 GB. DXGI can
                    # report slightly under the advertised dedicated capacity.
                    return bool(re.search(r"\bRX\s*[679]\d{3}(?:M|S|XT[X]?)?\b", adapter.Description.upper())
                                and round(getattr(adapter, "DedicatedVideoMemory", 0) / 1024**3) >= 8)
        except (AttributeError, OSError):
            pass
    return False


@lru_cache(maxsize=1)
def supports_dlss_nr():
    if os.name == "nt":
        try:
            for handle, adapter in _adapters():
                if adapter.VendorId in (0x1002, 0x10DE):
                    if adapter.VendorId != 0x10DE or not re.search(r"RTX\s+50\d\d\b|RTX PRO .*BLACKWELL", adapter.Description.upper()):
                        return False
                    # IDXGIAdapter::CheckInterfaceSupport returns the Windows driver version.
                    version = ctypes.c_int64()
                    check = _method(handle, 9, wintypes.LONG, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_int64))
                    if check(handle, ctypes.byref(_DXGI_DEVICE), ctypes.byref(version)) < 0:
                        return False
                    driver = ((version.value >> 16) & 0xffff) % 10 * 10000 + (version.value & 0xffff)
                    return driver >= 61500
        except (AttributeError, OSError):
            pass
    return False


@lru_cache(maxsize=1)
def preferred_larp_variant():
    if os.name == "nt":
        try:
            for vendor in _vendor_order():
                if vendor in {0x1002, 0x10DE}:
                    return "amd" if vendor == 0x1002 else "nvidia"
        except (AttributeError, OSError):
            pass
    return "nvidia"
