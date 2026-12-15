"""Gera certificados e-CNPJ A1 (.pfx/.p12) de TESTE em sample_certs/.

Uso:  python generate_test_certs.py           (gera os que estiverem faltando)
      python generate_test_certs.py --force   (regera todos)

Também é executado automaticamente pelo run.sh / run.bat e na subida do servidor.
"""
from __future__ import annotations

import sys

from app.config import settings
from app.sample_certs import generate_sample_certs, list_sample_certs


def main() -> None:
    force = "--force" in sys.argv
    created = generate_sample_certs(force=force)
    print(f"Pasta: {settings.sample_certs_dir}")
    print(f"Senha de todos os certificados: {settings.sample_password}")
    print(f"Arquivos novos gerados: {len(created)}")
    for item in list_sample_certs():
        print(f"  - {item['file']:<45} {item['use']}")


if __name__ == "__main__":
    main()
