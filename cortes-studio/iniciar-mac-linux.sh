#!/usr/bin/env bash
# Cortes Studio - inicia no macOS / Linux
cd "$(dirname "$0")" || exit 1
PY=$(command -v python3.12 || command -v python3 || command -v python)
if [ -z "$PY" ]; then
  echo "Python 3 não encontrado. Instale o Python 3.12 em https://www.python.org/downloads/"
  exit 1
fi
if [ ! -f .venv/instalado.ok ]; then
  echo "===== Primeira vez: instalando o Cortes Studio. Pode levar alguns minutos. ====="
  [ -x .venv/bin/python ] || "$PY" -m venv .venv || exit 1
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r requirements.txt || { echo "Erro na instalação."; exit 1; }
  touch .venv/instalado.ok
fi
exec .venv/bin/python app.py
