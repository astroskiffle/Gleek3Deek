@echo off
rem Developer aid: renders the four test spheres once per debug value of the shaded PBR view (see environment._PBR_DEBUG).
rem Run after build_exe.bat. Pictures go to D:\Documents\Blender\renders\pbr_debug_<value>.
setlocal
cd /d "%~dp0"
set "EXE=dist\Gleek3Deek\Gleek3Deekc.exe"
set "MODEL=D:\Documents\Blender\_Gleek3Deek_tests\which_texture.glb"
for %%M in (normal up sundir nl sunlit refl specamb) do (
    set "GK_PBR_DEBUG=%%M"
    "%EXE%" render "%MODEL%" --out "D:\Documents\Blender\renders\pbr_debug_%%M" --screenshot --window 1200x400 --force
)
set "GK_PBR_DEBUG="
echo Done.
pause
