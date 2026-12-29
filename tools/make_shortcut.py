"""Puts the shortcut "Perhovin Studio" on the desktop. Run once: python tools/make_shortcut.py"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Perhovin Studio.lnk'))
$link.TargetPath = $env:STUDIO_PYTHON
$link.Arguments = '-m studio'
$link.WorkingDirectory = $env:STUDIO_ROOT
$link.IconLocation = "$env:STUDIO_ROOT\\studio\\web\\icon.ico"
$link.Description = 'Program for the robot arm SO-ARM101'
$link.Save()
$link.FullName
"""

if __name__ == "__main__":
    places = {"STUDIO_PYTHON": str(Path(sys.executable).with_name("pythonw.exe")), "STUDIO_ROOT": str(ROOT)}
    done = subprocess.run(["powershell", "-NoProfile", "-Command", SCRIPT], env=os.environ | places, capture_output=True, text=True)
    print(done.stdout.strip() or done.stderr)
    sys.exit(done.returncode)
