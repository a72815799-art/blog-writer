"""바탕화면에 '블로그 오토파일럿' 아이콘(바로가기)을 만듭니다. (Windows / Mac)"""
import base64, os, platform, subprocess, sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
NAME = "블로그 오토파일럿"
LOGIN_NAME = "블로그 오토파일럿 - 네이버 로그인"


def windows():
    def ps(script):
        enc = base64.b64encode(script.encode("utf-16-le")).decode()
        return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                              capture_output=True, text=True)

    def shortcut(name, bat, style):
        r = ps(f"""
$d = [Environment]::GetFolderPath('Desktop')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d '{name}.lnk'))
$s.TargetPath = "$env:WINDIR\\System32\\cmd.exe"
$s.Arguments = '/c "{BASE / bat}"'
$s.WorkingDirectory = '{BASE}'
$s.IconLocation = '{BASE / "icon.ico"},0'
$s.WindowStyle = {style}
$s.Save()
Write-Output $d""")
        if r.returncode != 0:
            print("바로가기 생성 실패:", r.stderr)
        else:
            print(f"바탕화면에 '{name}' 아이콘을 만들었습니다. ({r.stdout.strip()})")

    shortcut(NAME, "start_windows.bat", 7)          # 7 = 검은 창은 최소화된 상태로 실행
    shortcut(LOGIN_NAME, "login_windows.bat", 1)


def mac():
    desk = Path.home() / "Desktop"
    for name, arg in ((NAME, ""), (LOGIN_NAME, " login")):
        f = desk / f"{name}.command"
        f.write_text(f'#!/bin/bash\n"{BASE / "start_mac.sh"}"{arg}\n', "utf-8")
        f.chmod(0o755)
        print(f"바탕화면에 '{name}' 을 만들었습니다.")


if __name__ == "__main__":
    {"Windows": windows, "Darwin": mac}.get(platform.system(), lambda: print("Windows/Mac만 지원합니다."))()
