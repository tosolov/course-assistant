#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[错误] 未检测到 python3，请先安装 Python 3.10+。"
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "正在创建虚拟环境 .venv ..."
  python3 -m venv .venv
fi

echo "正在安装依赖 (requirements.txt)..."
if ! .venv/bin/python -m pip install -r requirements.txt; then
  echo "默认源安装失败，尝试使用清华镜像源重试..."
  .venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
fi

echo "[完成] 安装成功！接下来可以运行 ./run.sh 启动应用。"
