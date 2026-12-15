# Gestão de Certificados Digitais e-CNPJ

Sistema web que lê certificados A1 (`.pfx`/`.p12`), avisa automaticamente antes do vencimento e **bloqueia apenas as operações fiscais** (emitir NF-e, consultar serviços fiscais) quando o certificado vence ou não existe. As demais funções continuam liberadas.

## Como rodar (1 comando)

**Mac/Linux**
```bash
./run.sh
```
**Windows:** dê dois cliques em `run.bat`.

Depois abra **http://localhost:8000**.

O script cria o `.venv`, instala as dependências, gera os certificados de teste e sobe o servidor. Na primeira subida, o banco SQLite é criado e populado sozinho.

> Requer Python 3.9+ (recomendado 3.11+).

## O que já vem pronto

| Cliente | Cenário |
|---|---|
| Padaria Pão Dourado | Certificado válido (vence em 180 dias) |
| Auto Peças Rota Sul | Vencendo em 5 dias (alerta `D_7` já disparado) |
| Clínica Vida Plena | Vencido há 3 dias (operações fiscais bloqueadas) |
| Mercadinho Bom Preço | Sem certificado |

Certificados de teste ficam em `sample_certs/` (senha **`123456`**) e também podem ser baixados pela própria tela:

- `03_clinica_..._VALIDO_365d.pfx`: renove a Clínica e veja o desbloqueio na hora.
- `01_padaria_..._VENCIDO.pfx`: envie para a Padaria e veja o bloqueio.
- `99_cnpj_divergente_VALIDO.pfx`: upload recusado (o CNPJ não confere).

## Demonstração em 1 minuto
1. Clique em **Testar Emitir NF-e** na Clínica e veja o **HTTP 423** `CERTIFICATE_EXPIRED`.
2. Clique em **Relatório** na Clínica: a função básica continua liberada.
3. Clique em **Renovar Certificado** e envie `03_clinica_..._VALIDO_365d.pfx`. O status vira "Em dia".
4. Teste a NF-e de novo: agora ela é aprovada.
5. Clique em **Forçar Verificação Agora**: nenhum alerta é duplicado no mesmo dia.

## Regras
- **Status:** `VALID` (mais de 30 dias), `EXPIRING_SOON` (até 30 dias), `EXPIRED` (vencido) e `INVALID` (ainda não entrou em vigor).
- **Alertas:** marcos `D_30`, `D_15`, `D_7`, `D_3` e `D_1`, cada um enviado uma única vez por certificado. `EXPIRED` vira um lembrete diário, no máximo um por dia. O canal é e-mail simulado: o alerta fica gravado em `alerts_log` e aparece no log do servidor.
- **Job automático:** roda na subida e depois a cada `CHECK_INTERVAL_SECONDS` (padrão: 3600 s).
- **Bloqueio cirúrgico:** a dependência `require_valid_certificate("ACAO")` em `app/dependencies.py` protege apenas as rotas fiscais e grava cada liberação ou bloqueio em `audit_events`.
- **CNPJ:** é lido do SubjectAltName ICP-Brasil (OID `2.16.76.1.3.3`) ou do CN no formato `RAZÃO:CNPJ` e precisa bater com o cadastro do cliente.

## Endpoints principais
`GET /api/clients` · `POST /api/clients` · `POST /api/certificates/upload` · `POST /api/jobs/run-daily-check` · `GET /api/alerts` · `GET /api/audit` · `POST /api/operations/emit-invoice` · `POST /api/operations/consult-fiscal` · `POST /api/operations/basic-report`

Documentação interativa: **http://localhost:8000/docs**

## Testes
```bash
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pytest
```
Os testes cobrem a leitura de `.pfx`, a geração de alertas, a idempotência no mesmo dia, o bloqueio cirúrgico, o upload e renovação e o seed.

## Configuração (variáveis de ambiente, opcionais)
`CHECK_INTERVAL_SECONDS`, `ALERT_MILESTONES` (ex.: `30,15,7,3,1`), `EXPIRING_SOON_DAYS`, `DATABASE_URL`, `SAMPLE_CERT_PASSWORD`, `SCHEDULER_ENABLED`, `AUTO_SEED`.

Para recomeçar do zero, apague as pastas `data/` e `storage/`.

## Estrutura
```
app/
  main.py           API, lifespan (setup + seed + scheduler)
  models.py         clients, certificates, alerts_log, audit_events
  cert_utils.py     leitura e geração de .pfx, validação de CNPJ
  services.py       status, job de alertas, auditoria
  dependencies.py   require_valid_certificate (HTTP 423)
  seed.py / demo_data.py / sample_certs.py
  static/           index.html, style.css, app.js
generate_test_certs.py
run.sh / run.bat
tests/
```

> Os certificados gerados são **apenas para teste**: são assinados por uma AC de demonstração, não pela ICP-Brasil.
