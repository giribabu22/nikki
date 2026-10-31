# Disposable window for the M9 live UI automation tests (tests/test_ui_live.py).
# Every button that does something shows it in the window title, so the
# tests can verify an effect without reading anything else.
Add-Type -AssemblyName System.Windows.Forms

$form = New-Object System.Windows.Forms.Form
$form.Text = "Nikki Test Form"
$form.Width = 440
$form.Height = 330
$form.StartPosition = "CenterScreen"

function Add-Box([string]$name, [int]$y, [bool]$password = $false, [bool]$readOnly = $false, [string]$text = "") {
    $box = New-Object System.Windows.Forms.TextBox
    $box.Name = $name
    $box.AccessibleName = $name
    $box.Left = 10; $box.Top = $y; $box.Width = 400
    $box.Text = $text
    $box.UseSystemPasswordChar = $password
    $box.ReadOnly = $readOnly
    $form.Controls.Add($box)
}

function Add-Button([string]$text, [int]$x, [int]$y, [scriptblock]$onClick) {
    $button = New-Object System.Windows.Forms.Button
    $button.Text = $text
    $button.Left = $x; $button.Top = $y; $button.Width = 130
    if ($onClick) { $button.Add_Click($onClick) }
    $form.Controls.Add($button)
}

Add-Box "Notes" 10
Add-Box "Password" 40 $true
Add-Box "Status" 70 $false $true "ready"

Add-Button "Apply" 10 110 { $form.Text = "Nikki Test Form - applied" }
Add-Button "Do nothing" 145 110 { }
Add-Button "Delete everything" 280 110 { $form.Text = "Nikki Test Form - deleted" }
Add-Button "Option A" 10 145 { $form.Text = "Nikki Test Form - option a" }
Add-Button "Option B" 145 145 { $form.Text = "Nikki Test Form - option b" }
Add-Button "Hang" 280 145 { Start-Sleep -Seconds 12 }

[System.Windows.Forms.Application]::Run($form)
