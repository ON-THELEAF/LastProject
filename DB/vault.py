"""결과 파일 잠그기(결정 24·146): Windows의 DPAPI. 열쇠는 이 PC의 이 Windows 계정에만 있어, 파일을 다른 PC로 옮기면 열리지 않는다.
shortcut: Windows에서만 쓸 수 있다, 맥·리눅스에서 쓰게 되면 그 시스템의 열쇠 보관함을 더한다."""
import ctypes
import os

_NO_WINDOW = 0x1      # CRYPTPROTECT_UI_FORBIDDEN
_PURPOSE = b"BridgeDocs result v1"      # 다른 프로그램이 잠근 것과 섞이지 않게


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _blob(data: bytes) -> tuple[_Blob, object]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.c_void_p)), buf      # buf: 부르는 동안 메모리에서 풀리지 않게 들고 있는다


def _run(name: str, data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError(0, "결과 잠그기는 Windows에서만 쓸 수 있어요")
    crypt = getattr(ctypes.WinDLL("crypt32", use_last_error=True), name)
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    (src, keep1), (purpose, keep2), out = _blob(data), _blob(_PURPOSE), _Blob()
    if not crypt(ctypes.byref(src), None, ctypes.byref(purpose), None, None, _NO_WINDOW, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        free(out.data)


def lock(data: bytes) -> bytes:
    return _run("CryptProtectData", data)


def unlock(data: bytes) -> bytes:
    """못 열면 OSError: 깨졌거나 다른 PC·다른 Windows 계정에서 잠갔다."""
    return _run("CryptUnprotectData", data)
