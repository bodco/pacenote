# The emulated live call of the Windows client, end to end without hands (run "a" of the live test).
# The installed Dev app starts with PN_AUDIO_FILE_MIC / PN_AUDIO_FILE_SYSTEM, so audiocap.exe plays me.wav as the
# microphone and them.wav as the call's sound in real time. The script drives the main window through UI Automation
# like a person (title, language, Start call, End call, Home, the call page, Follow-up, Copy, search, Settings, the
# update check), presses the call's global shortcuts at the cues of timeline.json (pause, mute, HELP NOW), checks the
# recorder's files (status, transcript, inbox, tips, notes, quality) and the tips window through its window state and
# the shell's window.log (the window is hidden from screen capture, so no screenshot of it).
# Prints a pass/fail list and writes a markdown report with screenshots of the main window.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File win\qa\live-call\live-call.ps1 [-Ai api|code] [-Session name]
#
# -Ai api (default): the owner's Claude key, read by name (CLAUDE_API) from ~/work/Secrets/secrets.env at run time and
#   put into the Dev line's Credential Manager entry for this run only (the shell reads the key only from there); the
#   entry is removed at the end unless it was there before. The key is never printed, typed or written to a file.
# -Ai code: no key; the shell routes the AI through Claude Code on this computer (W12).
# Shared PC: the run holds private\team\locks\windows-dev.lock and refuses to start while the Dev app runs.
param(
    [ValidateSet('api', 'code')][string]$Ai = 'api',
    [string]$Session = 'win-qa-live',
    [string]$App = (Join-Path $env:LOCALAPPDATA 'Pacenote Dev\pacenote-win.exe'),
    [string]$Data = (Join-Path $env:APPDATA 'LiveTips-dev'),
    [string]$ReportDir = (Join-Path $HOME 'work\Bodco\Pacenote\qa\windows'),
    [switch]$NoMeetingEnd,
    [switch]$HoldMic,
    # keep the call for the owner's real-account checks (C11 Notion and HubSpot): no Delete call at the end
    [switch]$Keep,
    [string]$Lock = (Join-Path $HOME 'code\Bodco\Pacenote\private\team\locks\windows-dev.lock'),
    [string]$Secrets = (Join-Path $HOME 'work\Secrets\secrets.env'),
    [int]$NotesTimeout = 300,
    # a Dev installer to put in place under the lock first (other sessions install theirs between runs); a folder
    # (the build's bundle\nsis) means its newest installer, since the file name carries the app version
    [string]$Installer = '',
    # the commit the installed build must report in core\VERSION (default: this checkout's HEAD); 'any' skips the check
    [string]$Expect = '',
    # the update path: this older installer first, its recorder without bin\pnmedia.exe (as before W14), then -Installer
    [string]$UpdateFrom = ''
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($PSVersionTable.PSEdition -eq 'Core') { throw 'Run this with Windows PowerShell (powershell.exe): UI Automation and System.Speech are .NET Framework.' }
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
Add-Type -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Text;
public static class PnWin {
    [DllImport("user32.dll")] static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint f, uint dx, uint dy, uint d, UIntPtr e);
    // a real left click, as a person makes it (a user gesture for the page: focus, clipboard)
    public static void Click(int x, int y) { SetCursorPos(x, y); System.Threading.Thread.Sleep(80); mouse_event(2, 0, 0, 0, UIntPtr.Zero); mouse_event(4, 0, 0, 0, UIntPtr.Zero); }
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [StructLayout(LayoutKind.Sequential)] struct PT { public int X, Y; }
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(PT p);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint f);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    // the process whose top-level window is under the point: a real click lands there, whatever is behind it
    public static uint PidAt(int x, int y) { uint pid; GetWindowThreadProcessId(GetAncestor(WindowFromPoint(new PT { X = x, Y = y }), 2), out pid); return pid; }
    public static IntPtr TopAt(int x, int y) { return GetAncestor(WindowFromPoint(new PT { X = x, Y = y }), 2); }
    public static string TitleOf(IntPtr h) { var b = new StringBuilder(256); GetWindowText(h, b, 256); return b.ToString(); }
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    public static string Front() { var b = new StringBuilder(256); GetWindowText(GetForegroundWindow(), b, 256); return b.ToString(); }
    [DllImport("user32.dll")] public static extern bool GetWindowDisplayAffinity(IntPtr h, out uint a);
    // keys by virtual-key code, whatever the keyboard layout (SendKeys types letters through the layout)
    public static void Key(byte vk) { keybd_event(vk, 0, 0, UIntPtr.Zero); keybd_event(vk, 0, 2, UIntPtr.Zero); }
    public static void Ctrl(byte vk) { keybd_event(0x11, 0, 0, UIntPtr.Zero); Key(vk); keybd_event(0x11, 0, 2, UIntPtr.Zero); }
    // Ctrl+Alt+<letter>, the call's global shortcuts
    public static void CtrlAlt(char c) {
        byte k = (byte)char.ToUpper(c);
        keybd_event(0x11, 0, 0, UIntPtr.Zero); keybd_event(0x12, 0, 0, UIntPtr.Zero);
        keybd_event(k, 0, 0, UIntPtr.Zero); keybd_event(k, 0, 2, UIntPtr.Zero);
        keybd_event(0x12, 0, 2, UIntPtr.Zero); keybd_event(0x11, 0, 2, UIntPtr.Zero);
    }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct CRED { public uint Flags, Type; public string Target, Comment; public long Written; public uint BlobSize; public IntPtr Blob; public uint Persist, AttrCount; public IntPtr Attrs; public string Alias, User; }
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredReadW(string t, uint type, uint f, out IntPtr c);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredWriteW(ref CRED c, uint f);
    [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)] static extern bool CredDeleteW(string t, uint type, uint f);
    [DllImport("advapi32.dll")] static extern void CredFree(IntPtr p);
    public static bool CredExists(string t) { IntPtr p; if (!CredReadW(t, 1, 0, out p)) return false; CredFree(p); return true; }
    public static void CredSet(string t, string user, string value) {
        byte[] b = Encoding.UTF8.GetBytes(value); IntPtr m = Marshal.AllocHGlobal(b.Length);
        try {
            Marshal.Copy(b, 0, m, b.Length);
            var c = new CRED { Type = 1, Target = t, User = user, BlobSize = (uint)b.Length, Blob = m, Persist = 2 };
            if (!CredWriteW(ref c, 0)) throw new Exception("CredWrite error " + Marshal.GetLastWin32Error());
        } finally { for (int i = 0; i < b.Length; i++) { b[i] = 0; Marshal.WriteByte(m, i, 0); } Marshal.FreeHGlobal(m); }
    }
    public static void CredDel(string t) { CredDeleteW(t, 1, 0); }
}
'@

$AE = [System.Windows.Automation.AutomationElement]
$Here = $PSScriptRoot
# The window speaks the person's language: every name is looked up in both (win/app/src/i18n, the tips page's own).
# The window's own words (win/app/src/i18n), the account's, and the Mac's shared ones (app/Resources/i18n, shared.json)
$I18n = foreach ($l in 'en', 'uk') {
    $d = @{}
    # every area keeps its own words file (account.*, sheet.*, modes.*): read them all
    $own = @(Get-ChildItem (Join-Path $Here '..\..\app\src\i18n') -Filter "*.$l.json" -ErrorAction SilentlyContinue | ForEach-Object { "..\..\app\src\i18n\$($_.Name)" })
    foreach ($f in @("..\..\app\src\i18n\$l.json") + $own + @("..\..\..\app\Resources\i18n\$l.json")) {
        $p = Join-Path $Here $f
        if (Test-Path $p) { (Get-Content -Raw -Encoding UTF8 $p | ConvertFrom-Json).psobject.Properties | ForEach-Object { if (-not $d.ContainsKey($_.Name)) { $d[$_.Name] = $_.Value } } }
    }
    $d
}
$TipsI18n = @{ 'tips.pause' = @('Pause listening', 'Пауза прослуховування') }
function L([string]$key, [hashtable]$vars = @{}) {
    $out = if ($TipsI18n.ContainsKey($key)) { $TipsI18n[$key] } else { foreach ($d in $I18n) { $d[$key] } }
    foreach ($s in @($out)) { $x = $s; foreach ($k in $vars.Keys) { $x = $x.Replace("{$k}", $vars[$k]) }; $x }
}
function Rx([string]$key, [hashtable]$vars = @{}) { '(' + ((L $key $vars | ForEach-Object { [regex]::Escape($_) }) -join '|') + ')' }
# a text with placeholders, in every language: each {x} stands for some text
function Rx-Fill([string]$key) { '(' + ((L $key | ForEach-Object { [regex]::Replace([regex]::Escape($_), '\\\{\w+}', '.+?') }) -join '|') + ')' }
function Rx-Lead([string]$key) { '(' + ((L $key | ForEach-Object { [regex]::Escape(($_ -split '\{')[0].TrimEnd()) }) -join '|') + ')' }
$Audio = Join-Path $Here 'audio'
$stamp = Get-Date -Format 'yyyy-MM-dd'
$runId = Get-Date -Format 'HHmmss'
$Shots = Join-Path $ReportDir "$stamp-live-call"
$Report = Join-Path $ReportDir "$stamp-live-call.md"
$Title = "Pilot rollout with Northwind QA $runId"
$Revise = 'Keep it shorter and end with the Friday deadline for the pricing options.'
$CredTarget = 'Pacenote Dev/claude_api'
$checks = New-Object System.Collections.ArrayList
$notes = New-Object System.Collections.ArrayList
$shotList = New-Object System.Collections.ArrayList
$proc = $null; $keyCreated = $false; $haveLock = $false

function Dev-WebViews { @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Where-Object { $_.CommandLine -match 'io\.github\.bodco\.pacenote\.dev' }) }
function Log([string]$s) { Write-Host ("[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $s) }
function Check([string]$name, [bool]$ok, [string]$detail = '') {
    [void]$checks.Add([pscustomobject]@{ name = $name; ok = $ok; detail = $detail })
    Write-Host ("  {0}  {1}{2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $name, $(if ($detail) { ": $detail" } else { '' }))
}
function Note([string]$s) { [void]$notes.Add($s); Log $s }
function Wait-Until([scriptblock]$cond, [int]$seconds, [int]$stepMs = 500) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) { $r = & $cond; if ($r) { return $r }; Start-Sleep -Milliseconds $stepMs }
    return $null
}

# ---------- UI Automation ----------
function Windows-Of([int]$procId) {
    $c = New-Object System.Windows.Automation.PropertyCondition($AE::ProcessIdProperty, $procId)
    try { return @($AE::RootElement.FindAll([System.Windows.Automation.TreeScope]::Children, $c)) } catch { return @() }
}
function Main-Window { Windows-Of $proc.Id | Where-Object { $_.Current.Name -notin 'Pacenote tips', 'Pacenote call' -and $_.Current.Name -like 'Pacenote*' } | Select-Object -First 1 }
function Tips-Window { Windows-Of $proc.Id | Where-Object { $_.Current.Name -eq 'Pacenote tips' } | Select-Object -First 1 }
function Strip-Window { Windows-Of $proc.Id | Where-Object { $_.Current.Name -eq 'Pacenote call' } | Select-Object -First 1 }
function Strip-Button([string]$key) { Find-In (Strip-Window) (L $key) 'Button' -Prefix }
function Find-In($root, [string[]]$name, [string]$type = $null, [switch]$Prefix) {
    if (-not $root) { return $null }
    # UI Automation times out now and then on a busy WebView2: that is "not found yet", Wait-Until asks again
    try { $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) } catch { return $null }
    $hidden = $null   # a hidden twin (the tips page keeps a second pause button for its card view) only as a fallback
    foreach ($e in $all) {
        $n = $e.Current.Name
        if (-not $n) { continue }
        $hit = if ($Prefix) { @($name | Where-Object { $n.StartsWith($_) }).Count -gt 0 } else { $name -contains $n }
        if ($hit -and (-not $type -or $e.Current.ControlType.ProgrammaticName -eq "ControlType.$type")) {
            if (-not $e.Current.IsOffscreen) { return $e }
            if (-not $hidden) { $hidden = $e }
        }
    }
    return $hidden
}
function Find([string[]]$name, [string]$type = $null, [int]$seconds = 20, [switch]$Prefix, $root = $null) {
    Wait-Until { $r = if ($root) { $root } else { Main-Window }; Find-In $r $name $type -Prefix:$Prefix } $seconds
}
function Press($e) {
    if (-not $e) { return $false }
    try { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch {}
    try { $e.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select(); return $true } catch {}
    try { $e.SetFocus(); [System.Windows.Forms.SendKeys]::SendWait(' '); return $true } catch { return $false }
}
function Click-Real($e) {
    # a button below the fold has its point off the window: scroll it in first
    try { $e.GetCurrentPattern([System.Windows.Automation.ScrollItemPattern]::Pattern).ScrollIntoView(); Start-Sleep -Milliseconds 300 } catch {}
    try { $p = $e.GetClickablePoint() } catch { $r = $e.Current.BoundingRectangle; if ($r.IsEmpty) { return (Press $e) }; $p = New-Object System.Windows.Point(($r.X + $r.Width / 2), ($r.Y + $r.Height / 2)) }
    $owner = [PnWin]::PidAt([int]$p.X, [int]$p.Y)
    if ($owner -ne $proc.Id) { $n = (Get-Process -Id $owner -ErrorAction SilentlyContinue).ProcessName; Note "a click on '$($e.Current.Name)' would land on another window ($n, pid $owner): used Invoke"; return (Press $e) }
    # the element's own top-level window must be the one under the point (the tips window can lie over the strip)
    $top = $e; $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    while ($top) { $up = $walker.GetParent($top); if (-not $up -or $up -eq $AE::RootElement) { break }; $top = $up }
    $at = [PnWin]::TopAt([int]$p.X, [int]$p.Y)
    if ($top -and $top.Current.NativeWindowHandle -and [IntPtr]$top.Current.NativeWindowHandle -ne $at) { Note "a click on '$($e.Current.Name)' in '$($top.Current.Name)' would land on '$([PnWin]::TitleOf($at))' over it at ($([int]$p.X), $([int]$p.Y)): used Invoke"; return (Press $e) }
    [PnWin]::Click([int]$p.X, [int]$p.Y); return $true
}
function Click-Name([string[]]$name, [string]$type = 'Button', [int]$seconds = 20) {
    $e = Find $name $type $seconds
    if (-not $e) { return $false }
    return (Press $e)
}
function Type-Into($e, [string]$text) {
    # ValuePattern reaches React's onChange in WebView2; typed keys need the window in front, which Windows refuses a
    # background script
    try { $e.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($text); return } catch {}
    $e.SetFocus(); Start-Sleep -Milliseconds 200
    [System.Windows.Forms.SendKeys]::SendWait('^a{BACKSPACE}')
    [System.Windows.Forms.SendKeys]::SendWait(($text -replace '([+^%~(){}\[\]])', '{$1}'))
}
function Shot([string]$name) {
    try {
        $w = Main-Window; if (-not $w) { return }
        [void][PnWin]::SetForegroundWindow([IntPtr]$w.Current.NativeWindowHandle); Start-Sleep -Milliseconds 400
        $r = $w.Current.BoundingRectangle
        $bmp = New-Object System.Drawing.Bitmap([int]$r.Width, [int]$r.Height)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.CopyFromScreen([int]$r.X, [int]$r.Y, 0, 0, $bmp.Size)
        $file = "$runId-$name.png"
        $bmp.Save((Join-Path $Shots $file), [System.Drawing.Imaging.ImageFormat]::Png)
        $g.Dispose(); $bmp.Dispose()
        [void]$shotList.Add($file)
    } catch { Note "screenshot $name failed: $_" }
}
function Text-Of($root) {
    if (-not $root) { return '' }
    try { $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) } catch { return '' }
    return (($all | ForEach-Object { $_.Current.Name } | Where-Object { $_ }) -join "`n")
}

# ---------- files of the run ----------
# read with delete sharing, as the shell does: a plain read can make the recorder's replace of the file fail on Windows
function Read-Shared([string]$p) {
    $fs = [IO.File]::Open($p, 'Open', 'Read', [IO.FileShare]'ReadWrite, Delete')
    try { (New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8)).ReadToEnd() } finally { $fs.Dispose() }
}
function Status { try { Read-Shared (Join-Path $Data 'state\status.json') | ConvertFrom-Json } catch { $null } }
function Read-Lines([string]$p) { if ($p -and (Test-Path $p)) { @(Get-Content -Encoding UTF8 $p) } else { @() } }
# a Windows Save dialog of this app: type the full path into its focused name box and Enter, as a person does
function Save-In-Dialog([string]$target, [scriptblock]$done) {
    $dlg = Wait-Until { $w = Windows-Of $proc.Id | Where-Object { $_.Current.ClassName -eq '#32770' } | Select-Object -First 1; if (-not $w) { $m = Main-Window; if ($m) { $w = $m.FindFirst([System.Windows.Automation.TreeScope]::Children, (New-Object System.Windows.Automation.PropertyCondition($AE::ClassNameProperty, '#32770'))) } }; $w } 15
    if (-not $dlg) { return $null }
    Start-Sleep 2
    # the name box (1001) and Save (1) through UI Automation; typed keys only when they cannot be reached
    $byId = { param($id) try { $dlg.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition($AE::AutomationIdProperty, $id))) } catch { $null } }
    $set = $false
    $box = & $byId '1001'; $save = & $byId '1'
    if ($box -and $save) { try { $box.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($target); Start-Sleep -Milliseconds 300; $set = Press $save } catch { $set = $false } }
    if (-not $set) {
        Set-Clipboard -Value $target
        [PnWin]::Ctrl(0x41); Start-Sleep -Milliseconds 200; [PnWin]::Ctrl(0x56); Start-Sleep -Milliseconds 400
        [PnWin]::Key(0x0D)
    }
    $ok = Wait-Until $done 60
    if (-not $ok) { Note "Save as: no file at $target (window in front was '$([PnWin]::Front())'): Esc"; [PnWin]::Key(0x1B); Start-Sleep 1 }
    [bool]$ok
}
# app.log lines carry a date ("2026-12-21 16:32:42 +0200 stall: ..."): only this run's, by count
function App-Lines { $p = Join-Path $Data 'logs\app.log'; if (-not (Test-Path $p)) { return @() }; $skip = if ($LogBase.ContainsKey('app.log')) { $LogBase['app.log'] } else { 0 }; @(Get-Content -Encoding UTF8 $p | Select-Object -Skip $skip) }
function Log-Since([string]$file, [datetime]$since) {
    $p = Join-Path $Data "logs\$file"
    if (-not (Test-Path $p)) { return @() }
    $from = $since.ToString('HH:mm:ss')
    # the logs carry the time of day only: lines written before this run (yesterday's too) are skipped by count
    $skip = if ($LogBase.ContainsKey($file)) { $LogBase[$file] } else { 0 }
    @(Get-Content -Encoding UTF8 $p | Select-Object -Skip $skip | Where-Object { $_ -match '^\[?(?:[a-z]+\] )?(\d\d:\d\d:\d\d)' -and $Matches[1] -ge $from })
}
function Secret-Value([string]$name) {
    foreach ($l in Get-Content -Encoding UTF8 $Secrets) {
        if ($l -match "^\s*(?:export\s+)?$name\s*=\s*(.*)$") { return $Matches[1].Trim().Trim('"').Trim("'") }
    }
    return $null
}

$t0run = Get-Date
$LogBase = @{}
foreach ($lf in @(Get-ChildItem (Join-Path $Data 'logs') -File -ErrorAction SilentlyContinue)) { $LogBase[$lf.Name] = @(Get-Content -Encoding UTF8 $lf.FullName).Count }
try {
    # ---------- preconditions ----------
    if (-not (Test-Path (Join-Path $Audio 'timeline.json'))) {
        Log 'speaking the script into WAV files (make-audio.ps1)'
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here 'make-audio.ps1') | Out-Host
    }
    $tl = Get-Content -Raw -Encoding UTF8 (Join-Path $Audio 'timeline.json') | ConvertFrom-Json
    # the files must carry speech, not only the quiet room: the loudest second of the first 40 s of each
    foreach ($f in 'me.wav', 'them.wav') {
        $bytes = [IO.File]::ReadAllBytes((Join-Path $Audio $f)); $best = 0.0
        for ($sec = 0; $sec -lt 40; $sec++) {
            $sum = 0.0; $o = 44 + $sec * 32000
            for ($i = 0; $i -lt 16000; $i += 4) { $v = [BitConverter]::ToInt16($bytes, $o + 2 * $i) / 32768.0; $sum += $v * $v }
            $best = [math]::Max($best, [math]::Sqrt($sum / 4000))
        }
        Check "audio $f carries speech" ($best -gt 0.02) ("loudest second RMS {0:N3}" -f $best)
    }
    if (-not (Test-Path $App)) { throw "The Dev app is not installed: $App" }
    if (Get-Process pacenote-win -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $App }) { throw 'The Dev app is running: close it (or wait for the session that started it) and run again.' }
    New-Item -ItemType Directory -Force $Shots | Out-Null
    if (-not (Wait-Until { -not (Dev-WebViews) } 60)) { throw 'the Dev line WebView2 of an earlier run is still running' }
    $waited = 0
    while ($true) {
        try { $fs = [System.IO.File]::Open($Lock, 'CreateNew', 'Write'); $b = [Text.Encoding]::UTF8.GetBytes("$Session live-call.ps1 $(Get-Date -Format s)"); $fs.Write($b, 0, $b.Length); $fs.Close(); $haveLock = $true; break }
        catch { if ($waited -ge 1800) { throw "windows-dev.lock is held: $(Get-Content $Lock -ErrorAction SilentlyContinue)" }; if ($waited % 60 -eq 0) { Log "waiting for windows-dev.lock ($(Get-Content $Lock -ErrorAction SilentlyContinue))" }; Start-Sleep 10; $waited += 10 }
    }
    Log "lock taken; AI route: $Ai; call: $Title ($($tl.seconds) s of audio)"
    if ($Installer -and (Test-Path $Installer -PathType Container)) {
        $pick = Get-ChildItem $Installer -Filter '*_x64-setup.exe' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $pick) { throw "no *_x64-setup.exe in $Installer" }
        Note "installer: $($pick.Name), built $($pick.LastWriteTime.ToString('HH:mm'))"; $Installer = $pick.FullName
    }
    if (-not $Expect) { $Expect = (git -C $PSScriptRoot rev-parse --short=8 HEAD 2>$null) }
    $verOld = ''
    if ($UpdateFrom) {
        if (-not ($Installer -and (Test-Path $UpdateFrom))) { throw "-UpdateFrom needs an older installer at $UpdateFrom and -Installer" }
        $ip = Start-Process -FilePath $UpdateFrom -ArgumentList '/S' -PassThru -Wait
        $verOld = Get-Content (Join-Path (Split-Path $App) 'core\VERSION') -ErrorAction SilentlyContinue
        Check 'update path: the older Dev build installs' ($ip.ExitCode -eq 0) "exit $($ip.ExitCode); $verOld"
        # an install from before W14 had no bin\pnmedia.exe: the update must bring it without a reinstall from Settings
        $pm = Join-Path $Data 'bin\pnmedia.exe'
        if (Test-Path $pm) { Move-Item -Force $pm "$pm.qa-before-update" }
        Note 'update path: bin\pnmedia.exe moved aside, as an install from before W14'
        # E6 What's new: a person who last saw 0.34.0 (the state the first start of an E6 build would have saved then)
        $wn = Join-Path $Data 'state\whatsnew.json'
        [void](New-Item -ItemType Directory -Force (Split-Path $wn)); [IO.File]::WriteAllText($wn, '{"lastSeen": "0.34.0"}', (New-Object Text.UTF8Encoding $false))
    }
    if ($Installer) {
        if (-not (Test-Path $Installer)) { throw "no installer at $Installer" }
        $ip = Start-Process -FilePath $Installer -ArgumentList '/S' -PassThru -Wait
        Check 'the Dev installer runs (silent)' ($ip.ExitCode -eq 0) "exit $($ip.ExitCode)"
    }
    # other sessions install their own Dev builds: the report names the one this run drove
    $ver = Get-Content (Join-Path (Split-Path $App) 'core\VERSION') -ErrorAction SilentlyContinue
    Note "installed Dev build: $(if ($ver) { $ver } else { 'unknown (no core\VERSION)' })"
    # a run must drive the build it was asked for: a wrong or stale installer fails here, not 60 checks later
    if ($Installer -and $Expect -ne 'any') { Check "the installed build is the one asked for ($Expect)" ([bool]$ver -and [bool]$Expect -and ($ver -match "-$([regex]::Escape($Expect))$")) "core\VERSION $ver" }
    if ($UpdateFrom) { Check 'update path: the update installed another build than the older one' ([bool]$ver -and $ver -ne $verOld) "$verOld -> $ver" }
    if ($Ai -eq 'api') {
        if ([PnWin]::CredExists($CredTarget)) { Note 'the Dev line already had a Claude key in Credential Manager: used it, left it' }
        else {
            $k = Secret-Value 'CLAUDE_API'
            if (-not $k) { throw 'CLAUDE_API is not in the secrets file' }
            [PnWin]::CredSet($CredTarget, 'Pacenote Dev', $k); $k = $null; $keyCreated = $true
        }
    } elseif ([PnWin]::CredExists($CredTarget)) { throw 'The Dev line has a Claude key in Credential Manager: -Ai code needs none (remove it in Settings first)' }

    $meetEnd = -not $NoMeetingEnd
    # ---------- start the app with the audio files ----------
    $epoch = Join-Path $env:TEMP "pn-live-call-epoch-$runId.txt"
    $env:PN_AUDIO_FILE_MIC = Join-Path $Audio 'me.wav'
    $env:PN_AUDIO_FILE_SYSTEM = Join-Path $Audio 'them.wav'
    if ($meetEnd) {
        # D10: after a file ends audiocap plays a quiet room (about 0.001), louder than the silence thresholds (mic
        # 0.001, call 0.0005), so neither side would ever count as quiet. Both files therefore go on for 90 s as a
        # line hiss below their threshold (mic +-16 LSB, call +-6 LSB of 16-bit, never exact zeros), as a hung-up call does.
        $pad = "import sys, wave, random; random.seed(7); r = wave.open(sys.argv[1]); p = r.getparams(); d = r.readframes(p.nframes); r.close(); a = int(sys.argv[3]); n = p.framerate * 90 * p.nchannels; w = wave.open(sys.argv[2], 'wb'); w.setparams(p); w.writeframes(d + b''.join(random.randint(-a, a).to_bytes(2, 'little', signed=True) for _ in range(n))); w.close()"
        foreach ($side in @(@('them', 'SYSTEM', 6), @('me', 'MIC', 16))) {
            $padded = Join-Path $env:TEMP "pn-live-call-$($side[0])-$runId.wav"
            & (Join-Path $Data 'venv\Scripts\python.exe') -I -c $pad (Join-Path $Audio "$($side[0]).wav") $padded $side[2]
            if (Test-Path $padded) { Set-Item "Env:PN_AUDIO_FILE_$($side[1])" $padded } else { Note "meeting end: the padded $($side[0]).wav was not written, the 20 s rule cannot be shown" }
        }
    }
    $env:PN_AUDIO_EPOCH_FILE = $epoch
    $proc = Start-Process -FilePath $App -PassThru
    Remove-Item Env:PN_AUDIO_FILE_MIC, Env:PN_AUDIO_FILE_SYSTEM, Env:PN_AUDIO_EPOCH_FILE
    $main = Wait-Until { Main-Window } 40
    Check 'app starts, main window' ([bool]$main) $(if ($main) { $main.Current.Name })
    if (-not $main) { throw 'no main window' }
    # first run guide (a fresh data folder): skip to Home
    if (Find (L 'app.skip') 'Button' 3) { Note 'the first-run guide was open: skipped through it' ; for ($i = 0; $i -lt 8 -and (Find (L 'app.skip') 'Button' 2); $i++) { [void](Click-Name (L 'app.skip')) } ; [void](Click-Name (L 'firstrun.ready.finish') 'Button' 3) }
    $titleBox = Find (L 'home.call.title') 'Edit' 90
    Check 'Home: Start a call form' ([bool]$titleBox)
    Shot 'home'
    $homeText = Text-Of (Main-Window)
    if ($UpdateFrom) {
        # E6: after the update Home shows what is new since 0.34.0; Got it saves this version and the card goes
        $wy = Get-Content -Raw -Encoding UTF8 (Join-Path $Here '..\..\..\rules\whatsnew-windows.yaml')
        $wTitles = @([regex]::Matches($wy, '(?m)^\s+title_(en|uk): "(.+)"') | ForEach-Object { $_.Groups[2].Value })
        $wx = Wait-Until { $x = Text-Of (Main-Window); if ($x -match (Rx 'w15.whatsnew.title')) { $x } } 15
        Check "What's new: Home shows the items since the last version seen (E6)" ([bool]$wx -and [bool]($wTitles | Where-Object { $wx.Contains($_) })) "$(@($wTitles | Where-Object { $wx -and $wx.Contains($_) }).Count) item titles shown"
        if ($wx) {
            Shot 'whatsnew'
            [void](Click-Name (L 'w15.whatsnew.ok') 'Button' 5)
            $gone = Wait-Until { -not (Find-In (Main-Window) (L 'w15.whatsnew.ok') 'Button') } 10
            $saved = try { (Get-Content -Raw (Join-Path $Data 'state\whatsnew.json') | ConvertFrom-Json).lastSeen } catch { '' }
            Check "What's new: Got it closes the card and saves this version" ([bool]$gone -and $saved -and $saved -ne '0.34.0') "lastSeen $saved"
        }
        $homeText = Text-Of (Main-Window)
    }
    Check 'Home: AI is available (no "needs key" note)' (-not ($homeText -match (Rx 'home.call.needsKey'))) ''
    # an installed build that was updated keeps its speech engine: Start call must not wait for a reinstall, unless
    # the new build pins other packages (its core.lock differs from the lock in component.json): then the packages
    # step is the person's by design (setup.rs, the_status_follows_the_pins_so_a_new_build_updates_every_pc)
    $needsEngine = $homeText -match (Rx 'home.call.needsEngine')
    $lockNew = try { (Get-FileHash -Algorithm SHA256 (Join-Path (Split-Path $App) 'core\core.lock') -ErrorAction Stop).Hash.ToLower() } catch { '' }
    $lockHave = try { (Get-Content -Raw (Join-Path $Data 'component.json') -ErrorAction Stop | ConvertFrom-Json).lock } catch { '' }
    $lockChanged = [bool]$lockNew -and [bool]$lockHave -and $lockNew -ne $lockHave
    if ($lockChanged) {
        Note "the new build pins other packages (core.lock $($lockNew.Substring(0,8)), installed $($lockHave.Substring(0,8))): Home asks for the speech engine by design"
        Check 'Home: a new core.lock asks for the speech engine ("install it first" note)' $needsEngine
    } else {
        Check 'Home: the speech engine is ready (no "install it first" note)' (-not $needsEngine)
    }
    if ($UpdateFrom) {
        $pm = Join-Path $Data 'bin\pnmedia.exe'
        Check 'update path: the update put bin\pnmedia.exe back with no reinstall' ((Test-Path $pm) -and -not $needsEngine)
        if (Test-Path $pm) { Remove-Item -Force "$pm.qa-before-update" -ErrorAction SilentlyContinue }
    }
    if ($needsEngine) {
        # as a person would: Settings, Install the speech engine, wait, back to Home
        [void](Click-Name (L 'nav.settings') 'Button' 5)
        $todo = [regex]::Match((Text-Of (Main-Window)), (Rx-Lead 'firstrun.engine.todo') + '[^\n]*').Value
        Note "the window asked for the speech engine again: $todo"
        # Settings names the button settings.engine.install; the first run names it firstrun.engine.install
        if ((Click-Name (L 'settings.engine.install') 'Button' 10) -or (Click-Name (L 'firstrun.engine.install') 'Button' 3)) {
            $ready = Wait-Until { $w = Text-Of (Main-Window); ($w -match (Rx 'firstrun.engine.ready')) -or ($w -match (Rx 'settings.engine.installed')) } 900 2000
            Check 'Settings: the speech engine installs again' ([bool]$ready)
        } else { Check 'Settings: Install the speech engine button' $false }
        [void](Click-Name (L 'nav.home') 'Button' 5)
        $titleBox = Find (L 'home.call.title') 'Edit' 30
        $homeText = Text-Of (Main-Window)
    }
    $acct = ($homeText -split "`n" | Where-Object { $_ -match 'Pacenote|акаунт|account' } | Select-Object -First 1)
    Note "Home account line: $acct"

    # ---------- start the call ----------
    Type-Into $titleBox $Title
    $lang = Find (L 'home.call.lang') 'ComboBox' 5
    if ($lang) {
        try { $lang.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand(); Start-Sleep -Milliseconds 300 } catch {}
        $en = Find (L 'lang.speak.en') 'ListItem' 5
        if ($en) { [void](Press $en) } else { $lang.SetFocus(); [System.Windows.Forms.SendKeys]::SendWait('{HOME}') }
        try { $lang.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Collapse() } catch {}
    }
    Start-Sleep -Milliseconds 500
    # ---------- the brief before the call (Prepare) ----------
    $ctxBox = Find (L 'prep.context') 'Edit' 5
    Check 'Home: Brief before the call card' ([bool]$ctxBox)
    if ($ctxBox -and $Ai -eq 'api') {
        Type-Into $ctxBox 'Emily from Northwind Logistics: pilot rollout, price against Fleetwise, security review with their IT.'
        Start-Sleep -Milliseconds 400
        $prepAt = Get-Date
        # from W13 the button is the Meeting Sheet's "Prepare brief" (sheet.prepare); older builds say prep.run
        if ((Click-Name (L 'sheet.prepare') 'Button' 5) -or (Click-Name (L 'prep.run') 'Button' 2)) {
            $pr = Wait-Until { $x = Text-Of (Main-Window); if ($x -match (Rx-Lead 'prep.joins')) { 'joins' } elseif ($x -match (Rx-Lead 'prep.otherTitle')) { 'other title' } elseif ($x -match (Rx-Lead 'problem.prepare')) { 'problem' } } 240 1000
            Check 'Prepare: the brief is ready and joins this call' ($pr -eq 'joins') $(if ($pr) { "$pr after {0:N0} s" -f ((Get-Date) - $prepAt).TotalSeconds } else { 'no answer in 240 s' })
            Shot 'prepared'
            # C12: the Meeting Sheet's Export, PDF (printed by Edge in the background) and Markdown, through the Save dialog
            if ($pr -eq 'joins' -and (Click-Name (L 'sheet.tab.export') $null 10)) {
                foreach ($fx in @(@{ f = 'pdf'; ext = 'pdf'; ok = { (Test-Path $tx) -and ((Get-Item $tx).Length -gt 1000) -and ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($tx), 0, 4) -eq '%PDF') } }, @{ f = 'md'; ext = 'md'; ok = { (Test-Path $tx) -and ((Get-Content -Raw -Encoding UTF8 $tx) -match 'Northwind|Emily') } })) {
                    $tx = Join-Path $Shots "$runId-sheet.$($fx.ext)"
                    $radio = Find (L "sheet.export.f.$($fx.f)") $null 10
                    if ($radio) { [void](Press $radio) }
                    if (Click-Name (L 'sheet.export.go') 'Button' 10) {
                        $ok = Save-In-Dialog $tx $fx.ok
                        $said = Wait-Until { (Text-Of (Main-Window)) -match (Rx-Lead 'sheet.export.saved') } 10
                        Check "Meeting Sheet: Export $($fx.f) writes the file" ($ok -and [bool]$said) $(if ($ok) { "$tx, $((Get-Item $tx).Length) bytes" } else { ((Text-Of (Main-Window)) -split "`n" | Where-Object { $_ -match (Rx-Lead 'problem.sheet') + '|' + (Rx-Lead 'sheet.export.error.pdf_failed') + '|' + (Rx-Lead 'sheet.export.error.no_edge') } | Select-Object -First 1) })
                    } else { Check "Meeting Sheet: Export $($fx.f) button" $false }
                }
                Shot 'sheet-export'
                [void](Click-Name (L 'sheet.tab.sheet') $null 5)
            } elseif ($pr -eq 'joins') { Check 'Meeting Sheet: the Export tab' $false }
        } else { Check 'Prepare button' $false }
    } elseif ($ctxBox) { Note 'Prepare skipped: it runs on the Claude API key only (-Ai code)' }
    $started = Click-Name (L 'home.call.start')
    Check 'Start call pressed' $started
    $tStart = Get-Date
    # this call's status only: a recorder that died leaves its last status behind
    $rec = Wait-Until { $s = Status; if ($s -and $s.state -eq 'recording' -and $s.file -and $s.file -match "qa-$runId") { $s } } 180 1000
    Check 'recorder reaches recording' ([bool]$rec) $(if ($rec) { "after {0:N0} s" -f ((Get-Date) - $tStart).TotalSeconds } else { "state: $((Status).state)" })
    if (-not $rec) { Shot 'no-recording'; throw 'the call did not start' }
    $md = $rec.file; $tipsFile = $rec.tips_file; $inbox = $rec.inbox_file
    $e0 = Wait-Until { if (Test-Path $epoch) { [double](Get-Content $epoch) } } 120
    $audio0 = if ($e0) { [DateTimeOffset]::FromUnixTimeMilliseconds([int64]($e0 * 1000)).LocalDateTime } else { Get-Date }
    Check 'audio files feed the recorder (epoch file written)' ([bool]$e0)
    # D10 meeting end: a meeting app holds the microphone (audiocap.exe copied as C:\pn-qa-zoom\Zoom.exe, a real WASAPI
    # capture session, its sound thrown away) and lets go at 258 s, after the audio's longest pause (19.9 s at 236.8 s);
    # the pauses left are 11 s at most, so the 20 s rule may fire only once the audio has ended (335 s)
    $zoomExe = 'C:\pn-qa-zoom\Zoom.exe'
    $meetOn = $meetEnd
    if ($meetOn) {
        [void](New-Item -ItemType Directory -Force (Split-Path $zoomExe))
        Copy-Item (Join-Path $Data 'bin\audiocap.exe') $zoomExe -Force
        Start-Process cmd.exe -ArgumentList '/c', "$zoomExe --source mic --seconds 900 >nul 2>nul" -WindowStyle Hidden
        $held = Wait-Until { $h = Join-Path $Data 'state\mic-holders.json'; if ((Test-Path $h) -and ((Get-Content -Raw $h) -match 'Zoom\.exe')) { $true } } 20
        Check 'meeting end: the shell lists the meeting app holding the microphone (mic-holders.json)' ([bool]$held)
    }
    $tw = Wait-Until { Tips-Window } 30
    Check 'tips window opens' ([bool]$tw)
    if ($tw) {
        $h = [IntPtr]$tw.Current.NativeWindowHandle; $aff = 0; [void][PnWin]::GetWindowDisplayAffinity($h, [ref]$aff)
        Check 'tips window visible' ([PnWin]::IsWindowVisible($h))
        Check 'tips window hidden from capture (WDA_EXCLUDEFROMCAPTURE)' ($aff -eq 0x11) ("affinity 0x{0:X}" -f $aff)
    }
    $sw = Wait-Until { Strip-Window } 15
    Check 'call strip window opens' ([bool]$sw)
    if ($sw) {
        $h = [IntPtr]$sw.Current.NativeWindowHandle; $aff = 0; [void][PnWin]::GetWindowDisplayAffinity($h, [ref]$aff)
        Check 'call strip visible and hidden from capture' (([PnWin]::IsWindowVisible($h)) -and $aff -eq 0x11) ("affinity 0x{0:X}" -f $aff)
        $miss = @('strip.tips', 'strip.pause', 'strip.help', 'strip.mute', 'strip.end' | Where-Object { -not (Strip-Button $_) })
        Check 'call strip: tips, pause, HELP NOW, microphone, End call buttons' ($miss.Count -eq 0) $(if ($miss) { "missing: $($miss -join ', ')" })
        # the strip keeps itself above the tips window (QA 18.12): nothing lies over its buttons
        $over = @(foreach ($k in 'strip.tips', 'strip.pause', 'strip.help', 'strip.mute', 'strip.end') {
            $b = Strip-Button $k; if (-not $b) { continue }
            $r = $b.Current.BoundingRectangle; if ($r.IsEmpty) { continue }
            $at = [PnWin]::TopAt([int]($r.X + $r.Width / 2), [int]($r.Y + $r.Height / 2))
            if ($at -ne $h) { "$k under '$([PnWin]::TitleOf($at))'" } })
        Check 'call strip lies above every other window (tips window included)' ($over.Count -eq 0) ($over -join ', ')
    }
    Start-Sleep 3
    Shot 'call'
    $callText = Text-Of (Main-Window)
    Check 'call strip: Recording and End call' (($callText -match (Rx 'call.state.recording')) -and ($callText -match (Rx 'call.end'))) ''

    # ---------- the cues ----------
    $cueAt = @{}; foreach ($c in $tl.cues) { $cueAt[$c.name] = $audio0.AddSeconds([double]$c.at) }
    if ($meetOn) {
        # a pause pressed right after the other side spoke and a mute while the other side talks, each over 60 s: no
        # recording warning, no meeting end question, no stop (the pause and the mute count as sound)
        $cueAt['pause'] = $audio0.AddSeconds(78.4); $cueAt['resume'] = $audio0.AddSeconds(141.6)   # 63 s, from right after Mike's line to just before Emily's Fleetwise line (142 s)
        $cueAt['unmute'] = $audio0.AddSeconds(222)   # the mute stays at the timeline's 152.35 s, before the drilling line (153.06 s)
    }
    # samples status.json each second until $until: the most silent seconds, the warnings the tips page would show
    # (feed.js sysState: notRecording mic>=60 and call>=60, cantHear call>=45 and mic>=15), any question and the state
    function Watch-Status([datetime]$until) {
        $w = [ordered]@{ n = 0; mic = 0; call = 0; warn = @(); ask = $false; stopped = $false; muteWarn = 0 }
        while ((Get-Date) -lt $until) {
            $s = Status
            if ($s) {
                $w.n++
                if ($s.mic_silent_s -gt $w.mic) { $w.mic = [int]$s.mic_silent_s }
                if ($s.call_silent_s -gt $w.call) { $w.call = [int]$s.call_silent_s }
                if ($s.mic_silent_s -ge 60 -and $s.call_silent_s -ge 60) { $w.warn += 'notRecording' }
                elseif ($s.call_silent_s -ge 45 -and $s.mic_silent_s -ge 15) { $w.warn += 'cantHear' }
                if ($s.meeting_end) { $w.ask = $true }
                if ($s.state -ne 'recording' -or $s.end_reason) { $w.stopped = $true }
                if ($s.mic_muted_warn -gt $w.muteWarn) { $w.muteWarn = [int]$s.mic_muted_warn }
            }
            Start-Sleep 1
        }
        $w.warn = @($w.warn | Select-Object -Unique); [pscustomobject]$w
    }
    function Watch-Text($w) { "$($w.n) samples, most silent mic $($w.mic) s, call $($w.call) s, warnings: $(if ($w.warn) { $w.warn -join ', ' } else { 'none' }), question: $($w.ask), stopped: $($w.stopped)" }
    function Wait-Cue([string]$name) { $d = ($cueAt[$name] - (Get-Date)).TotalSeconds; if ($d -gt 0) { Start-Sleep -Milliseconds ([int]($d * 1000)) } }
    function Inbox-Has([string]$pattern) { Wait-Until { (Read-Lines $inbox) -match $pattern } 5 }
    $muted = Join-Path $Data 'control\mic_muted'
    # a shortcut as a person presses it; the shell logs every press it receives, so a lost synthetic key is retried
    # (and named in the report) instead of being taken for a broken shortcut
    function Hotkey([char]$k) {
        for ($try = 1; $try -le 3; $try++) {
            $at = Get-Date
            [PnWin]::CtrlAlt($k)
            if (Wait-Until { @(Log-Since 'window.log' $at.AddSeconds(-1) | Where-Object { $_ -match "shortcut control\+alt\+Key$k pressed" }).Count } 3) {
                if ($try -gt 1) { Note "Ctrl+Alt+$k reached the app on try $try (a synthetic key was lost)" }
                return $true
            }
        }
        Note "Ctrl+Alt+${k}: the shell logged no press in 3 tries (window in front: '$([PnWin]::Front())')"; return $false
    }

    Wait-Cue 'pause'
    $pauseBtn = if ($tw) { Find-In (Tips-Window) (L 'tips.pause') 'Button' } else { $null }
    if ($pauseBtn) { [void](Click-Real $pauseBtn); Start-Sleep -Milliseconds 300; Note "after the click on the tips window pause button the window in front is '$([PnWin]::Front())'"; $how = "the tips window button '$($pauseBtn.Current.Name)'" } else { [void](Hotkey 'P'); $how = 'Ctrl+Alt+P (no pause button found in the tips window)' }
    $ok = [bool](Inbox-Has 'tips_paused.*on')
    if (-not $ok -and $pauseBtn) { Note "the tips window pause button did not act (offscreen: $($pauseBtn.Current.IsOffscreen)); pressed Ctrl+Alt+P"; [void](Hotkey 'P'); [void](Inbox-Has 'tips_paused.*on') }
    if (-not $ok -and $pauseBtn -and (Inbox-Has 'tips_paused.*on')) { $ok = $true; $how += ', then Ctrl+Alt+P (the click did not act)' }
    Check 'pause tips' $ok $how
    if ($meetOn) {
        $pw = Watch-Status $cueAt['resume']
        Check 'pause over 60 s: no recording warning, no question, no stop' ((-not $pw.warn) -and -not $pw.ask -and -not $pw.stopped -and $pw.n -gt 30) (Watch-Text $pw)
    }
    Wait-Cue 'resume'
    $rb = Strip-Button 'strip.resume'
    if ($rb) { [void](Click-Real $rb); $how = 'the call strip button' } else { [void](Hotkey 'P'); $how = 'Ctrl+Alt+P (no Resume tips button on the call strip)' }
    $ok = [bool](Inbox-Has 'tips_paused.*off')
    if (-not $ok -and $rb) { $rb = Strip-Button 'strip.resume'; if ($rb) { Note 'the call strip Resume button: a second click'; [void](Click-Real $rb); $ok = [bool](Inbox-Has 'tips_paused.*off') } }
    if (-not $ok -and $rb) { Note 'the call strip Resume button did not act; pressed Ctrl+Alt+P'; [void](Hotkey 'P'); [void](Inbox-Has 'tips_paused.*off') }
    Check 'resume tips (call strip)' $ok $how
    $tr0 = (Read-Lines $md).Count     # checked after the mute: waiting here would push the mute past its cue
    Wait-Cue 'mute'
    [void](Hotkey 'M')
    Check 'mute the microphone (Ctrl+Alt+M)' ([bool](Wait-Until { Test-Path $muted } 5))
    if ($meetOn) {
        $mw = Watch-Status $cueAt['unmute']
        Check 'mute over 60 s while the other side talks: no recording warning, no question, no stop' ((-not $mw.warn) -and -not $mw.ask -and -not $mw.stopped -and $mw.n -gt 30) (Watch-Text $mw)
        Note "the mute notice (other side 60 s since the mute) was raised $($mw.muteWarn) time(s) during the mute"
    }
    if ($meetOn) { Check 'recording goes on after Resume (the transcript grows)' ((Read-Lines $md).Count -gt $tr0) "$tr0 lines at Resume, $((Read-Lines $md).Count) at the unmute" }
    Wait-Cue 'unmute'
    $ub = Strip-Button 'strip.unmute'
    if ($ub) { [void](Click-Real $ub); $how = 'the call strip button' } else { [void](Hotkey 'M'); $how = 'Ctrl+Alt+M (no microphone-on button on the call strip)' }
    $ok = [bool](Wait-Until { -not (Test-Path $muted) } 5)
    if (-not $ok -and $ub) { $ub = Strip-Button 'strip.unmute'; if ($ub) { Note 'the call strip microphone button: a second click'; [void](Click-Real $ub); $ok = [bool](Wait-Until { -not (Test-Path $muted) } 5) } }
    if (-not $ok) { Note 'unmute did not act the first way; pressed Ctrl+Alt+M'; [void](Hotkey 'M'); [void](Wait-Until { -not (Test-Path $muted) } 5) }
    Check 'unmute (call strip)' $ok $how
    Wait-Cue 'help_now'
    $sosAt = Get-Date; $atSos = (Read-Lines $tipsFile).Count
    [void](Hotkey 'H')
    Check 'HELP NOW (Ctrl+Alt+H) reaches the engine inbox' ([bool](Inbox-Has '"sos"'))
    Start-Sleep 20
    $midLines = (Read-Lines $tipsFile).Count
    if ($meetOn -and $HoldMic) {
        Note 'meeting end: -HoldMic, the meeting app keeps the microphone to the end'
        $early = $null
        while ((Get-Date) -lt $audio0.AddSeconds(333)) { $s = Status; if ($s -and ($s.meeting_end -or $s.end_reason -eq 'meeting_end')) { $early = Get-Date; break }; Start-Sleep 1 }
        Check 'meeting end: no question while the meeting app holds the microphone' (-not $early)
    } elseif ($meetOn) {
        $rel = $audio0.AddSeconds(258); $d = ($rel - (Get-Date)).TotalSeconds; if ($d -gt 0) { Start-Sleep -Milliseconds ([int]($d * 1000)) }
        Get-Process Zoom -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $zoomExe } | Stop-Process -Force
        $relAt = Get-Date
        Note ("meeting end: the meeting app let go of the microphone at {0:N0} s of the audio" -f ($relAt - $audio0).TotalSeconds)
        # no ask while the call still has sound (pauses of 11 s at most)
        $early = $null
        while ((Get-Date) -lt $audio0.AddSeconds(333)) { $s = Status; if ($s -and ($s.meeting_end -or $s.end_reason -eq 'meeting_end')) { $early = Get-Date; break }; Start-Sleep 1 }
        Check 'meeting end: no ask during the pauses of a call that still has sound' (-not $early) $(if ($early) { "asked at {0:N0} s of the audio" -f ($early - $audio0).TotalSeconds })
    }
    Wait-Cue 'end'
    Start-Sleep 6
    Shot 'call-late'
    $tipLines = Read-Lines $tipsFile
    Check 'tips were shown during the call' ($tipLines.Count -ge 2) "$($tipLines.Count) lines in the tips file"

    # ---------- end the call ----------
    $tEnd = Get-Date
    $byRule = $false
    if ($meetOn -and $HoldMic) {
        # call silent since 335 s, mic quiet from about 332 s: Can't hear at call 45 s and mic 15 s, so about 45 to 48 s
        $cantAt = $null; $q = $false; $st = $false
        while ((Get-Date) -lt $audio0.AddSeconds(335 + 56)) {
            $s = Status
            if ($s) {
                if (-not $cantAt -and $s.call_silent_s -ge 45 -and $s.mic_silent_s -ge 15) { $cantAt = Get-Date }
                if ($s.meeting_end) { $q = $true }
                if ($s.state -ne 'recording' -or $s.end_reason) { $st = $true }
            }
            Start-Sleep 1
        }
        $cs = if ($cantAt) { ($cantAt - $audio0).TotalSeconds - 335 } else { -1 }
        Check "Can't hear the call: on time after the call's sound stops while the microphone is held (45 to 50 s)" ($cs -ge 45 -and $cs -le 50) $(if ($cantAt) { '{0:N0} s after the sound ended' -f $cs } else { 'never within 56 s' })
        $tw2 = Tips-Window; $tt = if ($tw2) { Text-Of $tw2 } else { '' }
        Note "tips window text at the end: $(($tt -split "`n" | Where-Object { $_ -match 'чути|hear|запис' } | Select-Object -First 2) -join ' | ')"
        Check 'held microphone: no question and no stop while the call is silent' (-not $q -and -not $st)
    } elseif ($meetOn -and -not $early) {
        # the audio ended at 335 s: 20 s of system quiet, then the ask, then the stop 5 s later
        $askAt = $null; $stopAt = $null
        $until = $audio0.AddSeconds(335 + 60)
        while ((Get-Date) -lt $until) {
            $s = Status
            if (-not $askAt -and $s -and $s.meeting_end) { $askAt = Get-Date }
            if ($s -and ($s.end_reason -eq 'meeting_end' -or $s.state -ne 'recording')) { $stopAt = Get-Date; break }
            Start-Sleep 1
        }
        $sec = { param($x) if ($x) { '{0:N0} s' -f ($x - $audio0).TotalSeconds } else { 'never' } }
        $quiet = if ($stopAt) { ($stopAt - $audio0).TotalSeconds - 335 } else { -1 }
        $askQ = if ($askAt) { ($askAt - $audio0).TotalSeconds - 335 } else { -1 }
        # the expected timing from the end of the sound: 20 s of quiet, the status write and tick steps, the two steps
        # of the question: the question at 24 to 29 s, the stop at 30 to 35 s (a08c39a7)
        Check 'meeting end: the question about 24 to 29 s after the sound ends' ($askQ -ge 24 -and $askQ -le 29) $(if ($askAt) { '{0:N1} s (audio ended at 335 s, question at {1:N1} s of the audio)' -f $askQ, ($askAt - $audio0).TotalSeconds } else { 'no question' })
        Check 'meeting end: the call stops by itself about 30 to 35 s after the sound ends' ([bool]$stopAt -and $quiet -ge 30 -and $quiet -le 35) $(if ($stopAt) { '{0:N1} s (stopped at {1:N1} s of the audio)' -f $quiet, ($stopAt - $audio0).TotalSeconds } else { 'not stopped within 60 s' })
        $byRule = [bool]$stopAt
        $tEnd = Get-Date
    }
    if (-not $byRule) { Check 'End call pressed' (Click-Name (L 'call.end')) }
    $ended = Wait-Until { Find-In (Main-Window) (L 'after.window') } 120 1000
    Check 'Call ended screen' ([bool]$ended) $(if ($ended) { "after {0:N0} s" -f ((Get-Date) - $tEnd).TotalSeconds })
    # as on the Mac, the tips window stays after the call and shows that it ended (the pill), until closed
    Check 'tips window stays after the call (Mac parity)' ([bool](Tips-Window))
    $q = Wait-Until { Find-In (Main-Window) (L 'after.summary' | ForEach-Object { ($_ -split '\{')[0] }) -Prefix } 90 1000
    Check 'quality line' ([bool]$q) $(if ($q) { $q.Current.Name })
    Shot 'ended'
    $notesMd = Wait-Until { $d = Split-Path $md; Get-ChildItem -Recurse -Filter '*.notes.md' $d -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $tStart } | Select-Object -First 1 } $NotesTimeout 2000
    Check 'notes written' ([bool]$notesMd) $(if ($notesMd) { "after {0:N0} s" -f ((Get-Date) - $tEnd).TotalSeconds } else { (Log-Since 'notes.log' $tEnd | Select-Object -Last 2) -join ' | ' })
    $nv = Wait-Until { Find-In (Main-Window) (L 'notes.title') } 20
    Shot 'notes'
    Check 'notes shown in the Call ended view' ([bool]$nv)
    # Copy and Save as Markdown under the notes (Mac parity: the notes view's Copy and Save as)
    $nc = Find (L 'after.copy') 'Button' 10
    if ($nc) {
        Set-Clipboard -Value 'pn-qa-empty'
        [void](Click-Real $nc); Start-Sleep 1
        $clip = Get-Clipboard -Raw
        Check 'notes: Copy puts the notes on the clipboard' ($clip -match 'Friday') "$($clip.Length) characters"
    } else { Check 'notes: Copy button' $false }
    $ns = Find (L 'tr.saveMd') 'Button' 5
    if ($ns) {
        [void](Click-Real $ns)
        $dlg = Wait-Until { $w = Windows-Of $proc.Id | Where-Object { $_.Current.ClassName -eq '#32770' } | Select-Object -First 1; if (-not $w) { $m = Main-Window; if ($m) { $w = $m.FindFirst([System.Windows.Automation.TreeScope]::Children, (New-Object System.Windows.Automation.PropertyCondition($AE::ClassNameProperty, '#32770'))) } }; $w } 15
        if ($dlg) {
            $target = Join-Path $Shots "$runId-notes.md"
            # the dialog opens in front with the file name box focused, as for a person: type the name and Enter
            # (its UI Automation times out while it fills the folder view)
            Start-Sleep 2
            $front = [PnWin]::Front()
            Set-Clipboard -Value $target
            [PnWin]::Ctrl(0x41); Start-Sleep -Milliseconds 200; [PnWin]::Ctrl(0x56); Start-Sleep -Milliseconds 400
            [PnWin]::Key(0x0D)
            $saved = Wait-Until { (Test-Path $target) -and ((Get-Content -Raw -Encoding UTF8 $target) -match 'Friday') } 10
            if (-not $saved) { Note "Save as: no file after typing the name (window in front was '$front'): Esc"; [PnWin]::Key(0x1B); Start-Sleep 1 }
            Check 'notes: Save as Markdown writes the file' ([bool]$saved) $target
            Check 'notes: the window says it is saved' ([bool](Wait-Until { (Text-Of (Main-Window)) -match (Rx-Lead 'export.saved') } 5))
        } else { Check 'notes: Save as opens the save dialog' $false }
    } else { Check 'notes: Save as Markdown button' $false }

    # ---------- what the files say ----------
    $tr = if (Test-Path $md) { Get-Content -Raw -Encoding UTF8 $md } else { '' }
    Check 'transcript: the other side (Fleetwise)' ($tr -match 'Fleetwise')
    Check 'transcript: my side (two year)' ($tr -match 'two.year|2.year')
    Check 'transcript: the muted line is not there (drilling)' (-not ($tr -match 'drilling'))
    Check 'transcript: the paused part is not there (Salt Lake)' (-not ($tr -match 'Salt Lake'))
    $after = @($tipLines | Select-Object -Skip $atSos | Where-Object { $_ -match '"kind"\s*:\s*"(answer|tip)"' })
    Check 'a tip or answer after HELP NOW' ($after.Count -ge 1) "$($after.Count) after the press ($atSos lines before it, $midLines 20 s after it)"
    Check 'a tip on the price objection' ([bool]($tipLines -match 'price|pric|discount|Fleetwise|value|objection')) ''
    $nt = if ($notesMd) { Get-Content -Raw -Encoding UTF8 $notesMd.FullName } else { '' }
    Check 'notes: the action item (Friday)' ($nt -match 'Friday')
    Check 'notes: the security package (SOC 2)' ($nt -match 'SOC ?2')
    $h1 = ($nt -split "`r?`n" | Where-Object { $_ -match '^# ' } | Select-Object -First 1)
    Check 'notes: the heading is the typed title, not the file slug' ([bool]$h1 -and $h1.Contains($Title)) "$h1"
    $bad = @([regex]::Matches($nt, '\d{4}-\d{2}-\d{2} the \d+(st|nd|rd|th)|the \d+(st|nd|rd|th) \(\d{4}-\d{2}-\d{2}\)') | ForEach-Object { $_.Value })
    Check 'notes: each date written once (no "the 7th (2027-01-07)" pairs)' ($bad.Count -eq 0) (($bad | Select-Object -First 3) -join ' | ')
    # 'next Wednesday' (Emily takes the pricing to Daniel): the first Wednesday after the call day, one date everywhere
    $wed = $tStart.Date.AddDays(1); while ($wed.DayOfWeek -ne 'Wednesday') { $wed = $wed.AddDays(1) }
    $dd = @([regex]::Matches($nt, '(?i)(takes?|pricing to)[^\d\r\n]{0,20}Daniel[^\d\r\n]{0,15}(\d{4}-\d{2}-\d{2})') | ForEach-Object { $_.Groups[2].Value } | Select-Object -Unique)
    Check "notes: 'next Wednesday' is one date, $($wed.ToString('yyyy-MM-dd'))" (($dd.Count -ge 1) -and -not ($dd | Where-Object { $_ -ne $wed.ToString('yyyy-MM-dd') })) (($dd -join ', '))
    $stem = [IO.Path]::GetFileNameWithoutExtension($md)
    $qj = Get-ChildItem -Recurse -Filter "$stem.quality.json" (Split-Path $md) -ErrorAction SilentlyContinue | Select-Object -First 1
    Check 'quality.json written' ([bool]$qj)
    $errs = @(Log-Since 'window.log' $t0run | Where-Object { $_ -match 'page error|not started' })
    foreach ($x in @(Log-Since 'window.log' $t0run | Where-Object { $_ -match 'not on Windows yet' } | Select-Object -Unique)) { Note "tips page asked for something Windows has not yet: $x" }
    Check 'tips page log: no page errors' ($errs.Count -eq 0) (($errs | Select-Object -First 3) -join ' | ')
    $wl = @(Log-Since 'window.log' $t0run | Where-Object { $_ -match 'tips engine started' })
    Check "tips engine started on route $Ai" ([bool]($wl -match "AI: $Ai")) (($wl | Select-Object -First 1) -join '')

    # ---------- Home history, the call page, follow-up, search ----------
    Check 'Back to Home' (Click-Name (L 'after.home'))
    $row = Find (L 'home.recent.open' @{ title = $Title }) 'Button' 20
    Check 'Home: the call in Recent calls' ([bool]$row)
    Shot 'home-after'
    if ($row) {
        [void](Press $row)
        $sum = Find (L 'callpage.tab.summary') $null 20
        Check 'call page opens (tabs)' ([bool]$sum)
        # H14 (PB-164): the call page's switch, from the click until its data shows, as the Mac writes it
        $sw = Wait-Until { $x = @(App-Lines | Where-Object { $_ -match 'call page: switch \d+ ms' }); if ($x.Count) { $x[-1] } } 10
        Check 'app.log: the call page switch line' ([bool]$sw) "$sw"
        Shot 'callpage'
        foreach ($tab in 'transcript', 'tips') { $x = Find (L "callpage.tab.$tab") $null 5; if ($x) { [void](Press $x); Start-Sleep 1; Shot "callpage-$tab" } }
        $tt = Text-Of (Main-Window)
        Check 'call page: tips tab lists tips' (-not ($tt -match (Rx 'callpage.tips.empty')))
        $fu = Find (L 'callpage.tab.followup') $null 5
        if ($fu) {
            [void](Press $fu)
            Check 'Follow-up: Write a follow-up email' (Click-Name (L 'callpage.followup.make') 'Button' 10)
            $copy = Find (L 'callpage.followup.copy') 'Button' 180
            Check 'Follow-up: draft written' ([bool]$copy) $(if (-not $copy) { (Text-Of (Main-Window)) -split "`n" | Where-Object { $_ -match ((Rx 'problem.followup') + '|' + (Rx 'callpage.followup.noKey')) } | Select-Object -First 1 })
            Shot 'followup'
            if ($copy) {
                Set-Clipboard -Value 'pn-qa-empty'
                [void](Click-Real $copy); Start-Sleep 1
                $clip = Get-Clipboard -Raw
                Check 'Follow-up: Copy puts the draft on the clipboard' ($clip -and $clip -ne 'pn-qa-empty' -and $clip.Length -gt 80) "$($clip.Length) characters"
                # C5: each run asks for the same change, so from the second QA call on it is a recurring correction
                # (rules/learning.yaml: the same followup_instruction on two or more calls) and the draft says it uses it
                $edits = Join-Path $Data 'edits.jsonl'
                $prior = @(if (Test-Path $edits) { Get-Content -Encoding UTF8 $edits | Where-Object { $_ -match 'followup_instruction' -and $_ -match [regex]::Escape($Revise) } }).Count
                $uses = (Text-Of (Main-Window)) -match (Rx-Fill 'followup.uses')
                if ($prior -ge 2) { Check 'Follow-up: says it uses your recurring corrections (C5)' $uses "$prior earlier calls asked the same" }
                else { Note "Follow-up: the recurring-corrections line needs the same change on two calls ($prior so far)" }
                $box = Find (L 'w15.revise.label') 'Edit' 5
                if ($box) {
                    Type-Into $box $Revise; Start-Sleep -Milliseconds 400
                    $n0 = if (Test-Path $edits) { (Get-Content -Encoding UTF8 $edits).Count } else { 0 }
                    [void](Click-Name (L 'w15.revise.go') 'Button' 5)
                    $rev = Wait-Until { $x = Text-Of (Main-Window); if (($x -notmatch (Rx 'w15.revise.busy')) -and (Test-Path $edits) -and ((Get-Content -Encoding UTF8 $edits).Count -gt $n0)) { $true } } 180 1000
                    Check 'Follow-up: Change the draft writes the instruction to the learning log (C5)' ([bool]$rev)
                } else { Check 'Follow-up: the Change the draft box' $false }
            }
        } else { Check 'call page: Follow-up tab' $false }
        [void](Click-Name (L 'notes.back') 'Button' 5)
    }
    [void](Click-Name (L 'nav.home') 'Button' 5)
    $sb = Find (L 'home.search.label') 'Edit' 10
    if ($sb) {
        # the run id too: every QA call says Fleetwise, and the search shows the best 20 passages only
        Type-Into $sb "Fleetwise $runId"
        [void](Click-Name (L 'home.search.go') 'Button' 5)
        $hit = Wait-Until { $n = @(L 'home.recent.open' @{ title = $Title }) + @(L 'home.search.open' @{ title = $Title }); $all = @((Main-Window).FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) | Where-Object { $n -contains $_.Current.Name }); if ($all.Count -ge 2) { $all } } 60
        Check 'search finds the call (Fleetwise)' ([bool]$hit)
        Shot 'search'
    } else { Check 'search box on Home' $false }
    $wk = Text-Of (Main-Window)
    Check 'This week: calls and minutes' (($wk -match (Rx 'home.week.title')) -and ($wk -match (Rx 'home.week.minutes')))

    # ---------- Settings: the update check ----------
    if (Click-Name (L 'nav.settings') 'Button' 5) {
        if (Click-Name (L 'settings.about.checkUpdates') 'Button' 10) {
            $u = Wait-Until { $x = Text-Of (Main-Window); $m = [regex]::Match($x, ((L 'settings.updates.latest'), (L 'settings.updates.ready'), (L 'settings.updates.off'), (L 'problem.updateCheck') | ForEach-Object { $_ } | ForEach-Object { [regex]::Escape($_).Replace('\{v}', '\S+') }) -join '|'); if ($m.Success) { $m.Value } } 60
            # the line's feed is published only with its first release: until then the check cannot answer (known)
            $feed = (Get-Content -Raw -Encoding UTF8 (Join-Path $Here '..\..\lines\dev.json') | ConvertFrom-Json).updates
            $feedCode = try { (Invoke-WebRequest -Uri $feed -Method Head -UseBasicParsing -TimeoutSec 20).StatusCode } catch { try { [int]$_.Exception.Response.StatusCode } catch { 0 } }
            if ($u -match (Rx 'problem.updateCheck') -and $feedCode -eq 404) { Note "known: feed not published yet ($feed answers 404), the window says: $u" }
            else { Check 'update check answers' ($u -and $u -notmatch (Rx 'problem.updateCheck')) "$u (feed: $feedCode)" }
        } else { Check 'Settings: Check for updates button' $false }
        $st = Text-Of (Main-Window)
        Check 'Settings: call shortcuts (HELP NOW, pause, microphone) with Change' (($st -match (Rx 'settings.keys.title')) -and ($st -match (Rx 'settings.keys.mute')) -and [bool](Find-In (Main-Window) (L 'settings.keys.change') 'Button' -Prefix))
        Shot 'settings'
        # W16: Settings > AI with the Claude key this run put in: every job has an AI, Check now gets an answer
        $st = Text-Of (Main-Window)
        Check 'Settings > AI: the card and its jobs' (($st -match (Rx 'winai.jobs')) -and [bool](Find-In (Main-Window) (L 'winai.check') 'Button'))
        Check 'Settings > AI: no job without an AI' (-not ($st -match (Rx-Fill 'winai.item.no_ai'))) (($st -split "`n" | Where-Object { $_ -match (Rx-Fill 'winai.item.no_ai') } | Select-Object -First 2) -join ' | ')
        if ($Ai -eq 'api' -and (Click-Name (L 'winai.check') 'Button' 5)) {
            $ans = Wait-Until { $m = [regex]::Match((Text-Of (Main-Window)), '[^\n]*(' + (Rx-Fill 'winai.checked.ok') + '|' + (Rx-Fill 'winai.checked.down') + ')'); if ($m.Success) { $m.Value.Trim() } } 60
            Check 'Settings > AI: Check now gets an answer from the AI' ($ans -and -not ($ans -match (Rx-Fill 'winai.checked.down'))) "$ans"
        }
        if ($UpdateFrom) { Check "Settings > Help: What's new lists every item (E6)" ($st -match (Rx 'w15.whatsnew.title')) }
        Check 'Settings > Spending: a monthly limit per AI key' ($st -match (Rx-Lead 'winai.spend.title'))
        Check 'Settings > Call agent: off, its component not installed, Install offered' (($st -match (Rx-Lead 'winai.agent.missing')) -and [bool](Find-In (Main-Window) (L 'winai.agent.install') 'Button'))
        # W11 slice 4 without real accounts: the cards are there and say what they need first
        Check 'Settings > Google Drive: the card, Google account needed first' (($st -match (Rx 'drive.title')) -and (($st -match (Rx-Lead 'drive.noGoogle')) -or ($st -match (Rx-Lead 'drive.allowFirst')) -or ($st -match (Rx-Lead 'drive.account'))))
        Check 'Settings > HubSpot: the card with Connect (no key kept)' (($st -match (Rx 'hubspot.title')) -and [bool](Find-In (Main-Window) (L 'hubspot.connect') 'Button'))
        if ($st -match (Rx 'mirror.title')) { Check 'Settings > Notion local copy: the card' $true } else { Note 'Notion local copy: its card shows only with Notion connected (not on this Dev line)' }
    } else { Check 'Settings opens' $false }

    # ---------- Delete call (C11): this run's own call to the Recycle Bin; it has no Notion page, so no Notion step ----------
    [void](Click-Name (L 'nav.home') 'Button' 5)
    $row = Find (L 'home.recent.open' @{ title = $Title }) 'Button' 20
    if ($Keep) {
        Check 'kept call: Home lists it' ([bool]$row)
        Note "kept for the owner's checks (-Keep), Delete call not pressed: $Title ($md)"
    } elseif ($row) {
        [void](Press $row)
        # C11 Made from this call: the decision and risk pages $stem.notion.json lists (fake ids; the box keeps them by default, so nothing is sent)
        Push-Location (Join-Path (Split-Path $App) 'core\spikes\m0')
        $nj = & (Join-Path $Data 'venv\Scripts\python.exe') -c "import sys; from livetips_m0 import notion_links; print(notion_links.path_for(sys.argv[1]))" $md 2>$null
        Pop-Location
        if ($nj -and -not (Test-Path $nj)) {
            $fake = @{ decisions = @{ 'Pilot starts with 40 trucks' = @{ id = '0123456789abcdef0123456789abcdef'; url = 'https://www.notion.so/0123456789abcdef0123456789abcdef' } }; risks = @{ 'Security review may slip' = @{ id = 'not a page id'; url = '' } } }
            [void](New-Item -ItemType Directory -Force (Split-Path $nj)); [IO.File]::WriteAllText($nj, ($fake | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
        } else { $nj = $null; Note 'Delete call: no Made from this call file written (no path, or the call has one)' }
        # C11 HubSpot: a call linked to a portal with its logged Call, note and task (fake ids); no HubSpot key on this line,
        # so the step cannot run and nothing is sent
        Push-Location (Join-Path (Split-Path $App) 'core\spikes\m0')
        $hp = @(& (Join-Path $Data 'venv\Scripts\python.exe') -c "import sys; from livetips_m0 import hubspot as H; print(H.link_path(sys.argv[1])); print(H.log_path(sys.argv[1]))" $md 2>$null)
        Pop-Location
        $hsOk = $false
        if ($hp.Count -eq 2 -and -not (Test-Path $hp[0]) -and -not [PnWin]::CredExists(($CredTarget -replace '/[^/]+$', '/hubspot'))) {
            $now = [int][double]::Parse((Get-Date -UFormat %s))
            [void](New-Item -ItemType Directory -Force (Split-Path $hp[0]))
            [IO.File]::WriteAllText($hp[0], (@{ portalId = '12345678'; callId = '98765' } | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
            $log = @(@{ object = 'notes'; action = 'create'; result = 'ok'; id = '111'; portal = '12345678'; revision = '2026-12-22T09:00:00Z'; label = ''; at = $now },
                      @{ object = 'tasks'; action = 'create'; result = 'ok'; id = '222'; portal = '12345678'; revision = '2026-12-22T09:00:00Z'; label = 'Send pricing options to Emily'; at = $now })
            [IO.File]::WriteAllText($hp[1], (ConvertTo-Json -InputObject $log -Depth 4), (New-Object Text.UTF8Encoding $false))
            $hsOk = $true
        } else { Note 'Delete call: no HubSpot link written (no path, a link already there, or a HubSpot key on this line)' }
        if (Click-Name (L 'w15.delete.open') 'Button' 20) {
            $dlg = Wait-Until { $x = Text-Of (Main-Window); if ($x -match (Rx 'w15.delete.where')) { $x } } 20
            Check 'Delete call: the dialog opens' ([bool]$dlg)
            Check 'Delete call: no Notion step for a call without a Notion page' (-not ($dlg -match (Rx 'call.delete.notion')) -and -not ($dlg -match (Rx-Lead 'call.delete.notionUnconfirmed')))
            Shot 'delete'
            if ($hsOk) {
                $hx = Wait-Until { $y = Text-Of (Main-Window); if (($y -match (Rx 'call.delete.hubspot')) -and ($y -match 'Send pricing options to Emily')) { $y } } 15
                if ($hx) { $dlg = $hx }
                $hb = Find-In (Main-Window) (L 'call.delete.hubspot') 'CheckBox'
                $hbOff = try { -not $hb.Current.IsEnabled } catch { $false }
                Check 'Delete call: the HubSpot Call is listed, off without an account (C11)' ([bool]$hx -and [bool]$hb -and $hbOff -and ($hx -match (Rx 'call.delete.why.hubspotNotConnected')))
                Check 'Delete call: HubSpot notes and tasks made from the call are listed and kept' ([bool]$hx -and ($hx -match (Rx 'w15.delete.hsNote')) -and ($hx -match (Rx 'call.delete.extras.kept' @{ system = 'HubSpot' })))
            }
            if ($nj) {
                # the Notion plan comes after the dialog opens (its own core call): wait for the box
                $x = Wait-Until { $y = Text-Of (Main-Window); if ($y -match (Rx 'call.delete.extras.title')) { $y } } 15
                if ($x) { $dlg = $x }
                Check 'Delete call: Made from this call lists the decision and risk pages (C11)' (($dlg -match (Rx 'call.delete.extras.title')) -and ($dlg -match 'Pilot starts with 40 trucks') -and ($dlg -match 'Security review may slip'))
                $xb = Find-In (Main-Window) (L 'call.delete.extras.notion') 'CheckBox'
                $off = try { $xb.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState -eq 'Off' } catch { $false }
                Check 'Delete call: they are kept by default, the box says so' ([bool]$xb -and $off -and ($dlg -match (Rx 'call.delete.extras.kept' @{ system = 'Notion' })))
            }
            if ($dlg -match (Rx 'w15.delete.server')) { Note 'Delete call: this call has a copy on the Pacenote server, not deleted by the harness'; [void](Click-Name (L 'w15.common.cancel') 'Button' 5) }
            else {
                $ok = Wait-Until { $b = Find-In (Main-Window) (L 'w15.delete.confirm') 'Button'; if ($b -and $b.Current.IsEnabled) { $b } } 20
                if ($ok) { [void](Press $ok) }
                $gone = Wait-Until { -not (Test-Path $md) } 30
                $why = (Text-Of (Main-Window)) -split "`n" | Where-Object { $_ -match ((Rx-Lead 'w15.delete.notionFailed') + '|' + (Rx-Lead 'w15.delete.serverFailed')) } | Select-Object -First 1
                Check 'Delete call: the call goes to the Recycle Bin, no error' ([bool]$gone -and -not $why) "$why"
                [void](Click-Name (L 'nav.home') 'Button' 5); Start-Sleep 2
                Check 'Delete call: Home no longer lists it' (-not (Find (L 'home.recent.open' @{ title = $Title }) 'Button' 3))
            }
        } else { Check 'Delete call: the button on the call page' $false }
    } else { Check 'Delete call: the call on Home' $false }
    Note 'not emulated: the D9 calendar offer (needs a signed-in Google Calendar; the shell has no fake event route) and the night quality pass (runs from 01:05 only); real Google Drive, Google links, Google Doc export, HubSpot and Notion writes stay for the owner'
} catch {
    Check 'run finished without an error' $false "$_"
} finally {
    Get-Process Zoom -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq 'C:\pn-qa-zoom\Zoom.exe' } | Stop-Process -Force -ErrorAction SilentlyContinue
if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue; Start-Sleep 2 }
    # the Dev line's WebView2 must be gone too, or the next start shows a blank window while it holds the profile
    if (-not (Wait-Until { -not (Dev-WebViews) } 30)) { Dev-WebViews | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }
    if ($keyCreated) { [PnWin]::CredDel($CredTarget); Note 'the Claude key was removed from the Dev line Credential Manager entry' }
    if ($haveLock) { Remove-Item $Lock -ErrorAction SilentlyContinue }
}

# ---------- report ----------
$pass = @($checks | Where-Object ok).Count; $fail = $checks.Count - $pass
$head = git -C $Here rev-parse --short HEAD 2>$null
$ver = try { (Get-Content (Join-Path (Split-Path $App) 'core\VERSION') -ErrorAction Stop) } catch { '?' }
$lines = @()
if (-not (Test-Path $Report)) { $lines += "# Windows: емульований живий дзвінок, $stamp", '', 'Звіт харнесу `win/qa/live-call/live-call.ps1` (прогін "a": WAV-файли замість пристроїв). Вікно підказок приховане від захоплення екрана, тому його перевірено через стан вікна і `window.log`, не скріншотами.', '' }
$lines += "## Прогін $runId ($Ai): $pass PASS, $fail FAIL", ''
$lines += "- Збірка Dev: core $ver; харнес з коміту $head; аудіо $($tl.seconds) с, голос $($tl.voice)"
$lines += "- Дзвінок: $Title; AI: $Ai; тривалість прогону {0:N0} с" -f ((Get-Date) - $t0run).TotalSeconds
$lines += ''
$lines += '| Перевірка | Результат | Деталі |', '|---|---|---|'
foreach ($c in $checks) { $lines += "| $($c.name) | $(if ($c.ok) { 'PASS' } else { '**FAIL**' }) | $(($c.detail -replace '\|', '/') -replace "`r?`n", ' ') |" }
if ($notes.Count) { $lines += '', 'Нотатки:'; foreach ($n in $notes) { $lines += "- $n" } }
if ($shotList.Count) { $lines += '', 'Скріншоти головного вікна:'; foreach ($s in $shotList) { $lines += "- ![$s]($stamp-live-call/$s)" } }
$lines += ''
[IO.File]::AppendAllText($Report, (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding($true)))   # Google Drive refuses Add-Content
Write-Host ''
Write-Host ("RESULT: {0} PASS, {1} FAIL ({2})" -f $pass, $fail, $Report)
if ($fail -gt 0) { exit 1 }
