"""Standalone WinUSB driver for DeepCool LT360 Vision (VID 0x3633, PID 0x002E).

Communicates directly with the Windows WinUSB driver via ctypes (setupapi.dll,
kernel32.dll, winusb.dll) with zero third-party USB dependencies.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import io
import math
import struct
import threading
import time
from typing import Any

VID = 0x3633
PID = 0x002E
TARGET_HWID_SUBSTR = f"vid_{VID:04x}&pid_{PID:04x}"

WINUSB_INTERFACE_GUID = "{1D4B2365-4749-48EA-B38A-7C6FDDDD7E26}"
GUID_DEVINTERFACE_USB_DEVICE = "{A5DCBF10-6530-11D2-901F-00C04FB951ED}"

CHUNK_SIZE = 505
PACKET_SIZE = 512
SCREEN_WIDTH = 854
SCREEN_HEIGHT = 480

# SetupAPI flags
DIGCF_PRESENT = 0x00000002
DIGCF_DEVICEINTERFACE = 0x00000010

# CreateFile flags
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_FLAG_OVERLAPPED = 0x40000000

INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
ERROR_NO_MORE_ITEMS = 259
ERROR_INSUFFICIENT_BUFFER = 122

# WinUSB pipe types & policy
USBD_PIPE_TYPE_BULK = 2
PIPE_TRANSFER_TIMEOUT = 0x03


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_string(cls, text: str) -> "GUID":
        s = text.strip().strip("{}")
        parts = s.split("-")
        if len(parts) != 5:
            raise ValueError(f"Invalid GUID string: {text!r}")
        d1 = int(parts[0], 16)
        d2 = int(parts[1], 16)
        d3 = int(parts[2], 16)
        d4_bytes = bytes.fromhex(parts[3] + parts[4])
        if len(d4_bytes) != 8:
            raise ValueError(f"Invalid GUID Data4 length: {text!r}")
        return cls(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4_bytes))


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", wintypes.DWORD),
        ("Reserved", ctypes.c_size_t),
    ]


class USB_INTERFACE_DESCRIPTOR(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("bLength", ctypes.c_ubyte),
        ("bDescriptorType", ctypes.c_ubyte),
        ("bInterfaceNumber", ctypes.c_ubyte),
        ("bAlternateSetting", ctypes.c_ubyte),
        ("bNumEndpoints", ctypes.c_ubyte),
        ("bInterfaceClass", ctypes.c_ubyte),
        ("bInterfaceSubClass", ctypes.c_ubyte),
        ("bInterfaceProtocol", ctypes.c_ubyte),
        ("iInterface", ctypes.c_ubyte),
    ]


class WINUSB_PIPE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PipeType", ctypes.c_int),
        ("PipeId", ctypes.c_ubyte),
        ("MaximumPacketSize", ctypes.c_ushort),
        ("Interval", ctypes.c_ubyte),
    ]


_setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_winusb = ctypes.WinDLL("winusb", use_last_error=True)

# SetupAPI declarations
_setupapi.SetupDiGetClassDevsW.argtypes = [
    ctypes.POINTER(GUID),
    wintypes.LPCWSTR,
    wintypes.HWND,
    wintypes.DWORD,
]
_setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p

_setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    wintypes.DWORD,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
]
_setupapi.SetupDiEnumDeviceInterfaces.restype = wintypes.BOOL

_setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wintypes.BOOL

_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
_setupapi.SetupDiDestroyDeviceInfoList.restype = wintypes.BOOL

# Kernel32 declarations
_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]
_kernel32.CreateFileW.restype = ctypes.c_void_p

_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = wintypes.BOOL

_kernel32.GetLastError.argtypes = []
_kernel32.GetLastError.restype = wintypes.DWORD

# WinUSB declarations
_winusb.WinUsb_Initialize.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_winusb.WinUsb_Initialize.restype = wintypes.BOOL

_winusb.WinUsb_Free.argtypes = [ctypes.c_void_p]
_winusb.WinUsb_Free.restype = wintypes.BOOL

_winusb.WinUsb_QueryInterfaceSettings.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ubyte,
    ctypes.POINTER(USB_INTERFACE_DESCRIPTOR),
]
_winusb.WinUsb_QueryInterfaceSettings.restype = wintypes.BOOL

_winusb.WinUsb_QueryPipe.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ubyte,
    ctypes.c_ubyte,
    ctypes.POINTER(WINUSB_PIPE_INFORMATION),
]
_winusb.WinUsb_QueryPipe.restype = wintypes.BOOL

_winusb.WinUsb_SetPipePolicy.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ubyte,
    wintypes.ULONG,
    wintypes.ULONG,
    ctypes.c_void_p,
]
_winusb.WinUsb_SetPipePolicy.restype = wintypes.BOOL

_winusb.WinUsb_WritePipe.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ubyte,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
    ctypes.c_void_p,
]
_winusb.WinUsb_WritePipe.restype = wintypes.BOOL

_winusb.WinUsb_ReadPipe.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ubyte,
    ctypes.c_void_p,
    wintypes.ULONG,
    ctypes.POINTER(wintypes.ULONG),
    ctypes.c_void_p,
]
_winusb.WinUsb_ReadPipe.restype = wintypes.BOOL


def _format_win_error(code: int) -> str:
    return f"WinError {code}: {ctypes.FormatError(code).strip()}"


def find_device_paths(
    guids: tuple[str, ...] = (WINUSB_INTERFACE_GUID, GUID_DEVINTERFACE_USB_DEVICE),
) -> list[tuple[str, str]]:
    """Return list of (guid_str, device_path) matching VID_3633&PID_002E."""
    detail_cb_size = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    for guid_str in guids:
        guid = GUID.from_string(guid_str)
        dev_info = _setupapi.SetupDiGetClassDevsW(
            ctypes.byref(guid),
            None,
            None,
            DIGCF_PRESENT | DIGCF_DEVICEINTERFACE,
        )
        if dev_info == INVALID_HANDLE_VALUE or not dev_info:
            continue

        try:
            index = 0
            while True:
                iface = SP_DEVICE_INTERFACE_DATA()
                iface.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
                ok = _setupapi.SetupDiEnumDeviceInterfaces(
                    dev_info,
                    None,
                    ctypes.byref(guid),
                    index,
                    ctypes.byref(iface),
                )
                index += 1
                if not ok:
                    err = ctypes.get_last_error()
                    if err == ERROR_NO_MORE_ITEMS:
                        break
                    raise OSError(err, f"SetupDiEnumDeviceInterfaces failed: {_format_win_error(err)}")

                required = wintypes.DWORD(0)
                _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    dev_info,
                    ctypes.byref(iface),
                    None,
                    0,
                    ctypes.byref(required),
                    None,
                )
                err = ctypes.get_last_error()
                if err not in (0, ERROR_INSUFFICIENT_BUFFER) or required.value == 0:
                    continue

                buf = ctypes.create_string_buffer(required.value)
                ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = detail_cb_size

                ok = _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    dev_info,
                    ctypes.byref(iface),
                    buf,
                    required.value,
                    None,
                    None,
                )
                if not ok:
                    continue

                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                low = path.lower()
                if TARGET_HWID_SUBSTR in low and low not in seen:
                    seen.add(low)
                    found.append((guid_str, path))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(dev_info)

    return found


def rotate_for_panel(img: Any, rotation: int = 90) -> Any:
    """Rotate a logical 854x480 image for the physical portrait 480x854 panel."""
    from PIL import Image

    rgb = img.convert("RGB")
    if rgb.size != (SCREEN_WIDTH, SCREEN_HEIGHT):
        rgb = rgb.resize((SCREEN_WIDTH, SCREEN_HEIGHT), Image.Resampling.LANCZOS)

    rot = int(rotation) % 360
    if rot == 90:
        # 90 degrees counter-clockwise -> 480x854
        return rgb.transpose(Image.Transpose.ROTATE_90)
    if rot == 180:
        return rgb.transpose(Image.Transpose.ROTATE_180)
    if rot == 270:
        # 90 degrees clockwise -> 480x854
        return rgb.transpose(Image.Transpose.ROTATE_270)
    return rgb


class LT360Device:
    """Thread-safe direct WinUSB handle to DeepCool LT360 Vision."""

    def __init__(self, timeout_ms: int = 5000) -> None:
        self.timeout_ms = timeout_ms
        self._lock = threading.RLock()
        self.device_path: str | None = None
        self.interface_guid: str | None = None
        self._file_handle: int | None = None
        self._winusb_handle: int | None = None
        self.pipes: list[dict[str, Any]] = []
        self.image_pipe: int | None = None
        self.cmd_pipe: int | None = None

    @property
    def is_open(self) -> bool:
        return self._winusb_handle is not None and self.image_pipe is not None

    def open(self, enter_mode: bool = True) -> "LT360Device":
        with self._lock:
            self._close_unlocked()
            candidates = find_device_paths()
            if not candidates:
                raise FileNotFoundError(
                    f"LT360 Vision (VID 0x{VID:04X}, PID 0x{PID:04X}) not found "
                    f"under GUIDs {WINUSB_INTERFACE_GUID} or {GUID_DEVINTERFACE_USB_DEVICE}."
                )

            last_err: Exception | None = None
            for guid_str, path in candidates:
                handle = _kernel32.CreateFileW(
                    path,
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OVERLAPPED,
                    None,
                )
                if handle == INVALID_HANDLE_VALUE or not handle:
                    err = ctypes.get_last_error()
                    last_err = OSError(err, f"CreateFileW({path}) failed: {_format_win_error(err)}")
                    continue

                winusb_handle = ctypes.c_void_p()
                if not _winusb.WinUsb_Initialize(handle, ctypes.byref(winusb_handle)):
                    err = ctypes.get_last_error()
                    _kernel32.CloseHandle(handle)
                    last_err = OSError(err, f"WinUsb_Initialize({path}) failed: {_format_win_error(err)}")
                    continue

                self.device_path = path
                self.interface_guid = guid_str
                self._file_handle = handle
                self._winusb_handle = winusb_handle.value
                break
            else:
                assert last_err is not None
                raise last_err

            try:
                self._discover_pipes()
                if enter_mode and self.cmd_pipe is not None:
                    self.enter_image_mode()
                    time.sleep(0.15)
            except Exception:
                self._close_unlocked()
                raise
            return self

    def _discover_pipes(self) -> None:
        assert self._winusb_handle is not None
        desc = USB_INTERFACE_DESCRIPTOR()
        if not _winusb.WinUsb_QueryInterfaceSettings(self._winusb_handle, 0, ctypes.byref(desc)):
            err = ctypes.get_last_error()
            raise OSError(err, f"WinUsb_QueryInterfaceSettings failed: {_format_win_error(err)}")

        self.pipes = []
        out_bulk_pipes: list[int] = []
        for idx in range(desc.bNumEndpoints):
            pinfo = WINUSB_PIPE_INFORMATION()
            if not _winusb.WinUsb_QueryPipe(self._winusb_handle, 0, idx, ctypes.byref(pinfo)):
                err = ctypes.get_last_error()
                raise OSError(err, f"WinUsb_QueryPipe({idx}) failed: {_format_win_error(err)}")
            is_in = bool(pinfo.PipeId & 0x80)
            info = {
                "index": idx,
                "pipe_id": pinfo.PipeId,
                "pipe_type": pinfo.PipeType,
                "direction": "IN" if is_in else "OUT",
                "max_packet_size": pinfo.MaximumPacketSize,
                "interval": pinfo.Interval,
            }
            self.pipes.append(info)
            if pinfo.PipeType == USBD_PIPE_TYPE_BULK and not is_in:
                out_bulk_pipes.append(pinfo.PipeId)

        if not out_bulk_pipes:
            raise RuntimeError(f"No Bulk OUT endpoints found on interface 0. Discovered pipes: {self.pipes}")

        self.image_pipe = out_bulk_pipes[0]
        self.cmd_pipe = out_bulk_pipes[1] if len(out_bulk_pipes) > 1 else None

        timeout = wintypes.ULONG(self.timeout_ms)
        for pid in out_bulk_pipes:
            if not _winusb.WinUsb_SetPipePolicy(
                self._winusb_handle,
                pid,
                PIPE_TRANSFER_TIMEOUT,
                ctypes.sizeof(timeout),
                ctypes.byref(timeout),
            ):
                err = ctypes.get_last_error()
                raise OSError(err, f"WinUsb_SetPipePolicy(0x{pid:02X}) failed: {_format_win_error(err)}")

    def write_pipe(self, pipe_id: int, data: bytes) -> int:
        with self._lock:
            if self._winusb_handle is None:
                raise RuntimeError("Device is not open.")
            buf = ctypes.create_string_buffer(data, len(data))
            written = wintypes.ULONG(0)
            ok = _winusb.WinUsb_WritePipe(
                self._winusb_handle,
                pipe_id,
                buf,
                len(data),
                ctypes.byref(written),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise OSError(err, f"WinUsb_WritePipe(ep=0x{pipe_id:02X}, len={len(data)}) failed: {_format_win_error(err)}")
            if written.value != len(data):
                raise IOError(f"Short USB write on ep=0x{pipe_id:02X}: wrote {written.value}/{len(data)} bytes")
            return int(written.value)

    def send_jpeg(self, jpeg_bytes: bytes) -> dict[str, Any]:
        with self._lock:
            if self.image_pipe is None:
                raise RuntimeError("Image pipe is not initialized.")

            payload = bytes(jpeg_bytes)
            if len(payload) == 0:
                raise ValueError("JPEG payload cannot be empty.")
            if len(payload) % CHUNK_SIZE == 0:
                payload += b"\x00"

            size = len(payload)
            checksum = sum(payload) & 0xFFFF
            total_packets = math.ceil(size / CHUNK_SIZE)

            t0 = time.perf_counter()

            # 1. Start packet (512 bytes)
            start_pkt = b"Start\x01" + struct.pack("<IHH", size, checksum, total_packets) + b"\x00" * 498
            bytes_sent = self.write_pipe(self.image_pipe, start_pkt)

            # 2. Data packets (512 bytes each)
            for i in range(total_packets):
                chunk = payload[i * CHUNK_SIZE : (i + 1) * CHUNK_SIZE]
                if len(chunk) < CHUNK_SIZE:
                    chunk += b"\x00" * (CHUNK_SIZE - len(chunk))
                pkt = b"trans" + struct.pack("<H", i + 1) + chunk
                bytes_sent += self.write_pipe(self.image_pipe, pkt)

            # 3. Finish packet (512 bytes)
            finish_pkt = b"DCLdfinish" + b"\x00" * 502
            bytes_sent += self.write_pipe(self.image_pipe, finish_pkt)

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "jpeg_size": size,
                "checksum": checksum,
                "data_packets": total_packets,
                "total_usb_bytes": bytes_sent,
                "elapsed_ms": elapsed_ms,
            }

    def send_pil_image(self, img: Any, quality: int = 85, rotation: int = 90) -> dict[str, Any]:
        rotated = rotate_for_panel(img, rotation=rotation)
        buf = io.BytesIO()
        rotated.save(buf, format="JPEG", quality=int(quality), progressive=False, optimize=False)
        return self.send_jpeg(buf.getvalue())

    def send_command(self, cmd_bytes: bytes) -> int:
        with self._lock:
            if self.cmd_pipe is None:
                raise RuntimeError("Command Bulk OUT pipe is not available on this device.")
            data = bytes(cmd_bytes)
            if not (1 <= len(data) <= 42):
                raise ValueError(f"Command must be 1..42 bytes, got {len(data)}.")
            body = b"\xAA\x2E" + data + b"\x00" * (42 - len(data))
            pkt = body + struct.pack("<H", sum(body) & 0xFFFF)
            return self.write_pipe(self.cmd_pipe, pkt)

    def enter_image_mode(self) -> int:
        return self.send_command(b"\x05\x01")

    def set_brightness(self, percent: int, angle: int = 0, flag: int = 1) -> int:
        pct = max(0, min(100, int(percent)))
        b_val = round(25 + pct * 65 / 100)
        return self.send_command(bytes([0x04, angle & 0xFF, b_val & 0xFF, flag & 0xFF]))

    def _close_unlocked(self) -> None:
        if self._winusb_handle is not None:
            _winusb.WinUsb_Free(self._winusb_handle)
            self._winusb_handle = None
        if self._file_handle is not None:
            _kernel32.CloseHandle(self._file_handle)
            self._file_handle = None
        self.image_pipe = None
        self.cmd_pipe = None

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()

    def __enter__(self) -> "LT360Device":
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
