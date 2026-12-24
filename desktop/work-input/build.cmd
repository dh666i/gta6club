@echo off
setlocal
if "%~2"=="" (
    echo Usage: build.cmd path-to-ViceHook-SDK extracted-output-directory
    exit /b 2
)
where cl.exe >nul 2>nul
if not errorlevel 1 goto build
if exist "C:\BuildTools\VC\Auxiliary\Build\vcvars64.bat" (
    call "C:\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
    goto build
)
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto missing
for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
if not defined VSROOT goto missing
call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat"
:build
where cl.exe >nul 2>nul
if not errorlevel 1 goto compile
:missing
echo Install the Visual Studio C++ x64 tools and run from an x64 Developer Command Prompt.
exit /b 1
:compile
if not exist "%~2" mkdir "%~2"
cl /nologo /std:c++17 /EHsc /utf-8 /O2 /MT /W4 /WX "%~dp0WorkKeys.cpp" /Fo"%~2\WorkKeys.obj" /Fe"%~2\ClubWorkKeys.exe" /link /SUBSYSTEM:WINDOWS /Brepro /INCREMENTAL:NO user32.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /utf-8 /O2 /MT /W4 /WX "%~dp0..\..\tests\native\work_keys.cpp" /Fo"%~2\work-keys-test.obj" /Fe"%~2\work-keys-test.exe" /link /SUBSYSTEM:CONSOLE user32.lib
if errorlevel 1 exit /b 1
"%~2\work-keys-test.exe" "%~2\ClubWorkKeys.exe"
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /utf-8 /O2 /MT /W4 /WX /I"%~1\inc" "%~dp0..\..\tests\native\work_input.cpp" /Fo"%~2\input-test.obj" /Fe"%~2\input-test.exe" /link user32.lib
if errorlevel 1 exit /b 1
"%~2\input-test.exe" "%~2\input-test.log" "%~2\input-test.ini"
if errorlevel 1 exit /b 1
"%~2\input-test.exe" "%~2\larp-test.log" "%~2\larp-test.ini" larp
if errorlevel 1 exit /b 1
"%~2\input-test.exe" "%~2\rr-test.log" "%~2\rr-test.ini" rr
if errorlevel 1 exit /b 1
"%~2\input-test.exe" "%~2\no-fishing-test.log" "%~2\no-fishing-test.ini" no-fishing
if errorlevel 1 exit /b 1
cl /nologo /std:c++17 /EHsc /utf-8 /O2 /MT /W4 /WX /LD /I"%~1\inc" "%~dp0WorkInput.cpp" /Fo"%~2\WorkInput.obj" /link /Brepro /INCREMENTAL:NO /OUT:"%~2\ClubWorkInput.asi" "%~1\lib\ViceHook.lib" user32.lib
exit /b %errorlevel%
