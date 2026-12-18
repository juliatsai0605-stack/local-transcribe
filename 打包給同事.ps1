# 打包給同事：把工具程式和已下載的四個模型複製到新資料夾，整包交給沒有網路的電腦（可用隨身碟）。
# 用法：powershell -ExecutionPolicy Bypass -File .\打包給同事.ps1 -To "F:\錄音轉稿工具"
# 不會複製：.venv（對方電腦要自己跑 install.ps1 -SkipModels）、你的錄音和轉稿結果、使用者設定.json。
param([Parameter(Mandatory = $true)][string]$To)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
if (Test-Path $To) { Write-Host "目的地已存在，請換一個新的資料夾名稱：$To" -ForegroundColor Red; exit 1 }
New-Item -ItemType Directory -Path $To | Out-Null
Get-ChildItem $here -Force | Where-Object { $_.Name -notin '.venv', '.venv-convert', '.git', '__pycache__', '使用者設定.json' -and $_.Name -notlike '轉稿結果_*' } |
  ForEach-Object { Write-Host "複製 $($_.Name)…"; Copy-Item $_.FullName (Join-Path $To $_.Name) -Recurse }
Write-Host "完成：$To（對方電腦執行 install.ps1 時，已有的模型不會重新下載）" -ForegroundColor Green
