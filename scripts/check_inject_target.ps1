param(
    [string]$ExpectedHwnd = ""
)

$ErrorActionPreference = "Stop"

$code = @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class WinApi {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);

    [DllImport("user32.dll")]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool IsWindow(IntPtr hWnd);
}
"@

Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue

function Get-WindowInfo {
    param([IntPtr]$Hwnd)

    if ($Hwnd -eq [IntPtr]::Zero) {
        return $null
    }

    $titleBuffer = New-Object System.Text.StringBuilder 1024
    $classBuffer = New-Object System.Text.StringBuilder 256
    [void][WinApi]::GetWindowText($Hwnd, $titleBuffer, $titleBuffer.Capacity)
    [void][WinApi]::GetClassName($Hwnd, $classBuffer, $classBuffer.Capacity)

    $procId = 0
    [void][WinApi]::GetWindowThreadProcessId($Hwnd, [ref]$procId)

    $processName = ""
    try {
        $processName = (Get-Process -Id $procId -ErrorAction Stop).ProcessName
    } catch {
        $processName = "<unknown>"
    }

    return [pscustomobject]@{
        hwnd_dec = $Hwnd.ToInt64()
        hwnd_hex = ("0x{0:X}" -f $Hwnd.ToInt64())
        title = $titleBuffer.ToString()
        class = $classBuffer.ToString()
        pid = $procId
        process = $processName
    }
}

function Parse-Hwnd {
    param([string]$RawValue)

    if (-not $RawValue) {
        return $null
    }

    $text = $RawValue.Trim()
    if (-not $text) {
        return $null
    }

    if ($text.StartsWith("0x", [System.StringComparison]::OrdinalIgnoreCase)) {
        return [Convert]::ToInt64($text.Substring(2), 16)
    }

    return [Int64]::Parse($text)
}

$foreground = Get-WindowInfo ([WinApi]::GetForegroundWindow())
if (-not $foreground) {
    Write-Host "No foreground window found."
    exit 1
}

Write-Host "Foreground window now:"
$foreground | Format-List

if (-not $ExpectedHwnd) {
    Write-Host ""
    Write-Host "Tip:"
    Write-Host "  .\\scripts\\check_inject_target.ps1 -ExpectedHwnd 78321854"
    exit 0
}

$expectedValue = Parse-Hwnd -RawValue $ExpectedHwnd
$expectedPtr = [IntPtr]$expectedValue
$expectedValid = [WinApi]::IsWindow($expectedPtr)

Write-Host ""
Write-Host "Expected target from log:"
Write-Host "  hwnd_dec: $expectedValue"
Write-Host ("  hwnd_hex: 0x{0:X}" -f $expectedValue)
Write-Host "  is_window: $expectedValid"

if ($expectedValid) {
    $expectedInfo = Get-WindowInfo $expectedPtr
    if ($expectedInfo) {
        $expectedInfo | Format-List
    }
}

Write-Host ""
if ($foreground.hwnd_dec -eq $expectedValue) {
    Write-Host "MATCH: foreground window is the same as ExpectedHwnd." -ForegroundColor Green
} else {
    Write-Host "NOT MATCH: foreground window is different from ExpectedHwnd." -ForegroundColor Yellow
}
