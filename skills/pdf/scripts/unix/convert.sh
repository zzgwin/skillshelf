#!/bin/bash
# ============================================================
# HTML → PDF 转换脚本 (macOS / Linux)
#
# 用法:
#   ./convert.sh --input report.html --output report.pdf
#   # 覆盖同名旧产物前自动备份到 convert-backup/（每文件留 3 份）
#
# PDF 流水线：影响分析（告知级记录）→ 备份守护 → html2pdf.py 转换
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPTS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

# ===== 解析参数 =====
INPUT=""
OUTPUT=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --input)   INPUT="$2";  shift 2 ;;
        --output)  OUTPUT="$2"; shift 2 ;;
        *) echo "[ERROR] 未知参数: $1"; exit 1 ;;
    esac
done

if [[ -z "$INPUT" || -z "$OUTPUT" ]]; then
    echo "用法: $0 --input <html文件> --output <输出文件>"
    exit 1
fi

if [[ ! -f "$INPUT" ]]; then
    echo "[ERROR] 输入文件不存在: $INPUT"
    exit 1
fi

# ===== 环境检测与准备 =====
# 环境名与 html-generator 共用同一转换环境（venv 路径 ~/.html-convert-env），
# 已装过全量依赖的机器可直接复用，免重复安装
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
        # 检查并安装依赖（pymupdf 为 PDF 验收链所必需）
        if ! conda run -n "$env_name" python -c "import bs4, lxml, pymupdf" 2>/dev/null; then
            echo "[INFO] 首次运行，正在安装依赖..."
            conda run -n "$env_name" pip install -r "$SCRIPTS_DIR/requirements.txt" --quiet
        fi
        # pdf 渲染需 Playwright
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
    if [[ ! -f "$env_path/bin/activate" ]]; then
        echo "[INFO] 首次运行，正在创建 venv 并安装依赖（约1分钟）..."
        python3 -m venv "$env_path"
        source "$env_path/bin/activate"
        pip install -r "$SCRIPTS_DIR/requirements.txt" --quiet
        echo "[INFO] 正在安装 Playwright（含 Chromium 内核，约100MB）..."
        pip install playwright --quiet
        playwright install chromium 2>/dev/null || true
        echo "[INFO] 环境准备完成"
    else
        source "$env_path/bin/activate"
        # 已有 venv：探测依赖是否齐全，缺则补装
        if ! python -c "import bs4, lxml, pymupdf" 2>/dev/null; then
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
    if [[ -n "$CONDA_RUN_PREFIX" ]]; then
        $CONDA_RUN_PREFIX python "$script" "$@"
    else
        python "$script" "$@"
    fi
}

# ===== 覆盖前守护：备份 =====
# 覆盖同名旧产物前无条件备份到「输出目录/convert-backup/」（{原名}.{时间戳}.pdf），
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
    # 前缀+后缀双向锚定，避免「我的报告.pdf」误匹配「报告.pdf」的备份）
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

# ===== 转换前影响分析（PDF 专用：纯告知级，记录已知限制，不弹确认） =====
echo "[INFO] 正在分析 PDF 转换影响..."

# 注意：impact_analyzer 退出码 1 是"存在已知限制"的正常业务态（main 尾部
# sys.exit(1 if need_remind else 0)），不能当运行失败误报
if [[ -n "${CONDA_RUN_PREFIX:-}" ]]; then
    JSON_RESULT=$($CONDA_RUN_PREFIX python "$SCRIPTS_DIR/impact_analyzer.py" "$INPUT" --json 2>/dev/null) || true
else
    JSON_RESULT=$(python "$SCRIPTS_DIR/impact_analyzer.py" "$INPUT" --json 2>/dev/null) || true
fi

# 展示已知限制清单（告知级，供交付说明引用）
if [[ -n "$JSON_RESULT" ]] && echo "$JSON_RESULT" | grep -q '"need_remind": true'; then
    echo "[INFO] PDF 已知限制（告知级，交付说明中列出）:"
    echo "$JSON_RESULT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    for item in d.get('items', []):
        print('  - ' + item)
except Exception:
    pass
" || true
fi

# ===== 覆盖前守护：备份（PDF 无元数据可验章，仅备份兜底） =====
if [[ -f "$OUTPUT" ]]; then
    backup_output "$OUTPUT"
fi

# ===== 执行转换 =====
echo "[INFO] 正在转换: $INPUT → $OUTPUT (pdf)"
run_python "$SCRIPTS_DIR/html2pdf.py" "$INPUT" "$OUTPUT"

echo "[OK] 转换完成: $OUTPUT"
