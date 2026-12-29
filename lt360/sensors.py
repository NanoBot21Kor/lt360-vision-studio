"""Hardware sensor reader for LT360 Vision Custom.

Sources (zero extra background apps required):
- GPU (NVIDIA): NVIDIA NVML (C:\\Windows\\System32\\nvml.dll via ctypes)
- CPU load & RAM: Windows kernel32 API (GetSystemTimes, GlobalMemoryStatusEx)
- CPU temp & effective clock (AMD/Intel): LibreHardwareMonitorLib.dll via pythonnet
"""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass
from pathlib import Path
import threading
import time
from typing import Any
import winreg

PROJECT_DIR = Path(__file__).resolve().parent.parent
LIBS_DIR = PROJECT_DIR / "libs"
LHM_DLL_PATH = LIBS_DIR / "LibreHardwareMonitorLib.dll"
NVML_DLL_PATH = Path(r"C:\Windows\System32\nvml.dll")


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


@dataclass
class SensorSnapshot:
    cpu_temp: float | None = None
    cpu_load: float = 0.0
    cpu_clock_ghz: float | None = None
    cpu_power_w: float | None = None
    gpu_temp: float | None = None
    gpu_load: float | None = None
    gpu_mem_used_gb: float | None = None
    gpu_mem_total_gb: float | None = None
    gpu_vram_pct: float | None = None
    gpu_clock_mhz: float | None = None
    gpu_power_w: float | None = None
    gpu_name: str = ""
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    ram_pct: float = 0.0
    is_admin: bool = False
    lhm_status: str = "init"
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---- Windows API structures ----
class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


def _ft_to_int(ft: _FILETIME) -> int:
    return (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _WinSystemMonitor:
    def __init__(self) -> None:
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.GetSystemTimes.argtypes = [
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
            ctypes.POINTER(_FILETIME),
        ]
        self._k32.GetSystemTimes.restype = wintypes.BOOL
        self._k32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
        self._k32.GlobalMemoryStatusEx.restype = wintypes.BOOL
        self._prev_idle = 0
        self._prev_kernel = 0
        self._prev_user = 0
        self._sample_cpu_raw()

    def _sample_cpu_raw(self) -> tuple[int, int, int]:
        idle, kernel, user = _FILETIME(), _FILETIME(), _FILETIME()
        if self._k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            i, k, u = _ft_to_int(idle), _ft_to_int(kernel), _ft_to_int(user)
            self._prev_idle, self._prev_kernel, self._prev_user = i, k, u
            return i, k, u
        return self._prev_idle, self._prev_kernel, self._prev_user

    def read_cpu_load(self) -> float:
        old_i, old_k, old_u = self._prev_idle, self._prev_kernel, self._prev_user
        new_i, new_k, new_u = self._sample_cpu_raw()
        di = new_i - old_i
        dk = new_k - old_k
        du = new_u - old_u
        total = dk + du
        if total <= 0:
            return 0.0
        busy = total - di
        return max(0.0, min(100.0, (busy / total) * 100.0))

    def read_ram(self) -> tuple[float, float, float]:
        mem = _MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if not self._k32.GlobalMemoryStatusEx(ctypes.byref(mem)):
            return 0.0, 0.0, 0.0
        total_gb = mem.ullTotalPhys / (1024.0 ** 3)
        avail_gb = mem.ullAvailPhys / (1024.0 ** 3)
        used_gb = max(0.0, total_gb - avail_gb)
        pct = float(mem.dwMemoryLoad)
        return used_gb, total_gb, pct


# ---- Windows PDH (Task Manager-matching CPU clock) ----
class _PDH_FMT_COUNTERVALUE_DOUBLE(ctypes.Structure):
    _fields_ = [
        ("CStatus", wintypes.DWORD),
        ("_pad", wintypes.DWORD),
        ("doubleValue", ctypes.c_double),
    ]


class _PdhCpuClockMonitor:
    """Computes CPU frequency the same way Windows Task Manager does:
    BaseClockMHz * (% Processor Performance / 100).
    """

    PDH_FMT_DOUBLE = 0x00000200

    def __init__(self) -> None:
        self._pdh: Any = None
        self._query: Any = None
        self._counter: Any = None
        self._base_mhz: float = self._read_base_mhz()
        self._init()

    @staticmethod
    def _read_base_mhz() -> float:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "~MHz")
                mhz = float(val)
                if 500.0 <= mhz <= 8000.0:
                    return mhz
        except Exception:
            pass
        return 3800.0

    def _init(self) -> None:
        try:
            pdh = ctypes.WinDLL("pdh", use_last_error=True)
            pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(ctypes.c_void_p)]
            pdh.PdhOpenQueryW.restype = wintypes.LONG
            pdh.PdhAddEnglishCounterW.argtypes = [
                ctypes.c_void_p,
                wintypes.LPCWSTR,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            pdh.PdhAddEnglishCounterW.restype = wintypes.LONG
            pdh.PdhCollectQueryData.argtypes = [ctypes.c_void_p]
            pdh.PdhCollectQueryData.restype = wintypes.LONG
            pdh.PdhGetFormattedCounterValue.argtypes = [
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD),
                ctypes.POINTER(_PDH_FMT_COUNTERVALUE_DOUBLE),
            ]
            pdh.PdhGetFormattedCounterValue.restype = wintypes.LONG
            pdh.PdhCloseQuery.argtypes = [ctypes.c_void_p]
            pdh.PdhCloseQuery.restype = wintypes.LONG

            query = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0:
                return
            counter = ctypes.c_void_p()
            path = r"\Processor Information(_Total)\% Processor Performance"
            if pdh.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(counter)) != 0:
                pdh.PdhCloseQuery(query)
                return
            # Collect initial baseline sample (PDH rate counters need 2 samples)
            pdh.PdhCollectQueryData(query)
            self._pdh = pdh
            self._query = query
            self._counter = counter
        except Exception:
            self._pdh = None
            self._query = None
            self._counter = None

    def read_ghz(self) -> float | None:
        if not self._pdh or not self._query or not self._counter:
            return None
        try:
            if self._pdh.PdhCollectQueryData(self._query) != 0:
                return None
            val = _PDH_FMT_COUNTERVALUE_DOUBLE()
            if self._pdh.PdhGetFormattedCounterValue(
                self._counter,
                self.PDH_FMT_DOUBLE,
                None,
                ctypes.byref(val),
            ) != 0:
                return None
            if val.CStatus != 0:
                return None
            ghz = (self._base_mhz * val.doubleValue / 100.0) / 1000.0
            if 0.2 <= ghz <= 9.0:
                return ghz
        except Exception:
            pass
        return None

    def close(self) -> None:
        if self._pdh and self._query:
            try:
                self._pdh.PdhCloseQuery(self._query)
            except Exception:
                pass
            self._query = None
            self._counter = None


# ---- NVIDIA NVML ----
class _NvmlUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NvmlMemory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_uint64),
        ("free", ctypes.c_uint64),
        ("used", ctypes.c_uint64),
    ]


class _NvmlMonitor:
    NVML_SUCCESS = 0
    NVML_TEMP_GPU = 0
    NVML_CLOCK_GRAPHICS = 0

    def __init__(self) -> None:
        self._lib: Any = None
        self._handle: Any = None
        self.gpu_name: str = ""
        self._init()

    def _init(self) -> None:
        if not NVML_DLL_PATH.exists():
            return
        try:
            lib = ctypes.WinDLL(str(NVML_DLL_PATH))
            lib.nvmlInit_v2.argtypes = []
            lib.nvmlInit_v2.restype = ctypes.c_int
            lib.nvmlShutdown.argtypes = []
            lib.nvmlShutdown.restype = ctypes.c_int
            lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
            lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            lib.nvmlDeviceGetName.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint]
            lib.nvmlDeviceGetName.restype = ctypes.c_int
            lib.nvmlDeviceGetTemperature.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetTemperature.restype = ctypes.c_int
            lib.nvmlDeviceGetUtilizationRates.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlUtilization)]
            lib.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
            lib.nvmlDeviceGetMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_NvmlMemory)]
            lib.nvmlDeviceGetMemoryInfo.restype = ctypes.c_int
            lib.nvmlDeviceGetClockInfo.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetClockInfo.restype = ctypes.c_int
            lib.nvmlDeviceGetPowerUsage.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetPowerUsage.restype = ctypes.c_int

            if lib.nvmlInit_v2() != self.NVML_SUCCESS:
                return
            handle = ctypes.c_void_p()
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != self.NVML_SUCCESS:
                lib.nvmlShutdown()
                return
            self._lib = lib
            self._handle = handle
            name_buf = ctypes.create_string_buffer(96)
            if lib.nvmlDeviceGetName(handle, name_buf, len(name_buf)) == self.NVML_SUCCESS:
                self.gpu_name = name_buf.value.decode("utf-8", errors="ignore")
        except Exception:
            self._lib = None
            self._handle = None

    def read(self) -> dict[str, Any]:
        if not self._lib or not self._handle:
            return {}
        out: dict[str, Any] = {"gpu_name": self.gpu_name}
        try:
            temp = ctypes.c_uint()
            if self._lib.nvmlDeviceGetTemperature(self._handle, self.NVML_TEMP_GPU, ctypes.byref(temp)) == self.NVML_SUCCESS:
                out["gpu_temp"] = float(temp.value)

            util = _NvmlUtilization()
            if self._lib.nvmlDeviceGetUtilizationRates(self._handle, ctypes.byref(util)) == self.NVML_SUCCESS:
                out["gpu_load"] = float(util.gpu)

            mem = _NvmlMemory()
            if self._lib.nvmlDeviceGetMemoryInfo(self._handle, ctypes.byref(mem)) == self.NVML_SUCCESS:
                used_gb = mem.used / (1024.0 ** 3)
                total_gb = mem.total / (1024.0 ** 3)
                out["gpu_mem_used_gb"] = used_gb
                out["gpu_mem_total_gb"] = total_gb
                if total_gb > 0:
                    out["gpu_vram_pct"] = max(0.0, min(100.0, (used_gb / total_gb) * 100.0))

            clk = ctypes.c_uint()
            if self._lib.nvmlDeviceGetClockInfo(self._handle, self.NVML_CLOCK_GRAPHICS, ctypes.byref(clk)) == self.NVML_SUCCESS:
                out["gpu_clock_mhz"] = float(clk.value)

            pwr = ctypes.c_uint()
            if self._lib.nvmlDeviceGetPowerUsage(self._handle, ctypes.byref(pwr)) == self.NVML_SUCCESS:
                out["gpu_power_w"] = pwr.value / 1000.0
        except Exception:
            pass
        return out

    def close(self) -> None:
        if self._lib:
            try:
                self._lib.nvmlShutdown()
            except Exception:
                pass
            self._lib = None
            self._handle = None


# ---- LibreHardwareMonitorLib (Ryzen CPU temp & effective clock) ----
class _LhmCpuMonitor:
    def __init__(self, admin: bool) -> None:
        self._admin = admin
        self._computer: Any = None
        self._cpu_hw: Any = None
        self._sensor_type_temp: Any = None
        self._sensor_type_clock: Any = None
        self._sensor_type_power: Any = None
        self.status = "init"
        self._init()

    def _init(self) -> None:
        if not LHM_DLL_PATH.exists():
            self.status = "dll_missing"
            return
        try:
            import sys
            libs_str = str(LIBS_DIR)
            if libs_str not in sys.path:
                sys.path.insert(0, libs_str)
            import clr  # type: ignore

            clr.AddReference(str(LHM_DLL_PATH))
            from LibreHardwareMonitor.Hardware import Computer, HardwareType, SensorType  # type: ignore

            comp = Computer()
            comp.IsCpuEnabled = True
            comp.Open()
            self._computer = comp
            self._sensor_type_temp = SensorType.Temperature
            self._sensor_type_clock = SensorType.Clock
            self._sensor_type_power = SensorType.Power
            for hw in comp.Hardware:
                if hw.HardwareType == HardwareType.Cpu:
                    self._cpu_hw = hw
                    break
            if self._cpu_hw is None:
                self.status = "no_cpu_hw"
            else:
                self.status = "ok"
        except Exception as exc:
            self.status = f"error:{type(exc).__name__}: {exc}"

    def read(self) -> tuple[float | None, float | None, float | None, str]:
        if self._cpu_hw is None:
            return None, None, None, self.status
        try:
            self._cpu_hw.Update()
            temps: dict[str, float] = {}
            eff_clocks: list[float] = []
            core_clocks: list[float] = []
            power_w: float | None = None

            for s in self._cpu_hw.Sensors:
                val = s.Value
                if val is None:
                    continue
                fval = float(val)
                sname = str(s.Name or "")
                stype = s.SensorType

                if stype == self._sensor_type_temp and fval > 0.0:
                    temps[sname] = fval
                elif stype == self._sensor_type_clock and fval > 0.0:
                    low = sname.lower()
                    if "effective" not in low and (low.startswith("core #") or "core " in low):
                        core_clocks.append(fval)
                elif stype == self._sensor_type_power and fval >= 0.0:
                    if "package" in sname.lower() or power_w is None:
                        power_w = fval

            cpu_temp: float | None = None
            for pref in ("Core (Tctl/Tdie)", "CPU Package", "Package", "CCD1 (Tdie)"):
                if pref in temps:
                    cpu_temp = temps[pref]
                    break
            if cpu_temp is None and temps:
                # Fallback to first valid temperature sensor
                cpu_temp = next(iter(temps.values()))

            cpu_clock_ghz: float | None = None
            if core_clocks:
                cpu_clock_ghz = (sum(core_clocks) / len(core_clocks)) / 1000.0

            if cpu_temp is None:
                status = "ok" if self._admin else "no_temp_needs_admin"
                if self._admin:
                    status = "no_temp_sensor"
            else:
                status = "ok"
            self.status = status
            return cpu_temp, cpu_clock_ghz, power_w, status
        except Exception as exc:
            self.status = f"error:{type(exc).__name__}: {exc}"
            return None, None, None, self.status

    def close(self) -> None:
        if self._computer is not None:
            try:
                self._computer.Close()
            except Exception:
                pass
            self._computer = None
            self._cpu_hw = None


class SensorReader:
    """Background daemon thread polling CPU, GPU, and RAM metrics."""

    def __init__(self, interval_s: float = 1.0) -> None:
        self.interval_s = max(0.25, float(interval_s))
        self._admin = is_admin()
        self._lock = threading.RLock()
        self._snapshot = SensorSnapshot(is_admin=self._admin, lhm_status="init")
        self._history: dict[str, deque[float]] = {
            "cpu_temp": deque(maxlen=60),
            "cpu_load": deque(maxlen=60),
            "gpu_temp": deque(maxlen=60),
            "gpu_load": deque(maxlen=60),
            "ram": deque(maxlen=60),
            "gpu_vram_pct": deque(maxlen=60),
            "cpu_power": deque(maxlen=60),
            "gpu_power": deque(maxlen=60),
        }
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sys: _WinSystemMonitor | None = None
        self._pdh: _PdhCpuClockMonitor | None = None
        self._nvml: _NvmlMonitor | None = None
        self._lhm: _LhmCpuMonitor | None = None

    def _init_monitors(self) -> None:
        if self._sys is None:
            self._sys = _WinSystemMonitor()
        if self._pdh is None:
            self._pdh = _PdhCpuClockMonitor()
        if self._nvml is None:
            self._nvml = _NvmlMonitor()
        if self._lhm is None:
            self._lhm = _LhmCpuMonitor(self._admin)

    def poll_once(self) -> SensorSnapshot:
        self._init_monitors()
        assert (
            self._sys is not None
            and self._pdh is not None
            and self._nvml is not None
            and self._lhm is not None
        )

        cpu_load = self._sys.read_cpu_load()
        pdh_clock_ghz = self._pdh.read_ghz()
        ram_used, ram_total, ram_pct = self._sys.read_ram()
        gpu = self._nvml.read()
        cpu_temp, lhm_clock_ghz, cpu_power_w, lhm_status = self._lhm.read()
        cpu_clock_ghz = pdh_clock_ghz if pdh_clock_ghz is not None else lhm_clock_ghz

        snap = SensorSnapshot(
            cpu_temp=cpu_temp,
            cpu_load=cpu_load,
            cpu_clock_ghz=cpu_clock_ghz,
            cpu_power_w=cpu_power_w,
            gpu_temp=gpu.get("gpu_temp"),
            gpu_load=gpu.get("gpu_load"),
            gpu_mem_used_gb=gpu.get("gpu_mem_used_gb"),
            gpu_mem_total_gb=gpu.get("gpu_mem_total_gb"),
            gpu_vram_pct=gpu.get("gpu_vram_pct"),
            gpu_clock_mhz=gpu.get("gpu_clock_mhz"),
            gpu_power_w=gpu.get("gpu_power_w"),
            gpu_name=gpu.get("gpu_name", ""),
            ram_used_gb=ram_used,
            ram_total_gb=ram_total,
            ram_pct=ram_pct,
            is_admin=self._admin,
            lhm_status=lhm_status,
            updated_at=time.time(),
        )
        with self._lock:
            self._snapshot = snap
            if snap.cpu_temp is not None:
                self._history["cpu_temp"].append(float(snap.cpu_temp))
            self._history["cpu_load"].append(float(snap.cpu_load))
            if snap.gpu_temp is not None:
                self._history["gpu_temp"].append(float(snap.gpu_temp))
            if snap.gpu_load is not None:
                self._history["gpu_load"].append(float(snap.gpu_load))
            self._history["ram"].append(float(snap.ram_pct))
            if snap.gpu_vram_pct is not None:
                self._history["gpu_vram_pct"].append(float(snap.gpu_vram_pct))
            if snap.cpu_power_w is not None and snap.cpu_power_w > 0:
                self._history["cpu_power"].append(float(snap.cpu_power_w))
            if snap.gpu_power_w is not None:
                self._history["gpu_power"].append(float(snap.gpu_power_w))
        return snap

    def _run(self) -> None:
        # Initial warm sample so CPU load delta is meaningful quickly
        self._init_monitors()
        time.sleep(0.2)
        self.poll_once()
        while not self._stop_event.wait(self.interval_s):
            self.poll_once()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="lt360-sensors", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._lhm is not None:
            self._lhm.close()
        if self._pdh is not None:
            self._pdh.close()
        if self._nvml is not None:
            self._nvml.close()

    def get_snapshot(self) -> SensorSnapshot:
        with self._lock:
            return self._snapshot

    def get_history(self) -> dict[str, list[float]]:
        with self._lock:
            return {k: list(v) for k, v in self._history.items()}


if __name__ == "__main__":
    reader = SensorReader(interval_s=1.0)
    reader.poll_once()
    time.sleep(0.5)
    snap = reader.poll_once()
    for k, v in snap.to_dict().items():
        print(f"  {k}: {v}")
    reader.stop()
