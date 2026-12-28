import subprocess, sys
log = sys.argv[1]
f = open(log, "w")
subprocess.Popen(["python", "C:/Users/neyme/code/Bodco/Pacenote/private/team/mac_build.py", "app", ".", "--steps", sys.argv[2]],
                 cwd="C:/Users/neyme/code/Bodco/Pacenote/private/wt/PB-447-sheet-block-menu-cut", stdout=f, stderr=subprocess.STDOUT, creationflags=0x00000008)
