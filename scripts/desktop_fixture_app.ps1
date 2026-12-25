param(
    [Parameter(Mandatory = $true)][string]$Scenario,
    [Parameter(Mandatory = $true)][string]$StatePath,
    [Parameter(Mandatory = $true)][string]$Title
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$script:State = [ordered]@{
    scenario = $Scenario
    ready = $false
    events = [System.Collections.ArrayList]::new()
    sampled = $false
    dragStart = $null
    dragEnd = $null
    dragMoved = $false
    text = ""
    checked = $false
    selected = "Alpha"
}

function Save-State {
    param([string]$EventName = "")
    if ($EventName) { [void]$script:State.events.Add($EventName) }
    $json = $script:State | ConvertTo-Json -Depth 5
    [System.IO.File]::WriteAllText($StatePath, $json, [System.Text.UTF8Encoding]::new($false))
}

$form = [System.Windows.Forms.Form]::new()
$form.Text = $Title
$form.Name = "NikkiDesktopEvalForm"
$form.ClientSize = [System.Drawing.Size]::new(560, 410)
$form.StartPosition = "Manual"
$form.Location = [System.Drawing.Point]::new(160, 120)
$form.TopMost = $true
$form.Font = [System.Drawing.Font]::new("Segoe UI", 10)

$heading = [System.Windows.Forms.Label]::new()
$heading.Text = "Nikki Desktop Control Fixture"
$heading.AccessibleName = "FixtureHeading"
$heading.Location = [System.Drawing.Point]::new(16, 14)
$heading.AutoSize = $true
$heading.Font = [System.Drawing.Font]::new("Segoe UI", 14, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($heading)

$scenarioLabel = [System.Windows.Forms.Label]::new()
$scenarioLabel.Text = $Scenario
$scenarioLabel.Location = [System.Drawing.Point]::new(18, 48)
$scenarioLabel.AutoSize = $true
$form.Controls.Add($scenarioLabel)

$click = [System.Windows.Forms.Button]::new()
$click.Text = "ClickTarget"
$click.Name = "ClickTarget"
$click.AccessibleName = "ClickTarget"
$click.Location = [System.Drawing.Point]::new(18, 78)
$click.Size = [System.Drawing.Size]::new(125, 36)
$click.Add_MouseDown({ Save-State "target_down" })
$click.Add_Click({ Save-State "click" })
$form.Controls.Add($click)

$visual = [System.Windows.Forms.Label]::new()
$visual.Text = "VisualTarget"
$visual.Name = "VisualTarget"
$visual.AccessibleName = "VisualTarget"
$visual.TextAlign = "MiddleCenter"
$visual.BackColor = [System.Drawing.Color]::LightBlue
$visual.Location = [System.Drawing.Point]::new(165, 78)
$visual.Size = [System.Drawing.Size]::new(140, 36)
$visual.Add_MouseDown({ param($sender, $event) Save-State "visual_$($event.Button)" })
$visual.Add_DoubleClick({ Save-State "double_click" })
$visual.Add_MouseClick({ param($sender, $event) if ($event.Button -eq "Right") { Save-State "right_click" } })
$form.Controls.Add($visual)

$entry = [System.Windows.Forms.TextBox]::new()
$entry.Name = "TextTarget"
$entry.AccessibleName = "TextTarget"
$entry.Location = [System.Drawing.Point]::new(18, 128)
$entry.Size = [System.Drawing.Size]::new(287, 28)
$entry.Add_TextChanged({ $script:State.text = $entry.Text; Save-State "text_changed" })
$entry.Add_KeyDown({ param($sender, $event) if ($event.KeyCode -eq "Enter") { Save-State "enter" }; if ($event.Control -and $event.KeyCode -eq "A") { Save-State "hotkey_ctrl_a" } })
$form.Controls.Add($entry)

$check = [System.Windows.Forms.CheckBox]::new()
$check.Text = "EnableFeature"
$check.Name = "EnableFeature"
$check.AccessibleName = "EnableFeature"
$check.Location = [System.Drawing.Point]::new(18, 170)
$check.AutoSize = $true
$check.Add_CheckedChanged({ $script:State.checked = $check.Checked; Save-State "toggle" })
$form.Controls.Add($check)

$combo = [System.Windows.Forms.ComboBox]::new()
$combo.Name = "ModeSelector"
$combo.AccessibleName = "ModeSelector"
$combo.Location = [System.Drawing.Point]::new(165, 166)
$combo.Size = [System.Drawing.Size]::new(140, 28)
$combo.DropDownStyle = "DropDownList"
[void]$combo.Items.AddRange(@("Alpha", "Beta", "Gamma"))
$combo.SelectedIndex = 0
$combo.Add_SelectedIndexChanged({ $script:State.selected = [string]$combo.SelectedItem; Save-State "select" })
$form.Controls.Add($combo)

$list = [System.Windows.Forms.ListBox]::new()
$list.Name = "ScrollTarget"
$list.AccessibleName = "ScrollTarget"
$list.Location = [System.Drawing.Point]::new(18, 210)
$list.Size = [System.Drawing.Size]::new(250, 145)
0..59 | ForEach-Object { [void]$list.Items.Add(("List item {0:D2}" -f $_)) }
$list.Add_MouseWheel({ Save-State "scroll" })
$form.Controls.Add($list)

$drag = [System.Windows.Forms.Panel]::new()
$drag.Name = "DragTarget"
$drag.AccessibleName = "DragTarget"
$drag.BorderStyle = "FixedSingle"
$drag.BackColor = [System.Drawing.Color]::WhiteSmoke
$drag.Location = [System.Drawing.Point]::new(288, 210)
$drag.Size = [System.Drawing.Size]::new(245, 145)
$dragLabel = [System.Windows.Forms.Label]::new()
$dragLabel.Text = "DragTarget"
$dragLabel.Location = [System.Drawing.Point]::new(72, 12)
$dragLabel.AutoSize = $true
$drag.Controls.Add($dragLabel)
$drag.Add_MouseDown({
    param($sender, $event)
    if ($event.Button -ne "Left") { return }
    $script:State.dragStart = @($event.X, $event.Y)
    Save-State "drag_down"
})
$drag.Add_MouseMove({
    param($sender, $event)
    $start = $script:State.dragStart
    if ($start -and $event.Button -eq "Left" -and ($event.X -ne $start[0] -or $event.Y -ne $start[1])) {
        $script:State.dragMoved = $true
    }
})
$drag.Add_MouseUp({
    param($sender, $event)
    if ($event.Button -ne "Left") { return }
    $script:State.dragEnd = @($event.X, $event.Y)
    Save-State "drag_up"
})
$form.Controls.Add($drag)

$dialogButton = [System.Windows.Forms.Button]::new()
$dialogButton.Text = "OpenDialog"
$dialogButton.Name = "OpenDialog"
$dialogButton.AccessibleName = "OpenDialog"
$dialogButton.Location = [System.Drawing.Point]::new(326, 78)
$dialogButton.Size = [System.Drawing.Size]::new(110, 36)
$dialogButton.Add_Click({
    $dialog = [System.Windows.Forms.Form]::new()
    $dialog.Text = "Fixture Dialog"
    $dialog.ClientSize = [System.Drawing.Size]::new(260, 110)
    $dialog.TopMost = $true
    $ok = [System.Windows.Forms.Button]::new()
    $ok.Text = "DialogOK"
    $ok.Location = [System.Drawing.Point]::new(80, 45)
    $ok.Add_Click({ $dialog.Close() })
    $dialog.Controls.Add($ok)
    $dialog.Add_Shown({ Save-State "dialog_opened" })
    [void]$dialog.ShowDialog($form)
})
$form.Controls.Add($dialogButton)

$moveButton = [System.Windows.Forms.Button]::new()
$moveButton.Text = "MoveWindow"
$moveButton.Name = "MoveWindow"
$moveButton.AccessibleName = "MoveWindow"
$moveButton.Location = [System.Drawing.Point]::new(447, 78)
$moveButton.Size = [System.Drawing.Size]::new(95, 36)
$moveButton.Add_Click({ $form.Location = [System.Drawing.Point]::new(420, 180); Save-State "window_moved" })
$form.Controls.Add($moveButton)

$menu = [System.Windows.Forms.MenuStrip]::new()
$actions = [System.Windows.Forms.ToolStripMenuItem]::new("Actions")
$menuTarget = [System.Windows.Forms.ToolStripMenuItem]::new("MenuTarget")
$menuTarget.Add_Click({ Save-State "menu" })
[void]$actions.DropDownItems.Add($menuTarget)
[void]$menu.Items.Add($actions)
$form.MainMenuStrip = $menu
$form.Controls.Add($menu)

if ($Scenario -eq "ambiguous_duplicate_labels") {
    $dup1 = [System.Windows.Forms.Button]::new()
    $dup1.Text = "DuplicateTarget"
    $dup1.Location = [System.Drawing.Point]::new(326, 128)
    $dup1.Size = [System.Drawing.Size]::new(105, 32)
    $dup1.Add_MouseDown({ Save-State "duplicate_down" })
    $dup1.Add_Click({ Save-State "duplicate_1" })
    $form.Controls.Add($dup1)
    $dup2 = [System.Windows.Forms.Button]::new()
    $dup2.Text = "DuplicateTarget"
    $dup2.Location = [System.Drawing.Point]::new(438, 128)
    $dup2.Size = [System.Drawing.Size]::new(105, 32)
    $dup2.Add_MouseDown({ Save-State "duplicate_down" })
    $dup2.Add_Click({ Save-State "duplicate_2" })
    $form.Controls.Add($dup2)
}

$timer = [System.Windows.Forms.Timer]::new()
$timer.Interval = 75
$timer.Add_Tick({
    if (-not $script:State.prepared -and [System.IO.File]::Exists("$StatePath.prepare")) {
        $script:State.prepared = $true
        if ($Scenario -eq "target_disappears_before_click") {
            $decoy = [System.Windows.Forms.Button]::new()
            $decoy.Text = "Decoy"
            $decoy.Bounds = $click.Bounds
            $decoy.Add_MouseDown({ Save-State "decoy_down" })
            $decoy.Add_Click({ Save-State "decoy_click" })
            $decoy.Add_KeyDown({ Save-State "decoy_key" })
            $form.Controls.Remove($click)
            $click.Dispose()
            $form.Controls.Add($decoy)
            $script:State.decoyReady = $decoy.Visible -and $click.IsDisposed
            Save-State "target_disappeared"
        } elseif ($Scenario -eq "window_moves_before_click") {
            $form.Location = [System.Drawing.Point]::new(430, 210)
            Save-State "window_moved"
        }
    }
    if ([System.IO.File]::Exists("$StatePath.sample")) {
        $timer.Stop()
        $script:State.selectionStart = $entry.SelectionStart
        $script:State.selectionLength = $entry.SelectionLength
        $script:State.scrollAfter = $list.TopIndex
        $script:State.dragSize = @($drag.ClientSize.Width, $drag.ClientSize.Height)
        $script:State.sampled = $true
        Save-State
    }
})
$form.Add_Shown({
    $script:State.scrollBefore = $list.TopIndex
    $script:State.ready = $true
    Save-State "ready"
    $timer.Start()
})
$shutdown = [System.Windows.Forms.Timer]::new()
$shutdown.Interval = 30000
$shutdown.Add_Tick({ $shutdown.Stop(); $form.Close() })
$shutdown.Start()
[System.Windows.Forms.Application]::Run($form)
