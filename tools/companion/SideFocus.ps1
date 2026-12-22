function Restore-SideWindow($window) {
 if(!$window.MainWindowHandle){return}
 if(!('SideNative' -as [type])){
 Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class SideNative {
 [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
 [DllImport("user32.dll")] public static extern bool ShowWindowAsync(IntPtr h,int cmd);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
"@
 }
 $h=$window.MainWindowHandle
 if([SideNative]::IsIconic($h)){[void][SideNative]::ShowWindowAsync($h,9)}
 [void][SideNative]::SetForegroundWindow($h)
}
