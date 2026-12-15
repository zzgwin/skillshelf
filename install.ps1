<#
  skillshelf - 一键安装技能到本机
  用法：
    .\install.ps1 -Dest "$env:USERPROFILE\.claude\skills"          # 安装全部
    .\install.ps1 -Dest "$env:USERPROFILE\.claude\skills" -Only pdf,xlsx
    .\install.ps1 -Dest "D:\skills" -Force                          # 覆盖已存在的同名技能
#>
param(
  [Parameter(Mandatory = $true)][string]$Dest,
  [string[]]$Only,
  [switch]$Force
)
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot 'skills'
if (-not (Test-Path $src)) { throw "找不到 skills 目录：$src" }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$dirs = Get-ChildItem $src -Directory
if ($Only) { $dirs = $dirs | Where-Object { $Only -contains $_.Name } }
$ok = 0; $skip = 0
foreach ($d in $dirs) {
  $target = Join-Path $Dest $d.Name
  if ((Test-Path $target) -and -not $Force) { Write-Host "跳过（已存在）：$($d.Name)"; $skip++; continue }
  Copy-Item $d.FullName -Destination $target -Recurse -Force
  Write-Host "已安装：$($d.Name)"; $ok++
}
Write-Host "`n完成：安装 $ok 个，跳过 $skip 个 -> $Dest"
