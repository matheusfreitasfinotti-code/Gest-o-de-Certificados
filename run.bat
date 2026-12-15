@echo off
REM Sobe tudo com 1 clique: venv + dependencias + certificados de teste + servidor.
setlocal
cd /d "%~dp0"

set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY (
  where python >nul 2>nul && set PY=python
)
if not defined PY (
  echo Python 3 nao encontrado. Instale o Python 3.11+ em https://www.python.org/downloads/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo ^>^> Criando ambiente virtual .venv...
  %PY% -m venv .venv || goto :erro
)

echo ^>^> Instalando dependencias...
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q || goto :erro

echo ^>^> Gerando certificados de teste...
".venv\Scripts\python.exe" generate_test_certs.py || goto :erro

echo.
echo ^>^> Servidor em http://localhost:8000  (Ctrl+C para parar)
start "" http://localhost:8000
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 0.0.0.0 --port 8000
goto :eof

:erro
echo Ocorreu um erro. Veja as mensagens acima.
pause
exit /b 1
