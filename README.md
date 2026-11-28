# Smart Balance Backend

Backend da aplicacao Smart Balance, desenvolvido como projeto academico da UNISANTA.

Esta API foi criada com FastAPI e PostgreSQL para gerenciar funcionalidades relacionadas a usuarios, alimentos, nutrientes, refeicoes e busca/reconhecimento de alimentos. A aplicacao tambem serve imagens estaticas pela rota `/images`.

## Tecnologias

- Python
- FastAPI
- SQLAlchemy
- PostgreSQL
- Docker
- Docker Compose
- GitHub Actions
- Docker Hub

## Estrutura Principal

```text
.
|-- .github/workflows/deploy.yml
|-- application/
|-- images/
|-- scripts/
|-- shared/
|-- SiglIp/
|-- compose.yml
|-- compose.dev.yml
|-- Dockerfile
|-- main.py
|-- run_local.sh
|-- requirements.txt
|-- smart-balance.sql
`-- .env.example
```

## Database Diagram

[dbdiagram.io](https://dbdiagram.io/d/TCC-69d6f447808962968450ace7)

![Database Diagram Imagem](./docs/TCC.png)

<details>
<summary>Diagram dbdiagram lang</summary>

```SQL
Table Nutricionist {
  id          int       [pk, increment]
  password    varchar   [not null]
  email       varchar   [not null]
  phone       varchar   [not null]
  created_at  datetime  [not null]
}

Table User {
  id               int       [pk, increment]
  password         varchar   [not null]
  email            varchar   [not null]
  birthdate        datetime  [not null]
  weight_kg        float     [not null]
  height_m         float     [not null]
  sex              varchar   [not null]
  created_at       datetime  [not null]
  is_active        boolean   [not null]
  nutricionist_id  int       [ref: > Nutricionist.id, null]
}

Table Meal {
  id                int       [pk, increment]
  name              varchar   [not null]
  calories          float     [not null]
  weight_g          float     [not null]
  consumed_at_date  datetime  [not null]
  consumed_at_time  datetime  [not null]
  user_id           int       [not null, ref: > User.id]
}

Table Food {
  id           int     [pk, increment]
  name         varchar [not null]
  category_id  int     [ref: > Category.id, null]
  brand_id     int     [ref: > Brand.id, null]
}

Table Brand {
  id    int     [pk, increment]
  name  varchar [not null]
}

Table Category {
  id    int     [pk, increment]
  name  varchar [not null]
}

Table Nutrient {
  id                int     [pk, increment]
  name              varchar [not null]
  unit              varchar [not null]
  calories_per_unit float   [null, default: 0.0]
}

Table Allergen {
  id    int     [pk, increment]
  name  varchar [not null]
}

// Many-to-Many: User <-> Allergen
Table User_Allergen {
  user_id     int [not null, ref: > User.id]
  allergen_id int [not null, ref: > Allergen.id]

  indexes {
    (user_id, allergen_id) [pk]
  }
}

// Many-to-Many: Meal <-> Food
Table Meal_Food {
  meal_id int [not null, ref: > Meal.id]
  food_id int [not null, ref: > Food.id]

  indexes {
    (meal_id, food_id) [pk]
  }
}

// Many-to-Many: Food <-> Nutrient (com campo extra)
Table Food_Nutrient {
  food_id     int   [not null, ref: > Food.id]
  nutrient_id int   [not null, ref: > Nutrient.id]
  amount      float [not null]

  indexes {
    (food_id, nutrient_id) [pk]
  }
}

// Many-to-Many: Allergen <-> Food
Table Allergen_Food {
  food_id     int [not null, ref: > Food.id]
  allergen_id int [not null, ref: > Allergen.id]

  indexes {
    (food_id, allergen_id) [pk]
  }
}
```

</details>

## Variaveis de Ambiente

Crie um arquivo `.env` na raiz do projeto, ao lado do `compose.yml`.

Exemplo:

```env
POSTGRES_DB=Smart-Balance
POSTGRES_USER=postgres
POSTGRES_PASSWORD=change-this-password
POSTGRES_HOST=db
POSTGRES_PORT=5432
BASE_URL=http://localhost:8000

# Reconhecimento de alimentos (opcionais; padroes abaixo) - veja a secao 12
RECOGNITION_NEG_MAX=0.50
RECOGNITION_FOOD_MIN=0.35
RECOGNITION_MIN_MARGIN=0.10
RECOGNITION_MIN_AUTO_CONFIDENCE=0.70
```

Essas variaveis sao usadas pelo Docker Compose para criar o banco PostgreSQL e montar a URL de conexao da API:

```text
postgresql://POSTGRES_USER:POSTGRES_PASSWORD@db:5432/POSTGRES_DB
```

Em outra maquina, o `.env` nao precisa ser identico, mas precisa ter as mesmas variaveis. A senha pode mudar, desde que seja a senha usada pelo PostgreSQL daquele ambiente.

## Rodando com Docker Compose

Na pasta raiz do projeto:

```powershell
docker compose up -d
```

Isso sobe dois containers:

- `sb-backend`: API FastAPI publicada na porta `8000`
- `sb-postgres`: banco PostgreSQL usado pela API

Para testar:

```powershell
curl http://localhost:8000/health
```

Resposta esperada:

```json
{
  "status": "healthy",
  "database": "available"
}
```

Tambem e possivel abrir a documentacao da API em:

```text
http://localhost:8000/docs
```

## Publicando a Imagem no Docker Hub

O workflow em `.github/workflows/deploy.yml` publica a imagem:

```text
linkado36778/sb-backend:latest
```

Ele roda automaticamente quando houver push na branch `untested` ou em tags no formato `v*.*.*`.

Antes de usar o workflow, configure estes secrets no GitHub:

```text
DOCKERHUB_USERNAME
DOCKERHUB_TOKEN
```

`DOCKERHUB_USERNAME` deve ser apenas o nome de usuario do Docker Hub.

`DOCKERHUB_TOKEN` deve ser um Access Token do Docker Hub com permissao de escrita. Nao use a senha da conta.

Para disparar a publicacao:

```powershell
git add .
git commit -m "Configure Docker Hub deployment"
git push origin main
```

Depois que o GitHub Actions terminar, a imagem ficara disponivel no Docker Hub.

## Rodando a Imagem em Outra Maquina

Na outra maquina, a pessoa precisa ter o Docker Desktop instalado e rodando.

Ela nao precisa do codigo inteiro para executar a API. O minimo necessario e:

```text
compose.yml
.env
smart-balance.sql
```

Se quiser manter simples, copie o projeto inteiro.

Crie uma pasta para o deploy, por exemplo:

```text
SmartBalanceDeploy
```

Coloque dentro dela os arquivos:

```text
compose.yml
.env
smart-balance.sql
```

O arquivo `.env` pode ser assim:

```env
POSTGRES_DB=Smart-Balance
POSTGRES_USER=postgres
POSTGRES_PASSWORD=change-this-password
POSTGRES_HOST=db
POSTGRES_PORT=5432
BASE_URL=http://localhost:8000
```

Dentro da pasta onde esta o `compose.yml`, baixe a imagem publicada no Docker Hub:

```powershell
docker compose pull
```

Esse comando baixa a imagem:

```text
linkado36778/sb-backend:latest
```

Suba apenas o banco:

```powershell
docker compose up -d db
```

Copie o dump SQL para dentro do container do Postgres:

```powershell
docker cp smart-balance.sql sb-postgres:/tmp/smart-balance.sql
```

Restaure os dados:

```powershell
docker exec -it sb-postgres psql -U postgres -d Smart-Balance -f /tmp/smart-balance.sql
```

Suba a API:

```powershell
docker compose up -d
```

Teste:

```powershell
curl http://localhost:8000/health
```

Resumo do fluxo:

```powershell
docker compose pull
docker compose up -d db
docker cp smart-balance.sql sb-postgres:/tmp/smart-balance.sql
docker exec -it sb-postgres psql -U postgres -d Smart-Balance -f /tmp/smart-balance.sql
docker compose up -d
curl http://localhost:8000/health
```

## Backup do Banco

O banco do Compose fica em um volume Docker chamado:

```text
app_sb-postgres-data
```

Para transportar os dados para outra maquina, use dump SQL em vez de copiar o volume diretamente.

### Backup do PostgreSQL do Docker Compose

Use este comando quando os dados ja estiverem no banco `sb-postgres` do Docker Compose:

```powershell
.\scripts\backup-db.ps1
```

Linux/Mac:

```bash
sh scripts/backup-db.sh
```

O arquivo gerado sera:

```text
backups/smart-balance.sql
```

### Backup de um PostgreSQL Local Instalado na Maquina

Use este comando quando os dados ainda estiverem em um PostgreSQL instalado localmente no Windows, fora do Docker:

```powershell
.\scripts\backup-local-postgres.ps1
```

Esse script usa a imagem `postgres:18-alpine` apenas como cliente para executar `pg_dump`, entao nao e necessario instalar `pg_dump` no Windows.

Ele vai pedir a senha do usuario `postgres`.

## Restaurando o Banco em Outra Maquina

Coloque o arquivo:

```text
backups/smart-balance.sql
```

na pasta do projeto da outra maquina.

Depois rode:

```powershell
docker compose up -d db
.\scripts\restore-db.ps1
docker compose up -d
```

Linux/Mac:

```bash
docker compose up -d db
sh scripts/restore-db.sh
docker compose up -d
```

Por fim, teste:

```powershell
curl http://localhost:8000/health
```

## Ambiente de Desenvolvimento Local (Linux)

Esta secao descreve como rodar a API diretamente na maquina (sem o container da API),
com o PostgreSQL isolado em Docker. Comandos testados em Linux (bash).

### 1. Versao do Python

- Python **3.13** (mesma versao usada no `Dockerfile`, `python:3.13-slim`).
- Python 3.14 tambem funciona, porem os wheels das bibliotecas podem nao estar disponiveis.

```bash
python3 --version
# ou instale com uv:
uv python install 3.13
```

### 2. Ambiente virtual

Na raiz do projeto:

```bash
# com uv (recomendado - rapido e resolve torch CPU automaticamente)
uv venv --python 3.13 .venv

# ou com venv padrao
python3.13 -m venv .venv
```

### 3. Instalacao das dependencias

```bash
# com uv: instala o PyTorch somente-CPU (sem CUDA, ~10x menor)
UV_TORCH_BACKEND=cpu uv pip install --python .venv/bin/python -r requirements.txt

# ou com pip
.venv/bin/pip install -r requirements.txt
```

Observacoes sobre as dependencias:

- `psycopg2-binary` e usado no lugar de `psycopg2` (mesmo modulo `psycopg2` para o
  SQLAlchemy), para nao exigir `libpq-dev`/`pg_config` na maquina de desenvolvimento.
- O `torch` instalado e o build `+cpu`: `torch.cuda.is_available()` retorna `False`
  e a inferencia roda em CPU. Nao e necessario ter GPU ou CUDA.
- `UV_TORCH_BACKEND=cpu` tambem afeta `torchvision`/`torchaudio`, mantendo o conjunto coerente.

### 4. Arquivo `.env`

```bash
cp .env.example .env
```

Ajuste pelo menos `POSTGRES_PASSWORD`. Exemplo de `.env` local:

```env
APP_ENV=development
POSTGRES_DB=Smart-Balance
POSTGRES_USER=postgres
POSTGRES_PASSWORD=sua-senha-local
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
BASE_URL=http://localhost:8000
SIGLIP_MODEL_NAME=google/siglip-base-patch16-224
HF_HOME=/home/<usuario>/.cache/huggingface
TORCH_NUM_THREADS=4
```

Atencao: o `shared/database.py` monta a URL de conexao a partir das variaveis
`POSTGRES_*` (uma `SQLALCHEMY_DATABASE_URL` no `.env` e ignorada).

Para a balanca/firmware na rede local, aponte `BASE_URL` para o IP da maquina
(ex.: `http://192.168.0.13:8000`).

### 5. PostgreSQL local (Docker)

O `compose.dev.yml` sobe somente o banco, com volume e credenciais proprias,
isolado do banco de producao:

```bash
docker compose -f compose.dev.yml up -d
```

Restaure o dump (estrutura + catalogo de alimentos/nutrientes):

```bash
docker exec -i sb-postgres-dev psql -U postgres -d Smart-Balance < smart-balance.sql
```

Verifique:

```bash
docker exec -i sb-postgres-dev psql -U postgres -d Smart-Balance \
  -c 'SELECT count(*) FROM "Food";'
```

Para derrubar o banco (mantendo os dados):

```bash
docker compose -f compose.dev.yml down
```

Para recriar do zero (apaga os dados do banco LOCAL):

```bash
docker compose -f compose.dev.yml down -v
```

### 6. Modelo de reconhecimento de alimentos (SigLIP)

Nao existe um "SigLIP Runtime" como biblioteca separada, nem modelos ONNX neste
projeto. A inferencia usa o modelo **SigLIP** `google/siglip-base-patch16-224`
via **HuggingFace Transformers**, com **dependencia de PyTorch em runtime**
(`SiglIp/test_01_Siglip.py`):

- `transformers.AutoProcessor` / `transformers.AutoModel` carregam o modelo;
- `torch` executa a inferencia (pre-processamento via PIL/processor, pos-processamento
  com `softmax` + `topk` sobre os 25 rotulos definidos no proprio modulo);
- o PyTorch instalado e o build `+cpu`: `torch.cuda.is_available()` retorna `False`
  e a inferencia roda em **CPU**, sem exigir CUDA ou GPU.

- Os pesos (~780 MB) sao baixados automaticamente do HuggingFace Hub na primeira
  requisicao de reconhecimento e ficam no cache: `$HF_HOME/hub/models--google--siglip-base-patch16-224`.
- Para usar uma copia local, baixe o modelo e aponte `SIGLIP_MODEL_NAME` para a
  pasta absoluta (ou para o identificador do Hub).
- Download manual (opcional):

```bash
.venv/bin/python -c "from huggingface_hub import snapshot_download; print(snapshot_download('google/siglip-base-patch16-224'))"
```

- `TORCH_NUM_THREADS` controla as threads de inferencia (opcional).

### 7. Iniciando a FastAPI

```bash
./run_local.sh
```

O script exporta as variaveis do `.env`, avisa se o banco estiver fora do ar e roda:

```bash
.venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

Para encerrar: `Ctrl+C` (e `docker compose -f compose.dev.yml down` para o banco).

Para deixar a API rodando em background (sobrevive ao fechamento do terminal):

```bash
set -a; . ./.env; set +a
setsid nohup .venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload \
  > /tmp/sb_api.log 2>&1 < /dev/null &
# encerrar: pkill -f "uvicorn main:app"
```

### 8. Enderecos

- API: `http://localhost:8000` (rede local: `http://<IP-da-maquina>:8000`)
- Swagger (Scalar): `http://localhost:8000/docs`
- OpenAPI JSON: `http://localhost:8000/openapi.json`
- Health check: `http://localhost:8000/health`

### 9. Testando os endpoints

```bash
# usuarios
curl http://localhost:8000/user/2

# alimentos (catalogo + nutrientes)
curl "http://localhost:8000/foods?user_id=2"

# reconhecimento de alimentos (primeira imagem)
curl -X POST "http://localhost:8000/food-recognition/image?user_id=2" \
  -F "file=@images/alimentos/arroz-tipo-1-cozido.jpg;type=image/jpeg"

# reconhecimento com peso (nutrientes ajustados)
curl -X POST "http://localhost:8000/food-recognition/image/weight?user_id=2&weight=150" \
  -F "file=@images/alimentos/feijao-preto-cozido.jpg;type=image/jpeg"

# refeicao
curl -X POST http://localhost:8000/meals \
  -H "Content-Type: application/json" \
  -d '{"name":"Almoco","user_id":2,"consumed_at":"2026-11-20T12:30:00","calories":0,"weight_g":350,"list_foods_ids":[1,2],"saved_meal":true}'
```

As imagens em `images/alimentos/` sao os arquivos de teste reais do projeto
(25 alimentos, correspondentes aos rotulos do modelo).

`consumed_at` em `POST /meals` e `PATCH /meals` aceita data-hora ISO 8601
(ex.: `2026-11-20T12:30:00`) ou apenas `HH:MM` (ex.: `12:30`, gravado com a
data 1900-01-01, conforme o validador existente).

O fluxo de reconhecimento guarda a ultima imagem de cada usuario em memoria:
a primeira chamada classifica a imagem inteira (`"first_image": true`) e as
seguintes comparam com a anterior e classificam apenas a regiao alterada
(`"changed": true`, com `bbox`). Para reiniciar o fluxo, basta reiniciar a API.

Os arquivos em `test/` sao scripts diagnosticos antigos (com caminhos e
credenciais fixas) e nao fazem parte da suite automatizada (veja a secao 11).

Para evitar o aviso de rate limit do HuggingFace no primeiro download do
modelo, exporte um token (opcional): `export HF_TOKEN=<seu-token>`.

### 10. Compatibilidade com o firmware (rede local)

- Os endpoints sao HTTP direto (JSON + `multipart/form-data`); o firmware em C/C++
  nao precisa de CORS.
- Nao ha middleware de CORS configurado na API. Ele so seria necessario para
  clientes web (browser) consumirem a API de outra origem.
- Para o firmware acessar a API, use `http://<IP-da-maquina>:8000` em `BASE_URL`
  e verifique se a porta 8000 esta liberada no firewall local.

### 11. Testes automatizados

A suite fica em `tests/` (pytest + `TestClient` do FastAPI). Ela usa um banco
**isolado** `Smart-Balance-test` no mesmo PostgreSQL do `.env` (criado
automaticamente; o nome precisa terminar em `test`), recriado do zero a cada
execucao e semeado apenas com os dados de referencia do `smart-balance.sql`
(alimentos, nutrientes, alergenos). O banco de desenvolvimento nao e tocado.

```bash
uv pip install --python .venv/bin/python -r requirements-dev.txt   # instala o pytest
docker compose -f compose.dev.yml up -d                            # PostgreSQL local
.venv/bin/python -m pytest                                         # suite completa (inclui SigLIP real)
.venv/bin/python -m pytest -m "not siglip"                         # sem o modelo (rapido)
.venv/bin/python tests/perf_endpoints.py --reps 20                 # tempos por endpoint
```

Os testes SigLIP usam o modelo do cache local (`HF_HUB_OFFLINE=1`) e sao
pulados automaticamente se ele nao estiver baixado. Outro nome de banco pode
ser usado com `TEST_POSTGRES_DB=<nome>_test`. O resultado da ultima auditoria
esta em `RELATORIO_AUDITORIA_ENDPOINTS.md`.

### 12. Reconhecimento: imagens sem alimento e selecao manual

Os dois endpoints de reconhecimento (`POST /food-recognition/image` e
`POST /food-recognition/image/weight`) usam a mesma decisao, centralizada em
`SiglIp/test_01_Siglip.py::_decide_recognition`. No fluxo de regiao alterada
(segunda imagem em diante), a decisao e tomada sobre o **recorte** enviado ao
modelo, e nao sobre a imagem inteira: um recorte so com a mao, o fundo ou um
objeto e rejeitado mesmo que outra parte da foto tenha alimento.

**Deteccao de imagens sem alimento.** Alem dos prompts dos alimentos
(`Food.model_label`), o mesmo modelo SigLIP pontua uma lista fixa de prompts
negativos (`NEGATIVE_PROMPTS`: objeto que nao e alimento, prato/tigela vazios,
mesa ou superficie vazia, teclado, aparelho eletronico, mao sem alimento,
utensilios vazios, balanca vazia, ambiente, paisagem, embalagem, papel, imagem
borrada). Os embeddings ficam no mesmo cache de texto (`_text_embedding_cache`)
e sao calculados uma unica vez, nao a cada requisicao. Uma unica passada gera
duas metricas separadas:

| Metrica | Calculo | Uso |
|---|---|---|
| Probabilidade de dominio | softmax **conjunto** (alimentos + negativos) | decide se ha alimento na imagem (`domain`) |
| Confianca de reconhecimento | softmax **so dos alimentos** (mesmo valor de antes) | campo `confidence` e limite de 70% |

Ordem da decisao (a primeira regra que se aplica vence):

1. prompt negativo mais provavel >= `RECOGNITION_NEG_MAX`: **rejeitada** (`not_food`)
2. soma das probabilidades dos alimentos < `RECOGNITION_FOOD_MIN`: **rejeitada** (`low_food_score`)
3. usuario com `require_manual_food_selection = true`: selecao manual (`user_preference`)
4. `confidence` < `RECOGNITION_MIN_AUTO_CONFIDENCE`: selecao manual (`low_confidence`)
5. diferenca entre os dois melhores alimentos < `RECOGNITION_MIN_MARGIN`: selecao manual (`ambiguous`)
6. nenhuma das anteriores: reconhecimento automatico

**Rejeicao e selecao manual sao coisas diferentes.** A rejeicao significa que
nao ha alimento na imagem: nao ha alimento reconhecido nem candidatos, e ela
vale mesmo para o usuario com selecao manual obrigatoria. A selecao manual
significa que ha alimento, mas o usuario precisa confirma-lo entre ate 5
candidatos. Detalhes:

- Com um unico candidato nao existe segundo colocado: `margin` fica `null` e a
  regra 5 nao se aplica.
- Com os padroes, uma confianca >= 0.70 implica margem >= 0.40, entao a regra
  de margem so muda a decisao quando a confianca ja e baixa (ou se
  `RECOGNITION_MIN_MARGIN` for elevada).
- A comparacao com 0.70 e feita em float32, como no firmware: 0.70 exato e
  automatico nos dois lados.
- Imagens de alimentos **fora do catalogo** (ex.: lamen em tigela) podem ser
  rejeitadas, pois nenhum prompt positivo as descreve.

**Variaveis de ambiente** (`.env.example`; lidas e validadas uma vez no
startup; valor invalido impede a API de iniciar; vazio usa o padrao):

| Variavel | Padrao | Faixa | Efeito de aumentar |
|---|---:|---|---|
| `RECOGNITION_NEG_MAX` | 0.50 | (0, 1] | rejeita menos por prompt negativo dominante |
| `RECOGNITION_FOOD_MIN` | 0.35 | [0, 1) | rejeita mais imagens com pouca evidencia de alimento |
| `RECOGNITION_MIN_MARGIN` | 0.10 | [0, 1) | mais resultados considerados ambiguos |
| `RECOGNITION_MIN_AUTO_CONFIDENCE` | 0.70 | [0, 1] | mais selecoes manuais |

Os valores sao pontos de partida ajustaveis, nao garantias de acuracia.
Foram conferidos com as fotos do projeto: alimentos do catalogo com soma dos
alimentos >= 0.95; papeis de parede, superficies e ruido com <= 0.01. Ainda
precisam ser validados com fotos reais da camera da balanca. O bloco `domain`
da resposta traz os valores calculados, para ajudar no ajuste.

**Configuracao do usuario.** Fica na coluna `"User".require_manual_food_selection`
(`BOOLEAN NOT NULL DEFAULT FALSE`). Ela e criada no startup por
`ensure_user_settings_schema` e documentada em
`migrations/2026-11-28_user_manual_food_selection.sql`.

```bash
curl http://localhost:8000/user/2/settings
# {"message":"User settings getted successfully","success":true,"data":{"require_manual_food_selection":false}}

curl -X PATCH http://localhost:8000/user/2/settings \
  -H "Content-Type: application/json" -d '{"require_manual_food_selection": true}'
# {"message":"User settings updated successfully","success":true,"data":{"require_manual_food_selection":true}}
```

O `PATCH` aceita somente esse campo, com booleano JSON. Outros campos, `"true"`,
`1` ou `null` retornam 422. Um usuario inexistente retorna 404.

**Respostas** (valores reais do SigLIP, listas encurtadas). O contrato antigo
foi preservado: `items[].recognized_food` (externo) contem `confidence`,
`predictions` e o alimento em `.recognized_food` (interno: `food_id`,
`food_name`, `nutrients[]`). Os campos novos sao `is_food`, `rejection_reason`,
`manual_selection_required`, `manual_selection_reasons`, `candidates` e `domain`.

Selecao manual (confianca 0.479 e margem 0.095), com `weight=200`:

```json
{"changed": false, "first_image": true, "items": [{"bbox": null, "recognized_food": {
  "model": "SigLIP", "language": "EN/PT-BR",
  "recognized_food": {"message": "Food found in the database.", "source": "food", "food_id": 24,
    "food_name": "Fígado de frango, grelhado", "category_id": 3, "brand_id": null,
    "nutrients": [{"nutrient_id": 10, "name": "Proteinas", "amount": 57.4, "unit": "g"}]},
  "confidence": 0.4792,
  "predictions": [{"label": "Fígado de frango, grelhado", "model_label": "an image of grilled chicken liver",
    "source": "food", "food_id": 24, "confidence": 0.4792}],
  "is_food": true, "rejection_reason": null,
  "manual_selection_required": true, "manual_selection_reasons": ["low_confidence", "ambiguous"],
  "candidates": [
    {"food_id": 24, "food_name": "Fígado de frango, grelhado", "source": "food", "category_id": 3,
     "brand_id": null, "confidence": 0.4792, "nutrients": [{"nutrient_id": 10, "name": "Proteinas", "amount": 57.4, "unit": "g"}]},
    {"food_id": 22, "food_name": "Coração de frango, grelhado", "source": "food", "category_id": 3,
     "brand_id": null, "confidence": 0.3842, "nutrients": [{"nutrient_id": 10, "name": "Proteinas", "amount": 44.8, "unit": "g"}]}],
  "domain": {"food_probability": 0.9999, "non_food_probability": 0.0001,
    "top_negative_prompt": "an image of a table with no food", "top_negative_probability": 0.00005,
    "margin": 0.095, "is_ambiguous": true,
    "thresholds": {"neg_max": 0.5, "food_min": 0.35, "min_margin": 0.1, "min_auto_confidence": 0.7}}}}]}
```

O reconhecimento automatico tem o mesmo formato, com
`"manual_selection_required": false` e `"manual_selection_reasons": []`.
`candidates` continua presente (ate 5). Sem `weight`, nem o alimento nem os
candidatos trazem `nutrients`, como antes.

Imagem rejeitada (superficie cinza):

```json
{"changed": false, "first_image": true, "items": [{"bbox": null, "recognized_food": {
  "model": "SigLIP", "language": "EN/PT-BR",
  "recognized_food": null, "confidence": 0.0002, "predictions": [],
  "is_food": false, "rejection_reason": "not_food",
  "manual_selection_required": false, "manual_selection_reasons": [], "candidates": [],
  "domain": {"food_probability": 0.0002, "non_food_probability": 0.9998,
    "top_negative_prompt": "an image of an empty surface", "top_negative_probability": 0.9492,
    "margin": null, "is_ambiguous": false,
    "thresholds": {"neg_max": 0.5, "food_min": 0.35, "min_margin": 0.1, "min_auto_confidence": 0.7}}}}]}
```

Na rejeicao, `confidence` e a probabilidade de dominio de alimento
(`food_probability`), pois nao ha alimento cuja confianca relativa pudesse ser
informada. Nenhum `food_id`, `food_name`, nutriente ou candidato e retornado.

**Limitacao de compatibilidade com o firmware atual.** Quando uma imagem nao
contem alimento, o backend retorna HTTP 200 com o `recognized_food` interno
nulo. O firmware atual nao tem tratamento especifico para esse caso e exibe a
mensagem generica `JSON invalido ou sem alimento`. Melhorar essa mensagem
depende de uma futura alteracao no firmware. Para os casos com alimento, o
firmware ja interpreta `manual_selection_required` (que tem prioridade sobre o
limite de 70% local) e `candidates` (ate 5).

## Observacoes Importantes

- Nao publique o arquivo `.env` no Git.
- Troque `POSTGRES_PASSWORD=change-this-password` antes de usar em ambiente real.
- Se voce mudar `POSTGRES_PASSWORD` depois que o volume Docker ja foi criado, a senha do banco existente nao muda automaticamente.
- Para recriar o banco do zero, remova o volume Docker correspondente. Isso apaga os dados.
- Use `/health` para testar API e banco juntos.
