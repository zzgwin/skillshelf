<#
.SYNOPSIS
    HTML to PDF converter (Windows)

.DESCRIPTION
    Convert HTML files to PDF (.pdf) via Playwright headless Chromium.
    Auto-manages Python venv/conda, installs deps on first run (including Playwright Chromium).

    PDF pipeline (in order):
      1. impact_analyzer.py  - records known-limitations list (info level, no confirmation gate)
      2. backup guard        - backs up existing output to convert-backup/ before overwrite
      3. html2pdf.py         - the conversion itself (near 1:1 Chromium print rendering)

.EXAMPLE
    .\convert.ps1 -InputFile "report.html" -OutputFile "report.pdf"
#>

param(
    [Parameter(Mandatory=$true)][ValidatePattern('\.html?$', Options='IgnoreCase')][string]$InputFile,
    [Parameter(Mandatory=$true)][string]$OutputFile
)

$ErrorActionPreference = "Continue"

# ===== 编码设置：确保 PowerShell 5.1 下 Python 输出中文不乱码 =====
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

# $PSScriptRoot may be empty when invoked via & from another session
$ScriptDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.PSCommandPath }
if (-not $ScriptDir) { $ScriptDir = "." }
$ScriptsDir = Split-Path $ScriptDir  # parent: scripts/ directory

# ===== Environment detection =====
function Get-PythonCmd {
    $useVenv = $false

    # Prefer conda (env 名与 html-generator 共用同一转换环境，避免重复安装依赖)
    $condaPath = Get-Command conda -ErrorAction SilentlyContinue
    if ($condaPath) {
        Write-Host "[INFO] conda detected, using conda environment" -ForegroundColor Cyan
        $envName = "html-convert"
        # 注意：conda 的进度条/通知写到 stderr，PowerShell 5.1 下会混入 stdout 污染后续变量，
        # 因此这里把 stderr 重定向到 $null，且创建失败时用标志回退 venv 而非依赖变量清空。
        $condaEnvs = conda env list 2>$null
        if (-not ($condaEnvs -match $envName)) {
            Write-Host "[INFO] First run, creating conda env $envName (~1min)..." -ForegroundColor Yellow
            conda create -n $envName python=3.11 -y 2>$null | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[WARN] conda 环境创建失败（可能是镜像源/网络问题），回退到 venv..." -ForegroundColor Yellow
                $useVenv = $true
            }
            # 刷新环境列表（新建后重新获取）
            $condaEnvs = conda env list 2>$null
        }
        if (-not $useVenv) {
            # 提取 conda 环境的 python.exe 路径，直接调用
            # 避免 conda run 的启动开销（每次约 6 秒）和 2>$null 导致退出码恒为 2 的误判
            $envLine = $condaEnvs | Where-Object { $_ -match "\b$envName\s" } | Select-Object -First 1
            $envDir = if ($envLine) { ($envLine -split '\s+') | Where-Object { $_ -match '\\|/' } | Select-Object -First 1 } else { $null }
            $envPython = if ($envDir) { Join-Path $envDir "python.exe" } else { $null }
            if (-not $envPython -or -not (Test-Path $envPython)) {
                Write-Host "[WARN] 无法定位 conda 环境的 python.exe，回退到 venv..." -ForegroundColor Yellow
                $useVenv = $true
            } else {
                # Check and install deps（直接用 python.exe，退出码可靠）
                # pymupdf：check_pdf 产物验收、postprocess_pdf 页码盖印、html2pdf 空白页检测（PDF 链必装）
                & $envPython -c "import bs4, lxml, pymupdf" 2>$null
                if ($LASTEXITCODE -ne 0) {
                    Write-Host "[INFO] First run, installing dependencies..." -ForegroundColor Yellow
                    $reqPath = Join-Path $ScriptsDir "requirements.txt"
                    & $envPython -m pip install -r $reqPath --quiet 2>$null | Out-Null
                }
                # Playwright（pdf 渲染必需）
                & $envPython -c "import playwright" 2>$null
                if ($LASTEXITCODE -ne 0) {
                    Write-Host "[INFO] Installing Playwright (includes Chromium, ~100MB)..." -ForegroundColor Yellow
                    & $envPython -m pip install playwright --quiet 2>$null | Out-Null
                    & $envPython -m playwright install chromium 2>$null | Out-Null
                }
                Write-Host "[INFO] conda environment ready" -ForegroundColor Green
                return $envPython
            }
        }
    }

    # Fallback to venv (use absolute python.exe path directly, no reliance on activation)
    if (-not $useVenv) { Write-Host "[INFO] Using venv environment" -ForegroundColor Cyan }
    $envPath = Join-Path $env:USERPROFILE ".html-convert-env"
    $venvPython = Join-Path $envPath "Scripts\python.exe"
    if (-not (Test-Path $venvPython)) {
        Write-Host "[INFO] First run, creating venv and installing deps (~1min)..." -ForegroundColor Yellow
        python -m venv $envPath | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to create venv, please ensure Python 3.11+ is installed" -ForegroundColor Red
            exit 1
        }
        $reqPath = Join-Path $ScriptsDir "requirements.txt"
        & $venvPython -m pip install -r $reqPath --quiet | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to install dependencies" -ForegroundColor Red
            exit 1
        }
        Write-Host "[INFO] Installing Playwright (includes Chromium, ~100MB)..." -ForegroundColor Yellow
        & $venvPython -m pip install playwright --quiet | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to install Playwright" -ForegroundColor Red
            exit 1
        }
        & $venvPython -m playwright install chromium
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to install Playwright Chromium" -ForegroundColor Red
            exit 1
        }
        Write-Host "[INFO] Environment ready" -ForegroundColor Green
    } else {
        # venv 已存在：检查依赖是否齐全（缺则补装）
        # pymupdf：PDF 验收/后处理链必装（同 conda 分支注释）
        & $venvPython -c "import bs4, lxml, pymupdf" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[INFO] Dependencies missing, installing..." -ForegroundColor Yellow
            $reqPath = Join-Path $ScriptsDir "requirements.txt"
            & $venvPython -m pip install -r $reqPath --quiet | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERROR] Failed to install dependencies" -ForegroundColor Red
                exit 1
            }
        }
        # 检查 Playwright
        & $venvPython -c "import playwright" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[INFO] Installing Playwright (includes Chromium, ~100MB)..." -ForegroundColor Yellow
            & $venvPython -m pip install playwright --quiet | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERROR] Failed to install Playwright" -ForegroundColor Red
                exit 1
            }
            & $venvPython -m playwright install chromium | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[ERROR] Failed to install Playwright Chromium" -ForegroundColor Red
                exit 1
            }
        }
    }
    return $venvPython
}

# ===== Check input file =====
if (-not (Test-Path $InputFile)) {
    Write-Host "[ERROR] Input file not found: $InputFile" -ForegroundColor Red
    exit 1
}

# ===== Prepare environment =====
$pythonCmd = Get-PythonCmd

# ===== Helper: run Python script =====
# $pythonCmd 是 Get-PythonCmd 返回的 python.exe 绝对路径（conda 或 venv 的 python
# 均可直接用 & 调用，比 conda run 更快且退出码可靠）。数组参数用 @ScriptArgs 透传，
# 避免 Invoke-Expression 字符串拼接被 PowerShell 误解析。
function Run-PythonScript {
    param([string]$ScriptPath, [string[]]$ScriptArgs)
    & $pythonCmd $ScriptPath @ScriptArgs
}

# ===== 覆盖前守护：备份 =====
# 覆盖同名旧产物前无条件备份到「输出目录/convert-backup/」（{原名}.{yyyyMMdd-HHmmss}.pdf），
# 每文件（同原名）保留最近 3 份，超出清最旧。备份失败（文件被占用等）立即中止，绝不裸覆盖。
function Backup-OutputFile {
    param([string]$Path)
    $outDir = Split-Path -Parent $Path
    if (-not $outDir) { $outDir = (Get-Location).Path }
    $backupDir = Join-Path $outDir "convert-backup"
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    $baseName = [System.IO.Path]::GetFileNameWithoutExtension($Path)
    $ext = [System.IO.Path]::GetExtension($Path)
    $ts = Get-Date -Format 'yyyyMMdd-HHmmss'
    $backupPath = Join-Path $backupDir ("{0}.{1}{2}" -f $baseName, $ts, $ext)
    Copy-Item -LiteralPath $Path -Destination $backupPath -Force
    if (-not (Test-Path -LiteralPath $backupPath)) {
        Write-Host "[ERROR] 备份失败（文件被占用？），为防覆盖中止转换: $backupPath" -ForegroundColor Red
        exit 1
    }
    Write-Host "[INFO] 已备份旧产物: $backupPath" -ForegroundColor Cyan
    # 每文件保留最近 3 份（名字内嵌时间戳，按名排序即按时间排序）
    $pattern = '^{0}\.\d{{8}}-\d{{6}}{1}$' -f [regex]::Escape($baseName), [regex]::Escape($ext)
    $olds = @(Get-ChildItem -LiteralPath $backupDir -File | Where-Object { $_.Name -match $pattern } | Sort-Object Name)
    if ($olds.Count -gt 3) {
        $olds | Select-Object -First ($olds.Count - 3) | ForEach-Object {
            Remove-Item -LiteralPath $_.FullName -Force
            Write-Host "[INFO] 已清理旧备份: $($_.Name)" -ForegroundColor DarkCyan
        }
    }
}

# ===== 转换前影响分析（PDF 专用：纯告知级，记录已知限制，不弹确认） =====
Write-Host "[INFO] Analyzing PDF conversion impact..." -ForegroundColor Cyan
$jsonResult = Run-PythonScript (Join-Path $ScriptsDir "impact_analyzer.py") @($InputFile, "--json")
$impactExit = $LASTEXITCODE

if ($jsonResult) {
    try {
        $parsed = $jsonResult | ConvertFrom-Json
        if ($parsed.items -and $parsed.items.Count -gt 0) {
            Write-Host "[INFO] PDF 已知限制（告知级，交付说明中列出）:" -ForegroundColor Cyan
            foreach ($item in $parsed.items) {
                Write-Host "  - $item" -ForegroundColor DarkCyan
            }
        }
    } catch {
        # JSON 解析失败不阻塞流程（影响分析仅为告知级）
        Write-Host "[WARN] 影响分析输出无法解析（退出码 $impactExit），跳过记录继续转换" -ForegroundColor Yellow
    }
} else {
    Write-Host "[WARN] 影响分析无输出（退出码 $impactExit），跳过记录继续转换" -ForegroundColor Yellow
}

# ===== 覆盖前守护：备份（PDF 无元数据可验章，仅备份兜底） =====
if (Test-Path -LiteralPath $OutputFile) {
    Backup-OutputFile -Path $OutputFile
}

# ===== Execute conversion =====
Write-Host "[INFO] Converting: $InputFile -> $OutputFile (pdf)" -ForegroundColor Cyan
Run-PythonScript (Join-Path $ScriptsDir "html2pdf.py") @($InputFile, $OutputFile)

if ($LASTEXITCODE -eq 0) {
    Write-Host "[OK] Conversion complete: $OutputFile" -ForegroundColor Green
} else {
    Write-Host "[ERROR] Conversion failed" -ForegroundColor Red
    exit 1
}
