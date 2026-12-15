#!/usr/bin/env sh
# skillshelf - 一键安装技能到本机
# 用法：./install.sh ~/.claude/skills        （安装全部）
#       ./install.sh ~/.claude/skills pdf xlsx （只装指定技能）
set -e
DEST="$1"; shift || true
if [ -z "$DEST" ]; then echo "用法: ./install.sh <目标目录> [技能名...]"; exit 1; fi
SRC="$(cd "$(dirname "$0")" && pwd)/skills"
mkdir -p "$DEST"
for d in "$SRC"/*/; do
  name="$(basename "$d")"
  if [ "$#" -gt 0 ]; then
    case " $* " in *" $name "*) ;; *) continue ;; esac
  fi
  cp -R "$d" "$DEST/$name"
  echo "已安装：$name"
done
echo "完成 -> $DEST"
