# Builds the Node package in bindings\node on Windows: the engine, the addon and dist\.
#   powershell -ExecutionPolicy Bypass -File tools\windows\build_node.ps1 [-Headers <folder with node_api.h>]
# Like build.ps1 it needs only Blood and LLVM, and Node itself. Without -Headers it fetches Node's own.
param([string]$Headers = "build\node-headers")
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $root
& "$PSScriptRoot\build.ps1"
$libs = "$root\build\winlib"
if (-not (Test-Path "$Headers\node_api.h")) {
    $version = & node --version
    $file = "$root\build\node-headers.tar.gz"
    Invoke-WebRequest -UseBasicParsing "https://nodejs.org/dist/$version/node-$version-headers.tar.gz" -OutFile $file
    New-Item -ItemType Directory -Force "$root\build\node-dist", $Headers | Out-Null
    & "$env:SystemRoot\System32\tar.exe" -xzf $file -C "$root\build\node-dist" --strip-components 1
    if ($LASTEXITCODE) { throw "could not unpack Node's headers" }
    Copy-Item "$root\build\node-dist\include\node\*node_api*.h" $Headers
}
# The addon calls the program that loads it, so its import library names node.exe and what the source uses.
$source = Get-Content -Raw bindings\node\src\addon.c
$calls = [regex]::Matches($source, '\b(napi_\w+)\s*\(') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique
Set-Content -Encoding ascii "$libs\node.def" (@("LIBRARY node.exe", "EXPORTS") + $calls)
& llvm-dlltool -m i386:x86-64 -d "$libs\node.def" -l "$libs\node.lib"
if ($LASTEXITCODE) { throw "llvm-dlltool failed for node.exe" }
New-Item -ItemType Directory -Force bindings\node\build | Out-Null
& clang --target=x86_64-pc-windows-msvc -O2 -Wall -Wextra -DNAPI_VERSION=8 "-I$Headers" -fuse-ld=lld -shared -nostdlib `
    "-Wl,-entry:_DllMainCRTStartup" bindings\node\src\addon.c "$libs\msvcrt.lib" "$libs\node.lib" "$libs\ucrt.lib" "$libs\kernel32.lib" -o bindings\node\build\turboimg.node
if ($LASTEXITCODE) { throw "addon.c failed" }
Copy-Item -Force build\turboimg.dll bindings\node\build\turboimg.dll
Remove-Item -Force -ErrorAction Ignore bindings\node\build\turboimg.lib
if (-not (Test-Path bindings\node\node_modules)) {
    Push-Location bindings\node
    & npm install --omit=dev --ignore-scripts --no-package-lock --no-audit --no-fund
    Pop-Location
}
node bindings\node\scripts\build.mjs
if ($LASTEXITCODE) { throw "build.mjs failed" }
