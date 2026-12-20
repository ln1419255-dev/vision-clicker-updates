"""Small helper that replaces Vision Clicker files after the main window exits."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ALLOWED_FILES = {
    "vision_clicker.py",
    "vision_clicker_updater.py",
    "requirements.txt",
    "README.txt",
    "version.txt",
}
REQUIRED_FILES = {"vision_clicker.py", "vision_clicker_updater.py", "version.txt"}


def log(target: Path, message: str) -> None:
    try:
        with (target / "update_error.log").open("a", encoding="utf-8") as stream:
            stream.write(message.rstrip() + "\n")
    except OSError:
        pass


def process_is_running(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)

    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def wait_for_process(pid: int, timeout: int = 45) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not process_is_running(pid):
            return
        time.sleep(0.25)
    raise TimeoutError("Ứng dụng chính chưa đóng sau 45 giây.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--restart", required=True)
    args = parser.parse_args()

    target = Path(args.target).resolve()
    archive = Path(args.archive).resolve()
    restart_script = Path(args.restart).resolve()
    python_exe = Path(sys.executable).resolve()

    try:
        wait_for_process(args.pid)
        if not archive.is_file():
            raise FileNotFoundError(f"Không tìm thấy gói cập nhật: {archive}")

        with tempfile.TemporaryDirectory(prefix="vision_clicker_update_") as temp_name:
            temp = Path(temp_name)
            with zipfile.ZipFile(archive, "r") as zf:
                names = zf.namelist()
                if len(names) != len(set(names)) or any(name not in ALLOWED_FILES for name in names):
                    raise ValueError("Gói cập nhật có tên tệp không được phép.")
                if not REQUIRED_FILES.issubset(set(names)):
                    raise ValueError("Gói cập nhật thiếu tệp bắt buộc.")
                for name in names:
                    destination = temp / name
                    destination.write_bytes(zf.read(name))

            version = (temp / "version.txt").read_text(encoding="utf-8").strip()
            if not version:
                raise ValueError("Không đọc được phiên bản trong gói cập nhật.")

            backup = temp / "backup"
            backup.mkdir()
            present = []
            for name in ALLOWED_FILES:
                current = target / name
                if current.is_file():
                    shutil.copy2(current, backup / name)
                    present.append(name)

            installed = []
            try:
                for name in names:
                    staged = temp / name
                    destination = target / name
                    replacement = target / (name + ".new")
                    shutil.copy2(staged, replacement)
                    os.replace(replacement, destination)
                    installed.append(name)
            except Exception:
                for name in installed:
                    old = backup / name
                    current = target / name
                    if old.exists():
                        shutil.copy2(old, current)
                    elif current.exists():
                        current.unlink()
                raise

        try:
            archive.unlink(missing_ok=True)
        except OSError:
            pass
        subprocess.Popen(
            [str(python_exe), str(restart_script)],
            cwd=str(target),
            close_fds=True,
            creationflags=(getattr(subprocess, "DETACHED_PROCESS", 0)
                           | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)),
        )
        return 0
    except Exception as exc:
        log(target, f"Cập nhật thất bại: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
