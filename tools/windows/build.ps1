# Builds turboimg.dll on Windows with only Blood and LLVM installed.
#   powershell -ExecutionPolicy Bypass -File tools\windows\build.ps1
# That is the Python package, whose engine leaves out core/sharp (see tools/stage.py). build_node.ps1 passes -Node.
# Import libraries come from this machine's own system DLLs, so no Windows SDK is needed.
param([switch]$Node)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $root
$env:PATH = "$env:USERPROFILE\scoop\apps\llvm\current\bin;$env:ProgramFiles\LLVM\bin;$env:LOCALAPPDATA\Programs\Blood\bin;$env:PATH"
$libs = "$root\build\winlib"
New-Item -ItemType Directory -Force $libs, "$root\build" | Out-Null

function New-ImportLibrary($dll, $lib) {
    if (Test-Path "$libs\$lib.lib") { return }
    $names = & llvm-readobj --coff-exports "$env:SystemRoot\System32\$dll" | ForEach-Object { if ($_ -match '^\s+Name: (\w+)$') { $Matches[1] } }
    if (-not $names) { throw "no exports found in $dll" }
    Set-Content -Encoding ascii "$libs\$lib.def" (@("LIBRARY $dll", "EXPORTS") + $names)
    & llvm-dlltool -m i386:x86-64 -d "$libs\$lib.def" -l "$libs\$lib.lib"
    if ($LASTEXITCODE) { throw "llvm-dlltool failed for $dll" }
}
foreach ($d in "kernel32", "ws2_32", "bcrypt", "advapi32", "ntdll", "shell32", "crypt32", "userenv") {
    if (Test-Path "$env:SystemRoot\System32\$d.dll") { New-ImportLibrary "$d.dll" $d }
}
# An API set: the loader resolves the name, there is no such file to read exports from.
if (-not (Test-Path "$libs\synchronization.lib")) {
    Set-Content -Encoding ascii "$libs\synchronization.def" "LIBRARY api-ms-win-core-synch-l1-2-0.dll", "EXPORTS", "WaitOnAddress", "WakeByAddressSingle", "WakeByAddressAll"
    & llvm-dlltool -m i386:x86-64 -d "$libs\synchronization.def" -l "$libs\synchronization.lib"
}
New-ImportLibrary "ucrtbase.dll" "ucrt"
& clang --target=x86_64-pc-windows-msvc -O2 -ffreestanding -fno-builtin -c tools\windows\crt.c -o "$libs\crt.obj"
if ($LASTEXITCODE) { throw "crt.c failed" }
& llvm-lib /nologo "/out:$libs\msvcrt.lib" "$libs\crt.obj"
foreach ($empty in "oldnames", "vcruntime", "libcmt", "uuid", "legacy_stdio_definitions") {
    if (-not (Test-Path "$libs\$empty.lib")) {
        Set-Content -Encoding ascii "$libs\empty.c" "int turboimg_$empty;"
        & clang --target=x86_64-pc-windows-msvc -c "$libs\empty.c" -o "$libs\$empty.obj"
        & llvm-lib /nologo "/out:$libs\$empty.lib" "$libs\$empty.obj"
    }
}
$env:LIB = $libs
if ($Node) {
    & blood build turboimg --emit cdylib --emit-header build\turboimg-node.h -o build\turboimg-node.dll
    if ($LASTEXITCODE) { throw "blood build failed" }
    python tools\genabi.py build\turboimg-node.h - bindings\node\lib\abi.json
    return
}
python tools\stage.py | Out-Null
Push-Location build\python-engine
& blood build turboimg --emit cdylib --emit-header "$root\build\turboimg.h" -o "$root\build\turboimg.dll"
$failed = $LASTEXITCODE
Pop-Location
if ($failed) { throw "blood build failed" }
python tools\genabi.py build\turboimg.h bindings\python\turboimg\_abi.py -
Copy-Item -Force build\turboimg.dll bindings\python\turboimg\turboimg.dll

# The connector uses only Python's stable ABI, so its import library can be written from the source.
$source = Get-Content -Raw bindings\python\src\python_abi.h
$data = "PyTuple_Type", "PyLong_Type", "PyBytes_Type", "PyByteArray_Type", "PyFloat_Type", "PyList_Type", "_Py_NoneStruct", "_Py_TrueStruct", "_Py_FalseStruct", "PyExc_TypeError", "PyExc_ValueError", "PyExc_MemoryError", "PyExc_AttributeError"
$calls = [regex]::Matches($source, '(?m)^API [^;(]*?(\w+)\(') | ForEach-Object { $_.Groups[1].Value }
Set-Content -Encoding ascii "$libs\python3.def" (@("LIBRARY python3.dll", "EXPORTS") + ($data | ForEach-Object { "$_ DATA" }) + $calls)
& llvm-dlltool -m i386:x86-64 -d "$libs\python3.def" -l "$libs\python3.lib"
& clang --target=x86_64-pc-windows-msvc -O2 -fuse-ld=lld -shared -nostdlib -fno-strict-aliasing "-Wl,-noentry" bindings\python\src\connector.c "$libs\python3.lib" "$libs\ucrt.lib" -o build\_connector.pyd
if ($LASTEXITCODE) { throw "connector.c failed" }
Copy-Item -Force build\_connector.pyd bindings\python\turboimg\_connector.pyd
