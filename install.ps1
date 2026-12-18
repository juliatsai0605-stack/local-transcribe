# 錄音轉稿工具 一鍵安裝（Windows 10／11）
# 用法：在本資料夾按右鍵「在終端機中開啟」，輸入：
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
# 選項：-SkipCuda   不裝 NVIDIA GPU 函式庫（沒有 NVIDIA 顯示卡時會自動略過）
#       -SkipModels 只裝程式，不下載模型（之後可再執行一次本程式補下載）
#       -NoShortcut 不建立桌面捷徑
param([switch]$SkipCuda, [switch]$SkipModels, [switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
Set-Location $here
Write-Host "== 錄音轉稿工具 安裝 ==" -ForegroundColor Cyan

# 1. Python 3.12
$py = $null
try { & py -3.12 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @('py', '-3.12') } } catch {}
if (-not $py) {
  Write-Host "找不到 Python 3.12。請先到 https://www.python.org/downloads/ 安裝 Python 3.12，再重新執行本程式。" -ForegroundColor Red
  exit 1
}

# 2. 工具自己的 Python 環境（不影響電腦上其他 Python）
if (-not (Test-Path .venv\Scripts\python.exe)) { & $py[0] $py[1] -m venv .venv }
$vpy = "$here\.venv\Scripts\python.exe"
& $vpy -m pip install --disable-pip-version-check -q -r requirements.txt
if ($LASTEXITCODE) { Write-Host "套件安裝失敗。" -ForegroundColor Red; exit 1 }

# 3. NVIDIA 顯示卡的 CUDA 函式庫（約 1.9 GB）
$gpu = [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
if ($gpu -and -not $SkipCuda) {
  Write-Host "偵測到 NVIDIA 顯示卡，安裝 CUDA 12 函式庫（約 1.9 GB）…"
  & $vpy -m pip install --disable-pip-version-check -q nvidia-cublas-cu12==12.9.2.10 nvidia-cudnn-cu12==9.29.0.40 nvidia-cuda-nvrtc-cu12==12.9.86
} else { Write-Host "沒有 NVIDIA 顯示卡（或選擇略過）：會用 CPU 轉稿，速度約慢 5～10 倍。" -ForegroundColor Yellow }

# 4. 下載模型（約 8 GB，第一次需要 20～60 分鐘，視網速而定）
if (-not $SkipModels) {
  & $vpy setup_models.py
  if ($LASTEXITCODE) { Write-Host "模型沒有全部準備好。可以再執行一次本程式，已下載的不會重抓。" -ForegroundColor Yellow }
}

# 5. 桌面捷徑
if ($NoShortcut) { Write-Host "完成（未建立捷徑）。" -ForegroundColor Green; exit 0 }
$desk = [Environment]::GetFolderPath('Desktop'); $ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut("$desk\錄音轉稿工具.lnk"); $s.TargetPath = "$here\.venv\Scripts\pythonw.exe"; $s.Arguments = "`"$here\app.py`""
$s.WorkingDirectory = $here; $s.IconLocation = "$here\icon.ico,0"; $s.Save()
Write-Host "完成。桌面已建立「錄音轉稿工具」捷徑。" -ForegroundColor Green
