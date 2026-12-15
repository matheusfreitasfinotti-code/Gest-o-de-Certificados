#!/usr/bin/env bash
# Sobe tudo com 1 comando: venv + dependências + certificados de teste + servidor.
set -e
cd "$(dirname "$0")"

PY=""
for candidate in python3.13 python3.12 python3.11 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  echo "Python 3 não encontrado. Instale o Python 3.11+ (https://www.python.org/downloads/)."
  exit 1
fi
"$PY" -c 'import sys; v=sys.version_info; print(f"Usando Python {v.major}.{v.minor}"); sys.exit(0 if v >= (3, 9) else 1)' \
  || { echo "É necessário Python 3.9+ (recomendado 3.11+)."; exit 1; }

if [ ! -d ".venv" ]; then
  echo ">> Criando ambiente virtual (.venv)..."
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo ">> Instalando dependências..."
python -m pip install --upgrade pip -q
python -m pip install -r requirements.txt -q

echo ">> Gerando certificados de teste..."
python generate_test_certs.py

echo ""
echo ">> Servidor em http://localhost:${PORT:-8000}  (Ctrl+C para parar)"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
