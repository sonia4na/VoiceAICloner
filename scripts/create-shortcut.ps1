# Creates "VoiceAICloner" shortcuts on the Desktop and in the Start menu.
# Uses the Unicode IShellLinkW API: WScript.Shell can't save to folders whose names fall outside the
# system code page (e.g. a Cyrillic "Desktop" folder).
param([switch]$Quiet)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $Root 'VoiceAICloner.bat'
$icon = Join-Path $Root 'assets\icon.ico'

if (-not ('VoiceAICloner.ShellLink' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace VoiceAICloner {
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class CShellLink { }

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    interface IShellLinkW {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
        void GetIDList(out IntPtr ppidl);
        void SetIDList(IntPtr pidl);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cch);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cch);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cch);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
        void GetHotkey(out short pwHotkey);
        void SetHotkey(short wHotkey);
        void GetShowCmd(out int piShowCmd);
        void SetShowCmd(int iShowCmd);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cch, out int piIcon);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, int dwReserved);
        void Resolve(IntPtr hwnd, int fFlags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
    }

    public static class ShellLink {
        public static void Save(string lnkPath, string target, string workDir, string icon, string description, int showCmd) {
            IShellLinkW link = (IShellLinkW)new CShellLink();
            link.SetPath(target);
            link.SetWorkingDirectory(workDir);
            link.SetIconLocation(icon, 0);
            link.SetDescription(description);
            link.SetShowCmd(showCmd);
            ((IPersistFile)link).Save(lnkPath, true);
        }
    }
}
'@
}

$SW_SHOWMINNOACTIVE = 7
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    if (-not $dir -or -not (Test-Path -LiteralPath $dir)) { continue }
    $lnk = Join-Path $dir 'VoiceAICloner.lnk'
    [VoiceAICloner.ShellLink]::Save($lnk, $target, $Root, $icon, 'Local custom-voice text-to-speech', $SW_SHOWMINNOACTIVE)
}

# Remembered so the launcher can repoint the shortcuts if this folder is moved.
$runtimeDir = Join-Path $Root '.runtime'
New-Item -ItemType Directory -Force -Path $runtimeDir | Out-Null
Set-Content -Path (Join-Path $runtimeDir 'shortcuts-for.txt') -Value $Root -Encoding UTF8

if (-not $Quiet) { Write-Host 'Shortcuts created on the Desktop and in the Start menu.' }
