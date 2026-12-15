#!/bin/bash
# ============================================================
# HTML → Word (.docx) 转换脚本 (macOS / Linux / Windows Git Bash)
# docx-generator 技能 Unix 入口。
#
# 骨架沿用 pdf-generator scripts/unix/convert.sh（同源上游）；
# 转换链路与 win/convert.ps1 对齐：
#   影响分析（降级需确认）→ 备份+验章守护（DRIFT→exit 3）
#   → html2docx.py 转换 → 表格防护后处理（best-effort）
#   → 页数闸门（--expected-pages，不达标 exit 4）
#
# 2026-11-09 分叉时移除的 Unix 入口，2026-11-10 恢复（技能共享给
# Unix 用户使用，需双入口可用）。
#
# 用法:
#   ./convert.sh --input report.html --output report.docx
#   ./convert.sh --input report.html --output report.docx --yes \
#                --expected-pages "10-12" --toc-planned
#   # 覆盖同名旧产物前自动备份到 convert-backup/（每文件留 3 份）
#   # 已被外部编辑器改过的产物：--drift-yes 放行（对话中已确认处置），否则 exit 3
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPTS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# ===== 解析参数 =====
INPUT=""
OUTPUT=""
YES=false
DRIFT_YES=false
EXPECTED_PAGES=""
TOC_PLANNED=false

while [[ $# -gt 0 ]]; do
    case "$1" in
        --input)          INPUT="$2";  shift 2 ;;
        --output)         OUTPUT="$2"; shift 2 ;;
        --yes)            YES=true;       shift ;;
        --drift-yes)      DRIFT_YES=true; shift ;;
        --expected-pages) EXPECTED_PAGES="$2"; shift 2 ;;
        --toc-planned)    TOC_PLANNED=true;    shift ;;
        *) echo "[ERROR] 未知参数: $1"; exit 1 ;;
    esac
done

if [[ -z "$INPUT" || -z "$OUTPUT" ]]; then
    echo "用法: $0 --input <html文件> --output <输出.docx> [--yes] [--drift-yes] [--expected-pages \"10-12\"|\"10\"|\"10+\"] [--toc-planned]"
    exit 1
fi

if [[ ! -f "$INPUT" ]]; then
    echo "[ERROR] 输入文件不存在: $INPUT"
    exit 1
fi

# 防中文输出乱码（对齐 win 版 PYTHONIOENCODING）
export PYTHONIOENCODING=utf-8

# Windows Git Bash 探测（venv 目录布局：Windows 为 Scripts/，Unix 为 bin/）
IS_WINBASH=false
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) IS_WINBASH=true ;;
esac

# ===== 环境检测与准备 =====
# 环境名与 html-generator / pdf-generator 共用同一转换环境（conda env
# html-convert；venv 路径 ~/.html-convert-env），已装过全量依赖的机器
# 可直接复用，免重复安装。pywin32 不装：Unix 无 Word COM，check_word/
# postprocess 的 COM 链按各检查的降级路径处理并显式输出降级原因。
setup_env() {
    # 优先用 conda
    if command -v conda &>/dev/null; then
        echo "[INFO] 检测到 conda，优先使用 conda 环境"
        local env_name="html-convert"
        if ! conda env list | grep -q "$env_name"; then
            echo "[INFO] 首次运行，正在创建 conda 环境 $env_name （约1分钟）..."
            conda create -n "$env_name" python=3.11 -y
        fi
        CONDA_RUN_PREFIX="conda run -n $env_name"
        # 检查并安装依赖（python-docx 为 Word 转换必需；pymupdf 为审计三连跑必装）
        if ! conda run -n "$env_name" python -c "import bs4, docx, lxml, pymupdf" 2>/dev/null; then
            echo "[INFO] 首次运行，正在安装依赖..."
            conda run -n "$env_name" pip install -r "$SCRIPTS_DIR/requirements.txt" --quiet
        fi
        # docx 图表卡截图需 Playwright
        if ! conda run -n "$env_name" python -c "import playwright" 2>/dev/null; then
            echo "[INFO] 正在安装 Playwright（含 Chromium 内核，约100MB）..."
            conda run -n "$env_name" pip install playwright --quiet
            conda run -n "$env_name" playwright install chromium 2>/dev/null || true
        fi
        echo "[INFO] conda 环境已就绪"
        return 0
    fi

    # 降级到 venv
    echo "[INFO] 使用 venv 环境"
    local env_path="$HOME/.html-convert-env"
    local act_path="$env_path/bin/activate"
    if [[ "$IS_WINBASH" == true ]]; then act_path="$env_path/Scripts/activate"; fi
    # python3 探测（Windows Store stub 防御：探测成功但不可执行时回退 python）
    local py_bin
    py_bin="$(command -v python3 || true)"
    if [[ -z "$py_bin" ]] || ! "$py_bin" -c "1" >/dev/null 2>&1; then
        py_bin="$(command -v python || true)"
        if [[ -z "$py_bin" ]]; then
            echo "[ERROR] 未找到可用的 python3/python，请先安装 Python 3.11+"
            exit 1
        fi
    fi
    if [[ ! -f "$act_path" ]]; then
        echo "[INFO] 首次运行，正在创建 venv 并安装依赖（约1分钟）..."
        "$py_bin" -m venv "$env_path"
        # set +u：部分版本 activate 脚本引用未定义变量（如 PS1），set -u 下会误报
        set +u
        source "$act_path"
        set -u
        pip install -r "$SCRIPTS_DIR/requirements.txt" --quiet
        echo "[INFO] 正在安装 Playwright（含 Chromium 内核，约100MB）..."
        pip install playwright --quiet
        playwright install chromium 2>/dev/null || true
        echo "[INFO] 环境准备完成"
    else
        set +u
        source "$act_path"
        set -u
        # 已有 venv：探测依赖是否齐全，缺则补装
        # python-docx（import docx）为 Word 转换必需；pymupdf 为审计三连跑必装
        if ! python -c "import bs4, docx, lxml, pymupdf" 2>/dev/null; then
            echo "[INFO] 依赖缺失，补装中..."
            pip install -r "$SCRIPTS_DIR/requirements.txt" --quiet
        fi
        if ! python -c "import playwright" 2>/dev/null; then
            echo "[INFO] 正在安装 Playwright（含 Chromium 内核，约100MB）..."
            pip install playwright --quiet
            playwright install chromium 2>/dev/null || true
        fi
    fi
    CONDA_RUN_PREFIX=""
}

# ===== 执行 python 脚本 =====
run_python() {
    local script="$1"; shift
    if [[ -n "${CONDA_RUN_PREFIX:-}" ]]; then
        $CONDA_RUN_PREFIX python "$script" "$@"
    else
        python "$script" "$@"
    fi
}

# ===== 覆盖前守护：备份 =====
# 覆盖同名旧产物前无条件备份到「输出目录/convert-backup/」（{原名}.{时间戳}.docx），
# 每文件（同原名）保留最近 3 份，超出清最旧。备份失败立即中止，绝不裸覆盖。
backup_output() {
    local path="$1" out_dir base_name ext backup_dir ts backup_path old
    out_dir="$(dirname "$path")"
    [ -n "$out_dir" ] || out_dir="."
    base_name="$(basename "$path")"
    ext="${base_name##*.}"
    base_name="${base_name%.*}"
    backup_dir="$out_dir/convert-backup"
    mkdir -p "$backup_dir"
    ts="$(date +%Y%m%d-%H%M%S)"
    backup_path="$backup_dir/$base_name.$ts.$ext"
    if ! cp -p "$path" "$backup_path" 2>/dev/null; then
        echo "[ERROR] 备份失败（文件被占用？），为防覆盖中止转换: $backup_path"
        exit 1
    fi
    echo "[INFO] 已备份旧产物: $backup_path"
    # 每文件保留最近 3 份（名字内嵌时间戳，按名排序即按时间排序；
    # 前缀+后缀双向锚定，避免「我的报告.docx」误匹配「报告.docx」的备份）
    ls -1 "$backup_dir" \
        | awk -v p="$base_name." -v s=".$ext" \
              'index($0, p) == 1 && index($0, s) == length($0) - length(s) + 1' \
        | sort -r | tail -n +4 \
        | while IFS= read -r old; do
            rm -f -- "$backup_dir/$old" || true
            echo "[INFO] 已清理旧备份: $old"
        done
}

setup_env

# ===== 转换前影响分析（docx 版：检测到降级需确认，--yes 跳过） =====
echo "[INFO] 正在分析转换影响..."
# 人类可读模式一次搞定：stdout 直接呈现降级清单（无降级时为 [OK] 提示），
# 退出码 0=无降级 / 1=存在已知降级（正常业务态，非运行失败）/ >1=运行失败。
# 不走 --json + 内联解析：conda run 不支持多行 -c 参数，stdin 透传也不可靠。
IMPACT_EXIT=0
run_python "$SCRIPTS_DIR/impact_analyzer.py" "$INPUT" --format docx || IMPACT_EXIT=$?

if [[ "$IMPACT_EXIT" -gt 1 ]]; then
    echo "[ERROR] 影响分析运行失败（exit $IMPACT_EXIT）"
    exit 1
fi

NEED_REMIND=false
if [[ "$IMPACT_EXIT" -eq 1 ]]; then NEED_REMIND=true; fi

if [[ "$NEED_REMIND" == true && "$YES" != true ]]; then
    echo "[REMINDER] 检测到转换降级（见上），是否继续?"
    # read EOF/失败（非交互管道场景）视同未确认，与 win 版 Read-Host 空输入行为一致
    if ! read -r -p "确认继续 (Y/N): " confirm; then
        confirm=""
    fi
    if [[ "$confirm" != "Y" && "$confirm" != "y" ]]; then
        echo "[INFO] 已取消转换"
        exit 0
    fi
elif [[ "$NEED_REMIND" == true && "$YES" == true ]]; then
    echo "[INFO] 检测到降级，--yes 已传入，跳过确认"
fi

# ===== 覆盖前守护：备份 + docx 验章（DRIFT → exit 3） =====
# docx 产物由 html2docx/postprocess 收尾盖章（lastModifiedBy=html-generator，
# 与上游 html-generator 技能同源 stamp；stamp_check.py 验此值）；
# 被外部编辑器（Word/WPS）保存过 = 章被重写 → 旧产物含人工修改，重转覆盖即丢失。
if [[ -f "$OUTPUT" ]]; then
    backup_output "$OUTPUT"
    STAMP_EXIT=0
    run_python "$SCRIPTS_DIR/stamp_check.py" "$OUTPUT" || STAMP_EXIT=$?
    if [[ "$STAMP_EXIT" -eq 1 ]]; then
        echo "[DRIFT] 产物已被外部编辑器保存过（含人工修改痕迹），重转将覆盖这些修改"
        PROCEED=false
        if [[ "$DRIFT_YES" == true ]]; then
            echo "[INFO] --drift-yes 已传入，继续转换（对话中已确认处置，已备份）"
            PROCEED=true
        else
            # read EOF/失败（非交互管道场景）视同拒绝覆盖，保持 exit 3 拦截
            if ! read -r -p "仍要覆盖吗 (Y/N): " drift_confirm; then
                drift_confirm=""
            fi
            if [[ "$drift_confirm" == "Y" || "$drift_confirm" == "y" ]]; then PROCEED=true; fi
        fi
        if [[ "$PROCEED" != true ]]; then
            echo "[DRIFT] 已中止转换以保护人工修改。处置选项: A 回填HTML后重转 / B 就地增量编辑 / C 放弃手改重转（重转需 --drift-yes）"
            exit 3
        fi
    elif [[ "$STAMP_EXIT" -ne 0 ]]; then
        echo "[WARN] 产物元数据无法读取，无法验证漂移（已备份，继续转换）"
    fi
fi

# ===== 执行转换 =====
echo "[INFO] 正在转换: $INPUT → $OUTPUT (docx)"
if ! run_python "$SCRIPTS_DIR/html2docx.py" "$INPUT" "$OUTPUT"; then
    echo "[ERROR] 转换失败"
    exit 1
fi
echo "[OK] 转换完成: $OUTPUT"

# ===== docx 表格防护自动后处理（对齐 win 版 2026-11-06） =====
# 表头不孤悬页尾 + 表格行不腰斩(cantSplit) + 窄列不竖排 + 尾部水印段治理；
# 只补不改、幂等；best-effort：失败仅 WARN 不阻塞——产物已生成，可手动补跑同一命令。
echo "[INFO] 正在应用表格防护后处理 (--table-header)..."
if run_python "$SCRIPTS_DIR/postprocess_docx.py" "$OUTPUT" --table-header; then
    echo "[OK] 表格防护已应用: $OUTPUT"
else
    echo "[WARN] 表格防护后处理失败，产物已生成（可手动补跑 postprocess_docx.py $OUTPUT --table-header）"
fi

# ===== 页数闸门（对齐 win 版 2026-11-10 容差拍板） =====
# --expected-pages 传用户目标（"10-12"/"10"/"10+"）；--toc-planned 表示后处理将加
# --toc（目录占 1 页，目标先扣 1）。默认 ±2；"N+" 请求不放松下限（保持 ±1）。
# Unix 无 Word COM 时 check_word 自动降级 soffice 转 PDF 数页数（显式输出降级原因），
# 无 LibreOffice 的机器页数检查会 FAIL，属环境缺失而非产物问题。
# 不达标 exit 4：先改 HTML → estimate_pages.py 估页达标 → 再重转，禁止带病继续后处理。
if [[ -n "$EXPECTED_PAGES" ]]; then
    GATE_N=""
    GATE_TOL=2
    if [[ "$EXPECTED_PAGES" =~ ^([0-9]+)[[:space:]]*-[[:space:]]*([0-9]+)$ ]]; then
        GATE_N=$(( (10#${BASH_REMATCH[1]} + 10#${BASH_REMATCH[2]}) / 2 ))
    elif [[ "$EXPECTED_PAGES" =~ ^([0-9]+)\+$ ]]; then
        GATE_N=$((10#${BASH_REMATCH[1]}))
        GATE_TOL=1
    elif [[ "$EXPECTED_PAGES" =~ ^([0-9]+)$ ]]; then
        GATE_N=$((10#${BASH_REMATCH[1]}))
    fi
    if [[ "$TOC_PLANNED" == true && -n "$GATE_N" && "$GATE_N" -ge 1 ]]; then
        GATE_N=$((GATE_N - 1))
    fi
    if [[ -n "$GATE_N" && "$GATE_N" -ge 1 ]]; then
        echo "[INFO] 页数闸门: 原始页数目标 = $GATE_N (接受 ±$GATE_TOL, toc-planned=$TOC_PLANNED)"
        if ! run_python "$SCRIPTS_DIR/check_word.py" "$OUTPUT" --expected-pages "$GATE_N" --pages-tolerance "$GATE_TOL"; then
            echo "[ERROR] 页数闸门未达标（距目标超容差 ±$GATE_TOL）：先改 HTML 重跑 estimate_pages.py 达标再重转，不要继续后处理（exit 4）"
            exit 4
        fi
        echo "[OK] 页数闸门已通过"
    fi
fi
