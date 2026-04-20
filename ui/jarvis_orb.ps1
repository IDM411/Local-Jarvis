param(
    [int]$JarvisPid = 0
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptDir
$statusPath = Join-Path $projectRoot "data\status.json"
$pidPath = Join-Path $projectRoot "data\jarvis.pid"
$orbHeartbeatPath = Join-Path $projectRoot "data\orb_heartbeat.json"

$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\JarvisStatusOrbSingleton", [ref]$createdNew)
if (-not $createdNew) {
    exit
}

$form = New-Object System.Windows.Forms.Form
$form.FormBorderStyle = "None"
$form.StartPosition = "Manual"
$form.ShowInTaskbar = $false
$form.TopMost = $true
$form.BackColor = [System.Drawing.Color]::FromArgb(11, 6, 20)
$form.TransparencyKey = $form.BackColor
$form.Width = 332
$form.Height = 124

$screen = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$form.Location = New-Object System.Drawing.Point(($screen.Width - $form.Width - 24), 24)

$orbPanel = New-Object System.Windows.Forms.Panel
$orbPanel.Width = 118
$orbPanel.Height = 118
$orbPanel.Left = 214
$orbPanel.Top = 0
$orbPanel.BackColor = [System.Drawing.Color]::Transparent
$form.Controls.Add($orbPanel)

$label = New-Object System.Windows.Forms.Label
$label.ForeColor = [System.Drawing.Color]::FromArgb(243, 235, 255)
$label.BackColor = [System.Drawing.Color]::Transparent
$label.TextAlign = "MiddleCenter"
$label.Font = New-Object System.Drawing.Font("Segoe UI", 8, [System.Drawing.FontStyle]::Bold)
$label.AutoSize = $false
$label.Width = 94
$label.Height = 18
$label.Left = 12
$label.Top = 82
$label.Text = "waiting"
$orbPanel.Controls.Add($label)

$browsePanel = New-Object System.Windows.Forms.Panel
$browsePanel.Width = 208
$browsePanel.Height = 104
$browsePanel.Left = 0
$browsePanel.Top = 8
$browsePanel.Visible = $false
$browsePanel.BackColor = [System.Drawing.Color]::FromArgb(26, 15, 45)
$browsePanel.BorderStyle = [System.Windows.Forms.BorderStyle]::FixedSingle
$form.Controls.Add($browsePanel)

$titleLabel = New-Object System.Windows.Forms.Label
$titleLabel.ForeColor = [System.Drawing.Color]::FromArgb(243, 235, 255)
$titleLabel.BackColor = [System.Drawing.Color]::Transparent
$titleLabel.Font = New-Object System.Drawing.Font("Segoe UI", 8.5, [System.Drawing.FontStyle]::Bold)
$titleLabel.AutoSize = $false
$titleLabel.Width = 176
$titleLabel.Height = 16
$titleLabel.Left = 12
$titleLabel.Top = 10
$titleLabel.Text = "Browse With Jarvis"
$browsePanel.Controls.Add($titleLabel)

$queryBox = New-Object System.Windows.Forms.TextBox
$queryBox.Left = 12
$queryBox.Top = 34
$queryBox.Width = 180
$queryBox.Height = 22
$queryBox.BackColor = [System.Drawing.Color]::FromArgb(242, 238, 248)
$queryBox.ForeColor = [System.Drawing.Color]::FromArgb(28, 18, 46)
$browsePanel.Controls.Add($queryBox)

$hintLabel = New-Object System.Windows.Forms.Label
$hintLabel.ForeColor = [System.Drawing.Color]::FromArgb(188, 175, 214)
$hintLabel.BackColor = [System.Drawing.Color]::Transparent
$hintLabel.Font = New-Object System.Drawing.Font("Segoe UI", 7.5, [System.Drawing.FontStyle]::Regular)
$hintLabel.AutoSize = $false
$hintLabel.Width = 180
$hintLabel.Height = 14
$hintLabel.Left = 12
$hintLabel.Top = 60
$hintLabel.Text = "Type a URL, query, or news topic"
$browsePanel.Controls.Add($hintLabel)

function New-OrbButton([string]$text, [int]$left) {
    $button = New-Object System.Windows.Forms.Button
    $button.Text = $text
    $button.Left = $left
    $button.Top = 78
    $button.Width = 56
    $button.Height = 20
    $button.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
    $button.FlatAppearance.BorderSize = 0
    $button.BackColor = [System.Drawing.Color]::FromArgb(75, 45, 120)
    $button.ForeColor = [System.Drawing.Color]::FromArgb(248, 241, 255)
    $button.Font = New-Object System.Drawing.Font("Segoe UI", 7.5, [System.Drawing.FontStyle]::Bold)
    return $button
}

$goButton = New-OrbButton "Go" 12
$searchButton = New-OrbButton "Search" 74
$newsButton = New-OrbButton "News" 136
$browsePanel.Controls.AddRange(@($goButton, $searchButton, $newsButton))

$stateColors = @{
    waiting = @([System.Drawing.Color]::FromArgb(40,12,86), [System.Drawing.Color]::FromArgb(173,140,255), [System.Drawing.Color]::FromArgb(117,63,245))
    acting = @([System.Drawing.Color]::FromArgb(68,28,128), [System.Drawing.Color]::FromArgb(236,214,255), [System.Drawing.Color]::FromArgb(185,95,255))
    idle = @([System.Drawing.Color]::FromArgb(30,16,58), [System.Drawing.Color]::FromArgb(132,110,182), [System.Drawing.Color]::FromArgb(84,72,122))
}

$currentState = "waiting"
$pulse = 0

function Toggle-BrowsePanel {
    $browsePanel.Visible = -not $browsePanel.Visible
    if ($browsePanel.Visible) {
        $queryBox.Focus()
        $queryBox.SelectAll()
    }
}

function Open-OverlaySearch([string]$mode) {
    $query = $queryBox.Text.Trim()
    if ($mode -eq "go") {
        if (-not $query) { return }
        if ($query -notmatch "^[a-z][a-z0-9+\.-]*://") {
            if ($query -match "\.[a-z]{2,}(/.*)?$") {
                $query = "https://$query"
            } else {
                $query = "https://www.google.com/search?q=$([uri]::EscapeDataString($query))"
            }
        }
        Start-Process $query | Out-Null
        return
    }

    if ($mode -eq "news") {
        if (-not $query) {
            Start-Process "https://news.google.com/topstories?hl=en-US&gl=US&ceid=US:en" | Out-Null
        } else {
            Start-Process "https://news.google.com/search?q=$([uri]::EscapeDataString($query))&hl=en-US&gl=US&ceid=US:en" | Out-Null
        }
        return
    }

    if (-not $query) { return }
    Start-Process "https://www.google.com/search?q=$([uri]::EscapeDataString($query))" | Out-Null
}

$goButton.Add_Click({ Open-OverlaySearch "go" })
$searchButton.Add_Click({ Open-OverlaySearch "search" })
$newsButton.Add_Click({ Open-OverlaySearch "news" })
$queryBox.Add_KeyDown({
    param($sender, $e)
    if ($e.KeyCode -eq [System.Windows.Forms.Keys]::Enter) {
        Open-OverlaySearch "search"
        $e.SuppressKeyPress = $true
    }
})
$orbPanel.Add_Click({ Toggle-BrowsePanel })
$label.Add_Click({ Toggle-BrowsePanel })

$orbPanel.Add_Paint({
    param($sender, $e)
    $theme = $stateColors[$currentState]
    if (-not $theme) { $theme = $stateColors["waiting"] }

    $offset = [math]::Floor(($pulse % 18) / 3)
    $glowBrush = New-Object System.Drawing.SolidBrush($theme[0])
    $ringBrush = New-Object System.Drawing.SolidBrush($theme[1])
    $fillBrush = New-Object System.Drawing.SolidBrush($theme[2])
    $highlightBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(248,235,255))
    $specBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::White)
    $pulsePen = New-Object System.Drawing.Pen($theme[1], 2)

    $e.Graphics.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $e.Graphics.FillEllipse($glowBrush, 18, 16, 82, 82)
    $e.Graphics.FillEllipse($ringBrush, 24, 22, 70, 70)
    $e.Graphics.FillEllipse($fillBrush, 30, 28, 58, 58)
    $e.Graphics.FillEllipse($highlightBrush, 44, 39, 20, 20)
    $e.Graphics.FillEllipse($specBrush, 51, 34, 7, 7)
    $e.Graphics.DrawEllipse($pulsePen, 15 - $offset, 13 - $offset, 88 + ($offset * 2), 88 + ($offset * 2))

    $glowBrush.Dispose()
    $ringBrush.Dispose()
    $fillBrush.Dispose()
    $highlightBrush.Dispose()
    $specBrush.Dispose()
    $pulsePen.Dispose()
})

$form.Add_FormClosed({
    if (Test-Path $orbHeartbeatPath) {
        Remove-Item -LiteralPath $orbHeartbeatPath -Force -ErrorAction SilentlyContinue
    }
    [System.Windows.Forms.Application]::ExitThread()
})

$form.Show()

while ($form.Visible) {
    $pulse = ($pulse + 1) % 15
    try {
        $trackedPid = $JarvisPid
        if ($trackedPid -le 0) {
            if (-not (Test-Path $pidPath)) {
                Start-Sleep -Milliseconds 150
                [System.Windows.Forms.Application]::DoEvents()
                continue
            }
            $trackedPid = [int](Get-Content $pidPath -Raw).Trim()
        }
        [void][System.Diagnostics.Process]::GetProcessById($trackedPid)
    } catch {
        break
    }
    try {
        $heartbeat = @{
            pid = $trackedPid
            visible = $true
            timestamp = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000.0
        } | ConvertTo-Json -Compress
        Set-Content -LiteralPath $orbHeartbeatPath -Value $heartbeat -Encoding UTF8
    } catch {
    }
    if (Test-Path $statusPath) {
        try {
            $payload = Get-Content $statusPath -Raw | ConvertFrom-Json
            if ($payload.state) {
                $sourceState = [string]$payload.state
                switch ($sourceState) {
                    "idle" { $currentState = "waiting" }
                    "wake" { $currentState = "acting" }
                    "listening" { $currentState = "acting" }
                    "thinking" { $currentState = "acting" }
                    "success" { $currentState = "idle" }
                    "warning" { $currentState = "idle" }
                    "error" { $currentState = "idle" }
                    "offline" { $currentState = "idle" }
                    default { $currentState = "waiting" }
                }
            }
            switch ($currentState) {
                "waiting" { $label.Text = "waiting" }
                "acting" { $label.Text = "acting" }
                "idle" { $label.Text = "idle" }
            }
        } catch {
        }
    }
    $orbPanel.Invalidate()
    [System.Windows.Forms.Application]::DoEvents()
    Start-Sleep -Milliseconds 150
}

$form.Close()
if (Test-Path $orbHeartbeatPath) {
    Remove-Item -LiteralPath $orbHeartbeatPath -Force -ErrorAction SilentlyContinue
}
$mutex.ReleaseMutex()
$mutex.Dispose()
