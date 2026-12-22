$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
 & "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x64 /out:PromptHelperSide.exe /win32icon:Side.ico SideHost.cs
 if($LASTEXITCODE){throw 'Build failed'}
} finally {Pop-Location}
