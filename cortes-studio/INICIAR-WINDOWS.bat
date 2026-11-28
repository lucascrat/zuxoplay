@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Cortes Studio

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo.
  echo  Python nao encontrado. Instale o Python 3.12 e marque "Add python.exe to PATH".
  start https://www.python.org/downloads/release/python-3128/
  pause
  exit /b 1
)

if not exist ".venv\instalado.ok" (
  echo.
  echo  ===== Primeira vez: instalando o Cortes Studio. Pode levar alguns minutos. =====
  echo.
  if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv || goto erro
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro
  echo ok> ".venv\instalado.ok"
)

".venv\Scripts\python.exe" app.py
pause
exit /b 0

:erro
echo.
echo  Deu erro na instalacao. Veja a mensagem acima.
echo  Dica: use o Python 3.12 (versoes muito novas podem nao ter todos os pacotes).
pause
exit /b 1
