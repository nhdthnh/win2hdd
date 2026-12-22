# WinRescue - chạy ngầm khi vào Desktop lần đầu: tinh chỉnh, cài phần mềm, báo cáo, dọn dẹp.
param([switch]$Elevated, [switch]$ListTweaks, [switch]$Worker, [switch]$View)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Set-Reg($Path, $Name, $Value, $Type = 'DWord') {
    if (-not (Test-Path -LiteralPath $Path)) { New-Item -Path $Path -Force | Out-Null }
    New-ItemProperty -LiteralPath $Path -Name $Name -Value $Value -PropertyType $Type -Force | Out-Null
}
function Remove-StoreApp($Pattern) {
    Get-AppxPackage -AllUsers $Pattern -ErrorAction SilentlyContinue |
        Remove-AppxPackage -AllUsers -ErrorAction SilentlyContinue
    Get-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue | Where-Object DisplayName -like $Pattern |
        Remove-AppxProvisionedPackage -Online -ErrorAction SilentlyContinue | Out-Null
}
function Start-Setup($File, $Arguments, $TimeoutMin = 20, $Retry = 0) {
    $p = @{ FilePath = $File; PassThru = $true }
    if ($Arguments) { $p.ArgumentList = $Arguments }
    $proc = Start-Process @p
    $null = $proc.Handle          # giữ handle để đọc được ExitCode
    if (-not $proc.WaitForExit($TimeoutMin * 60000)) {
        & taskkill.exe /T /F /PID $proc.Id 2>&1 | Out-Null
        throw "quá $TimeoutMin phút chưa xong"
    }
    if ($proc.ExitCode -eq 1618 -and $Retry -lt 20) {   # Windows Update đang giữ bộ cài MSI
        Start-Sleep 30
        return Start-Setup $File $Arguments $TimeoutMin ($Retry + 1)
    }
    # 1638/5100: đã có bản mới hơn; 3010/1641: cần khởi động lại
    if ($proc.ExitCode -notin 0, 3010, 1641, 1638, 5100) { throw "mã lỗi $($proc.ExitCode)" }
}
function Enable-Feature($Name, $Extra = '') {
    Start-Setup 'dism.exe' "/Online /English /Quiet /NoRestart /Enable-Feature /FeatureName:$Name /All $Extra" 30
}

$Adv = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
$PolWin = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows'
$CDM = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager'

$Tweaks = [ordered]@{
    netfx3 = {
        $sxs = Join-Path $PSScriptRoot 'sxs'
        if (Test-Path $sxs) {
            try { Enable-Feature 'NetFx3' "/LimitAccess /Source:`"$sxs`""; return } catch { }
        }
        Enable-Feature 'NetFx3'
    }
    legacy = { Enable-Feature 'LegacyComponents'; Enable-Feature 'DirectPlay' }
    smb1 = { Enable-Feature 'SMB1Protocol' }
    netshare = {
        # Nhóm luật tường lửa theo mã tài nguyên nên đúng với mọi ngôn ngữ; chỉ mở ở mạng Private/Domain
        Get-NetFirewallRule -Group '@FirewallAPI.dll,-32752', '@FirewallAPI.dll,-28502' -ErrorAction SilentlyContinue |
            Where-Object { $_.Profile -notmatch 'Public|Any' } | Enable-NetFirewallRule
        foreach ($s in 'FDResPub', 'fdPHost', 'SSDPSRV', 'upnphost') {
            Set-Service $s -StartupType Automatic -ErrorAction SilentlyContinue
        }
    }
    thispc = { Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\HideDesktopIcons\NewStartPanel' '{20D04FE0-3AEA-1069-A2D8-08002B30309D}' 0 }
    fileext = { Set-Reg $Adv 'HideFileExt' 0 }
    classicmenu = {
        $k = 'HKCU:\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32'
        New-Item $k -Force | Out-Null
        Set-ItemProperty -LiteralPath $k -Name '(default)' -Value ''
    }
    power = { & powercfg.exe /change standby-timeout-ac 0; & powercfg.exe /change monitor-timeout-ac 30 }
    cortana = { Set-Reg "$PolWin\Windows Search" 'AllowCortana' 0; Remove-StoreApp 'Microsoft.549981C3F5F10' }
    copilot = {
        Set-Reg "$PolWin\WindowsCopilot" 'TurnOffWindowsCopilot' 1
        Set-Reg 'HKCU:\Software\Policies\Microsoft\Windows\WindowsCopilot' 'TurnOffWindowsCopilot' 1
        Set-Reg 'HKCU:\Software\Policies\Microsoft\Windows\Explorer' 'DisableSearchBoxSuggestions' 1
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Search' 'BingSearchEnabled' 0
        Remove-StoreApp 'Microsoft.Copilot'; Remove-StoreApp 'Microsoft.BingNews'
    }
    meetnow = {
        Set-Reg 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer' 'HideSCAMeetNow' 1
        Set-Reg "$Adv\People" 'PeopleBand' 0
        Set-Reg "$PolWin\Windows Chat" 'ChatIcon' 3
        Remove-StoreApp 'MicrosoftTeams'
    }
    suggest = {
        foreach ($n in 'SystemPaneSuggestionsEnabled', 'SilentInstalledAppsEnabled', 'SoftLandingEnabled',
            'SubscribedContent-338388Enabled', 'SubscribedContent-338389Enabled', 'SubscribedContent-310093Enabled',
            'SubscribedContent-353694Enabled', 'SubscribedContent-353696Enabled') { Set-Reg $CDM $n 0 }
        Set-Reg "$PolWin\CloudContent" 'DisableWindowsConsumerFeatures' 1
        Set-Reg $Adv 'Start_IrisRecommendations' 0
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement' 'ScoobeSystemSettingEnabled' 0
    }
    debloat = {
        foreach ($p in 'Microsoft.3DBuilder', 'Microsoft.Microsoft3DViewer', 'Microsoft.MixedReality.Portal', 'Microsoft.Print3D',
            'Microsoft.BingWeather', 'Microsoft.BingNews', 'Microsoft.BingSearch', 'Microsoft.GetHelp', 'Microsoft.Getstarted',
            'Microsoft.MicrosoftOfficeHub', 'Microsoft.MicrosoftSolitaireCollection', 'Microsoft.Office.OneNote', 'Microsoft.People',
            'Microsoft.SkypeApp', 'Microsoft.Wallet', 'Microsoft.WindowsFeedbackHub', 'Microsoft.WindowsMaps', 'Microsoft.Messaging',
            'Microsoft.YourPhone', 'Microsoft.ZuneMusic', 'Microsoft.ZuneVideo', 'Microsoft.PowerAutomateDesktop', 'Microsoft.Todos',
            'Microsoft.OutlookForWindows', 'Microsoft.Windows.DevHome', 'microsoft.windowscommunicationsapps', 'Microsoft.XboxApp',
            'Microsoft.GamingApp', 'Clipchamp.Clipchamp', 'MicrosoftCorporationII.QuickAssist', 'MicrosoftCorporationII.MicrosoftFamily',
            '*LinkedIn*', '*Spotify*', '*CandyCrush*', '*Disney*', '*Facebook*', '*TikTok*') { Remove-StoreApp $p }
    }
    edgefre = { Set-Reg 'HKLM:\SOFTWARE\Policies\Microsoft\Edge' 'HideFirstRunExperience' 1 }
    telemetry = {
        Set-Reg "$PolWin\DataCollection" 'AllowTelemetry' 1
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo' 'Enabled' 0
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Privacy' 'TailoredExperiencesWithDiagnosticDataEnabled' 0
    }
    spotlight = { Set-Reg 'HKCU:\Software\Policies\Microsoft\Windows\CloudContent' 'DisableWindowsSpotlightFeatures' 1 }
    # Giữ EnableLUA=1 để ứng dụng Store và sandbox vẫn chạy, chỉ bỏ hộp hỏi
    uac = { Set-Reg 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' 'ConsentPromptBehaviorAdmin' 0 }
    news = { Set-Reg "$PolWin\Windows Feeds" 'EnableFeeds' 0 }
    widgets = { Set-Reg 'HKLM:\SOFTWARE\Policies\Microsoft\Dsh' 'AllowNewsAndInterests' 0 }
    taskleft = { Set-Reg $Adv 'TaskbarAl' 0 }
    toast = { Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\PushNotifications' 'ToastEnabled' 0 }
    onedrive = {
        Get-Process OneDrive -ErrorAction SilentlyContinue | Stop-Process -Force
        foreach ($f in "$env:SystemRoot\System32\OneDriveSetup.exe", "$env:SystemRoot\SysWOW64\OneDriveSetup.exe") {
            if (Test-Path $f) { Start-Process $f '/uninstall' -Wait; break }
        }
        Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' 'OneDriveSetup', 'OneDrive' -ErrorAction SilentlyContinue
    }
    faststart = { Set-Reg 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' 'HiberbootEnabled' 0 }
    restore = { Enable-ComputerRestore -Drive "$env:SystemDrive\" }
    bitlocker = { Set-Reg 'HKLM:\SYSTEM\CurrentControlSet\Control\BitLocker' 'PreventDeviceEncryption' 1 }
    deskarrange = { Set-Reg 'HKCU:\Software\Microsoft\Windows\Shell\Bags\1\Desktop' 'FFlags' 1075839525 }   # 0x40200225
    timesync = {
        Set-Service w32time -StartupType Automatic -ErrorAction SilentlyContinue
        Start-Service w32time -ErrorAction SilentlyContinue
        & w32tm.exe /config '/manualpeerlist:time.windows.com,0x9 pool.ntp.org,0x9' /syncfromflags:manual /update | Out-Null
        & w32tm.exe /resync /force | Out-Null
    }
    vnformat = {
        $i = 'HKCU:\Control Panel\International'
        Set-Reg $i 'sShortDate' 'dd/MM/yyyy' 'String'; Set-Reg $i 'sLongDate' 'dddd, dd MMMM yyyy' 'String'
        Set-Reg $i 'sShortTime' 'HH:mm' 'String'; Set-Reg $i 'sTimeFormat' 'HH:mm:ss' 'String'; Set-Reg $i 'iTime' '1' 'String'
    }
    hiperf = {
        # Ưu tiên gói Ultimate Performance; bản Home không có thì dùng High performance
        $g = [regex]::Match((& powercfg.exe /duplicatescheme e9a42b02-d5df-448d-aa00-03f14749eb61 | Out-String), '[0-9a-f-]{36}').Value
        if ($g) { & powercfg.exe /setactive $g } else { & powercfg.exe /setactive SCHEME_MIN }
    }
    gamemode = { Set-Reg 'HKCU:\Software\Microsoft\GameBar' 'AutoGameModeEnabled' 1; Set-Reg 'HKCU:\Software\Microsoft\GameBar' 'AllowAutoGameMode' 1 }
    gamedvr = { Set-Reg 'HKCU:\System\GameConfigStore' 'GameDVR_Enabled' 0; Set-Reg "$PolWin\GameDVR" 'AllowGameDVR' 0 }
    mouseaccel = { foreach ($n in 'MouseSpeed', 'MouseThreshold1', 'MouseThreshold2') { Set-Reg 'HKCU:\Control Panel\Mouse' $n '0' 'String' } }
    visualfx = {
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects' 'VisualFXSetting' 2
        Set-Reg 'HKCU:\Control Panel\Desktop' 'MenuShowDelay' '0' 'String'
        Set-Reg 'HKCU:\Control Panel\Desktop\WindowMetrics' 'MinAnimate' '0' 'String'
        Set-Reg 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' 'EnableTransparency' 0
    }
    autorun = {
        $e = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\Explorer'
        Set-Reg $e 'NoDriveTypeAutoRun' 255; Set-Reg $e 'NoAutorun' 1
    }
    pua = { Set-MpPreference -PUAProtection Enabled }
}
if ($ListTweaks) { $Tweaks.Keys; return }

# Ba vai trò:
#   (mặc định)  đăng ký tác vụ chạy ngầm rồi thoát. Tác vụ tự chạy lại ở lần đăng nhập sau nếu bị ngắt.
#   -Worker     làm việc thật, không có cửa sổ nên không thể bị bấm nhầm, đóng hay treo.
#   -View       cửa sổ báo tiến độ; đóng lại cũng không ảnh hưởng gì.
$Logs = "$env:SystemDrive\WRLogs"
$StatusFile = "$Logs\status.json"
$StateFile = "$Logs\state.json"
$TaskName = 'WinRescuePost'
$Self = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""

# --------------------------------------------------------------------------- cửa sổ tiến độ
if ($View) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $f = New-Object Windows.Forms.Form -Property @{
        Text = 'WinRescue - đang hoàn tất cài đặt'; ClientSize = '620,170'; FormBorderStyle = 'FixedDialog'
        MaximizeBox = $false; StartPosition = 'CenterScreen'; TopMost = $true; BackColor = 'White'
        Font = New-Object Drawing.Font 'Segoe UI', 10
    }
    $a = New-Object Windows.Forms.Label -Property @{ Location = '20,16'; Size = '580,26'; Font = New-Object Drawing.Font 'Segoe UI Semibold', 12; ForeColor = 'SeaGreen' }
    $p = New-Object Windows.Forms.Label -Property @{ Location = '20,48'; Size = '580,24'; Font = New-Object Drawing.Font 'Segoe UI', 10.5 }
    $d = New-Object Windows.Forms.Label -Property @{ Location = '20,74'; Size = '580,22' }
    $b = New-Object Windows.Forms.ProgressBar -Property @{ Location = '20,102'; Size = '580,16' }
    $c = New-Object Windows.Forms.Label -Property @{ Location = '20,126'; Size = '580,66'; ForeColor = 'DimGray' }
    $f.Controls.AddRange(@($a, $p, $d, $b, $c))
    $t = New-Object Windows.Forms.Timer -Property @{ Interval = 700 }
    $t.add_Tick({
        try { $s = [IO.File]::ReadAllText($StatusFile) | ConvertFrom-Json } catch { return }
        $a.Text = "✔ Đã cài lại Windows" + $(if ($s.title) { " ($($s.title))" })
        $p.Text = "① Thiết lập nhanh $($s.d1)/$($s.t1)  —  ② Tối ưu$(if ($s.preset) { ' ' + $s.preset }) $($s.d2)/$($s.t2)  —  ③ Phần mềm $($s.d3)/$($s.t3)"
        $d.Text = $(if ($s.finished) { $s.step } else { "$($s.step) · $(if ($s.phase -eq 3) { 'đang cài' } else { 'đang làm' })" })
        $b.Value = [Math]::Min(100, [int](100 * $s.n / [Math]::Max(1, $s.total)))
        $c.Text = "Đừng tắt máy. Có thể đóng cửa sổ này, việc cài vẫn chạy ngầm."
        if ($s.bad) { $c.Text += "`nChưa được: $($s.bad)" }
        if ($s.finished) { $c.Text = "$($s.summary)`nNhật ký: $Logs\post.log"; $t.Stop() }
    })
    $t.Start()
    [void]$f.ShowDialog()
    return
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    if (-not $Elevated) { Start-Process powershell.exe "$Self -Elevated" -Verb RunAs }
    return
}
New-Item $Logs -ItemType Directory -Force | Out-Null
function Write-Log($Text) { Add-Content -LiteralPath "$Logs\post.log" -Value "$(Get-Date -Format 'HH:mm:ss') $Text" -Encoding UTF8 }

# --------------------------------------------------------------------------- đăng ký tác vụ ngầm
if (-not $Worker) {
    try {
        $act = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "$Self -Worker"
        $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 4
        $who = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Highest
        Register-ScheduledTask $TaskName -Action $act -Settings $set -Principal $who -Trigger (New-ScheduledTaskTrigger -AtLogOn) -Force | Out-Null
        Start-ScheduledTask $TaskName
    }
    catch {
        Write-Log "Không tạo được tác vụ ngầm ($($_.Exception.Message)), chạy trực tiếp"
        Start-Process powershell.exe "$Self -Worker" -WindowStyle Hidden
    }
    return
}

# --------------------------------------------------------------------------- phần làm việc
$mutex = New-Object Threading.Mutex $false, 'Global\WinRescuePost'
try { if (-not $mutex.WaitOne(0)) { return } } catch [Threading.AbandonedMutexException] { }
Set-Location "$env:SystemDrive\"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072
$cfg = Get-Content -LiteralPath "$PSScriptRoot\config.json" -Raw -Encoding UTF8 | ConvertFrom-Json
try {   # không để máy ngủ giữa chừng
    Add-Type -Namespace WR -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
    [void][WR.Power]::SetThreadExecutionState([uint32]2147483651)
} catch { }

$ok = New-Object Collections.ArrayList
$bad = New-Object Collections.ArrayList
$tries = @{}
if (Test-Path $StateFile) {
    try {
        $s = [IO.File]::ReadAllText($StateFile) | ConvertFrom-Json
        $s.ok | Where-Object { $_ } | ForEach-Object { [void]$ok.Add($_) }
        $s.tries.PSObject.Properties | ForEach-Object { $tries[$_.Name] = [int]$_.Value }
        Write-Log "=== Chạy tiếp sau khi bị ngắt, đã xong $($ok.Count) mục"
    } catch { Write-Log 'Không đọc được trạng thái cũ, chạy lại từ đầu' }
}
else { Write-Log "=== WinRescue hoàn tất cài đặt, Windows $([Environment]::OSVersion.Version)" }

# Ba giai đoạn hiện trên cửa sổ tiến độ: 1 thiết lập nhanh, 2 tối ưu, 3 phần mềm
$script:n = 0
$script:phase = 1
$script:done = @{ 1 = 0; 2 = 0; 3 = 0 }
$script:tot = @{
    1 = 2 + [int](Test-Path "$PSScriptRoot\wifi\*.xml") + [int]($cfg.computer -and $env:COMPUTERNAME -ne $cfg.computer) +
        [int]($cfg.remote_password -and $cfg.apps.id -contains 'rustdesk') + [int]($cfg.telegram_token -and $cfg.telegram_chat)
    2 = @($cfg.tweaks | Where-Object { $Tweaks.Contains($_) }).Count
    3 = @($cfg.apps).Count
}
$script:total = $script:tot[1] + $script:tot[2] + $script:tot[3]
function Write-Status($Step, $Summary = '') {
    $j = @{ step = $Step; n = $script:n; total = $script:total; bad = ($bad -join ', '); finished = [bool]$Summary; summary = $Summary
        title = $cfg.title; preset = $cfg.preset; phase = $script:phase
        d1 = $script:done[1]; t1 = $script:tot[1]; d2 = $script:done[2]; t2 = $script:tot[2]; d3 = $script:done[3]; t3 = $script:tot[3] } | ConvertTo-Json
    try { [IO.File]::WriteAllText($StatusFile, $j) } catch { }
}
function Save-State { [IO.File]::WriteAllText($StateFile, (@{ ok = @($ok); tries = $tries } | ConvertTo-Json)) }

function Invoke-Step($Name, [scriptblock]$Body, $Phase = 1) {
    $script:n++
    $script:phase = $Phase
    try {
        if ($ok -contains $Name) { return }
        Write-Status $Name
        # Bước đã hai lần làm máy dừng giữa chừng thì bỏ qua để không lặp vô hạn
        if ($tries[$Name] -ge 2) { Write-Log "BỎ QUA $Name (đã bị ngắt hai lần)"; [void]$bad.Add($Name); return }
        $tries[$Name] = 1 + $tries[$Name]; Save-State
        $sw = [Diagnostics.Stopwatch]::StartNew()
        try { & $Body | Out-Null; [void]$ok.Add($Name); Write-Log "OK   $Name ($([int]$sw.Elapsed.TotalSeconds)s)" }
        catch { [void]$bad.Add($Name); Write-Log "LỖI  $Name ($([int]$sw.Elapsed.TotalSeconds)s): $($_.Exception.Message)" }
        $tries.Remove($Name); Save-State
    }
    finally { $script:done[$Phase]++; Write-Status $Name }
}
function New-Shortcut($Path, $Target) {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $s.TargetPath = $Target; $s.WorkingDirectory = Split-Path $Target; $s.Save()
}

function Install-Item($App, $It) {
    $f = Join-Path $PSScriptRoot $It.file
    if (-not (Test-Path -LiteralPath $f)) { throw "thiếu file cài $($It.file)" }
    if ($It.hash -and (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash -ne $It.hash) { throw "file $($It.file) bị hỏng khi chép" }
    if ($It.kind -ne 'zip' -and -not $It.verified) {
        $sig = Get-AuthenticodeSignature -LiteralPath $f
        if ($sig.Status -eq 'HashMismatch') { throw 'chữ ký số bị sai, file có thể đã bị sửa' }
        if ($It.signer -and ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notlike "*O=$($It.signer)*")) {
            throw "chữ ký số không phải của $($It.signer) ($($sig.Status))"
        }
    }
    switch ($It.kind) {
        'msi' { Start-Setup 'msiexec.exe' "/i `"$f`" $($It.args) /l*v `"$Logs\$($App.id).msi.log`"" }
        'zip' {
            $dst = Join-Path $env:ProgramFiles $App.id
            New-Item $dst -ItemType Directory -Force | Out-Null
            Copy-Item "$f\*" $dst -Recurse -Force
            $exe = Join-Path $dst $It.exe
            if (-not (Test-Path -LiteralPath $exe)) { throw "không thấy $($It.exe)" }
            $n = [IO.Path]::GetFileNameWithoutExtension($exe)
            New-Shortcut "$env:PUBLIC\Desktop\$n.lnk" $exe
            if ($App.startup) {
                New-Shortcut "$env:ProgramData\Microsoft\Windows\Start Menu\Programs\StartUp\$n.lnk" $exe
            }
        }
        'odt' {
            $d = Split-Path $f
            Start-Setup $f "/quiet /extract:`"$d\odt`"" 5
            Start-Setup "$d\odt\setup.exe" "/configure `"$d\config.xml`"" 90
        }
        'directx' {
            $d = Join-Path $env:TEMP 'wr_dx'
            Start-Setup $f "/Q /T:`"$d`"" 5
            Start-Setup "$d\DXSETUP.exe" '/silent' 10
            Remove-Item $d -Recurse -Force -ErrorAction SilentlyContinue
        }
        default { Start-Setup $f $It.args }
    }
}
function Test-Online {
    foreach ($i in 1..20) {
        try { $c = New-Object Net.Sockets.TcpClient; if ($c.ConnectAsync('www.microsoft.com', 443).Wait(3000)) { return $true } }
        catch { } finally { $c.Close() }
        Start-Sleep 3
    }
    $false
}
function Install-App($App) {
    $err = 'không có bộ cài offline'
    if ($App.items) {
        foreach ($try in 1, 2) {
            try { foreach ($it in $App.items) { Install-Item $App $it }; return }
            catch { $err = $_.Exception.Message; Write-Log "     $($App.name) lần ${try}: $err"; Start-Sleep 10 }
        }
    }
    if ($App.winget -and (Get-Command winget.exe -ErrorAction SilentlyContinue) -and (Test-Online)) {
        Start-Setup 'winget.exe' "install --id $($App.winget) -e --silent --accept-package-agreements --accept-source-agreements --disable-interactivity" 30
        return
    }
    throw $err
}

Start-Process powershell.exe "$Self -View" -ErrorAction SilentlyContinue

if (Test-Path "$PSScriptRoot\wifi\*.xml") {
    Invoke-Step 'Khôi phục Wi-Fi' {
        Get-ChildItem "$PSScriptRoot\wifi\*.xml" | ForEach-Object { & netsh.exe wlan add profile "filename=$($_.FullName)" user=all | Out-Null }
        Remove-Item "$PSScriptRoot\wifi" -Recurse -Force
    }
}
# Một số bản Windows đã tùy biến bỏ qua bước specialize nên tên máy trong unattend không được áp dụng
if ($cfg.computer -and $env:COMPUTERNAME -ne $cfg.computer) {
    Invoke-Step "Đặt tên máy $($cfg.computer)" { Rename-Computer -NewName $cfg.computer -Force -WarningAction SilentlyContinue }
}

# Tinh chỉnh nhanh trước, rồi phần mềm, việc nặng (tính năng Windows, gỡ ứng dụng Store) để cuối
$slow = 'debloat', 'cortana', 'copilot', 'meetnow', 'onedrive', 'restore', 'legacy', 'smb1', 'netfx3'
foreach ($t in $cfg.tweaks) { if ($t -notin $slow -and $Tweaks.Contains($t)) { Invoke-Step $t $Tweaks[$t] 2 } }
foreach ($a in $cfg.apps) { Invoke-Step $a.name { Install-App $a } 3 }
foreach ($t in $slow) { if ($cfg.tweaks -contains $t) { Invoke-Step $t $Tweaks[$t] 2 } }

$rdId = ''
$rd = "$env:ProgramFiles\RustDesk\rustdesk.exe"
if ((Test-Path $rd) -and ($cfg.apps.id -contains 'rustdesk')) {
    Start-Sleep 5
    if ($cfg.remote_password) {
        Invoke-Step 'Đặt mật khẩu RustDesk' { Start-Setup $rd "--password `"$($cfg.remote_password)`"" 1 }
        # Chủ máy phải biết máy đang cho phép truy cập từ xa và cách tắt
        $note = "Máy này đã cài RustDesk với mật khẩu cố định để kỹ thuật viên hỗ trợ từ xa.`r`n" +
            "Muốn tắt: mở RustDesk > Cài đặt > Bảo mật, đổi mật khẩu hoặc gỡ RustDesk trong Settings > Apps.`r`n"
        Set-Content "$([Environment]::GetFolderPath('Desktop'))\HO TRO TU XA - DOC TOI.txt" $note -Encoding UTF8
    }
    try { $rdId = (& $rd --get-id | Out-String).Trim() } catch { }
}

if ($cfg.telegram_token -and $cfg.telegram_chat) {
    Invoke-Step 'Gửi báo cáo Telegram' {
        [void](Test-Online)
        $os = Get-CimInstance Win32_OperatingSystem
        $msg = "✅ WinRescue: cài xong $($cfg.computer)`n$($os.Caption) $($os.Version)`nThành công: $($ok.Count) mục"
        if ($bad.Count) { $msg += "`n⚠ Lỗi: " + ($bad -join ', ') }
        if ($rdId) { $msg += "`nRustDesk ID: $rdId" }
        $body = [Text.Encoding]::UTF8.GetBytes((@{ chat_id = $cfg.telegram_chat; text = $msg } | ConvertTo-Json))
        try { Invoke-RestMethod "https://api.telegram.org/bot$($cfg.telegram_token)/sendMessage" -Method Post -Body $body -ContentType 'application/json; charset=utf-8' -TimeoutSec 30 }
        catch { throw 'không gửi được (kiểm tra token, chat ID hoặc mạng)' }   # không để lộ token vào nhật ký
    }
}

Invoke-Step 'Thiết lập đăng nhập' {
    Remove-Item "$env:SystemRoot\Panther\unattend.xml", "$env:SystemRoot\Panther\unattend-original.xml" -Force -ErrorAction SilentlyContinue
    $w = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    Remove-ItemProperty $w 'DefaultPassword', 'AutoLogonCount' -ErrorAction SilentlyContinue
    if ($cfg.autologon) {   # chỉ bật khi tài khoản không đặt mật khẩu, nên không có mật khẩu nào bị lưu lại
        Set-Reg $w 'DefaultUserName' $env:USERNAME 'String'
        Set-Reg $w 'DefaultDomainName' '.' 'String'
        Set-Reg $w 'DefaultPassword' '' 'String'
        Set-Reg $w 'AutoAdminLogon' '1' 'String'
    }
    else { Set-Reg $w 'AutoAdminLogon' '0' 'String' }
}
Invoke-Step 'Dọn vùng đệm' {
    foreach ($v in Get-Volume | Where-Object { $_.DriveLetter -and $_.DriveLetter -ne $env:SystemDrive[0] }) {
        $l = $v.DriveLetter
        $dir = "${l}:\WRSETUP\$($cfg.job)"
        if (-not (Test-Path $dir)) { continue }
        Copy-Item "$dir\engine.log", "$dir\dism.log" $Logs -Force -ErrorAction SilentlyContinue
        if ($cfg.keep_stage) { break }
        $auto = (Test-Path "$dir\autobuffer.tag") -and $v.FileSystemLabel -eq 'WRBUFFER'
        Remove-Item $dir -Recurse -Force
        if (-not (Get-ChildItem "${l}:\WRSETUP" -Force -ErrorAction SilentlyContinue)) { Remove-Item "${l}:\WRSETUP" -Force -ErrorAction SilentlyContinue }
        if ($auto) {
            # Chỉ xóa phân vùng do chính tool tạo, và chỉ khi không còn file nào của người dùng
            $left = Get-ChildItem "${l}:\" -Force | Where-Object Name -notin 'System Volume Information', '$RECYCLE.BIN'
            if (-not $left) {
                Remove-Partition -DriveLetter $l -Confirm:$false
                $c = Get-Partition -DriveLetter $env:SystemDrive[0]
                $max = (Get-PartitionSupportedSize -DriveLetter $env:SystemDrive[0]).SizeMax
                if ($max -gt $c.Size + 1MB) { Resize-Partition -DriveLetter $env:SystemDrive[0] -Size $max }
            }
        }
        break
    }
}

$sum = "Xong: $($ok.Count) mục thành công, $($bad.Count) mục lỗi."
if ($bad.Count) { $sum += " Chưa được: $($bad -join ', ')" }
Write-Log "=== $sum"
$script:n = $script:total
$script:phase = 0
Write-Status 'HOÀN TẤT CÀI ĐẶT' $sum
Remove-Item $StateFile -Force -ErrorAction SilentlyContinue
Unregister-ScheduledTask $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Remove-Item $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue
if ($cfg.reboot) {
    & shutdown.exe /r /t 20 /c "WinRescue: cài đặt hoàn tất, máy sẽ khởi động lại sau 20 giây."
}
else { Get-Process explorer -ErrorAction SilentlyContinue | Stop-Process -Force }
