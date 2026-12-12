# PB-244: kept only as a Windows shortcut. The disk image background is drawn by tools/dmg/make_background.py, which
# reads the layout numbers from tools/make_dmg.py (the one source). This file holds no numbers of its own; a test
# (tools/tests/test_pb244_dmg_layout.py) checks that it only calls the Python script.
#
#   powershell -NoProfile -File tools/dmg/make_background.ps1
$ErrorActionPreference = 'Stop'
& python (Join-Path $PSScriptRoot 'make_background.py')
exit $LASTEXITCODE
