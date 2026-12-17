# AI Bug Triage Service

Інтелектуальна система автоматизованого виявлення, векторної дедуплікації, LLM-класифікації та маршрутизації програмних помилок на основі інтеграції **Sentry**, **PostgreSQL 16 + pgvector**, **OpenAI API** (`text-embedding-3-small`, `gpt-4o-mini` зі Structured Outputs), **Asana** та **Calamari**.

Проєкт реалізує архітектуру та математичні моделі магістерської кваліфікаційної роботи (ТНТУ ім. Івана Пулюя, кафедра програмної інженерії, 2026).

## Архітектура

```mermaid
flowchart LR
    Sentry["Sentry (Webhook + REST API)"] -->|POST /api/v1/webhooks/sentry| GW["FastAPI Webhook Gateway\nHMAC-SHA256 + PII Masking\nBackgroundTasks (200 OK < 1s)"]
    GW --> Pipe["TriagePipeline (Python 3.12)"]
    Pipe -->|1. S_hybrid >= 0.88| PG[("PostgreSQL 16 + pgvector\nincidents | task_mappings | routing_rules")]
    Pipe -->|2. Embeddings + gpt-4o-mini| OAI["OpenAI API\n(Structured Outputs)"]
    Pipe -->|3. Перевірка відпусток| Cal["Calamari REST API"]
    Pipe -->|4. Створення задачі / HITL / коментар| Asana["Asana REST API"]
    Asana -->|POST /api/v1/webhooks/asana| GW
    GW -->|PUT /issues/{id}/ resolved| Sentry
```

## Математична модель (розділ 2.2)

- **Гібридна подібність для дедуплікації (2.2):**
  $$S_{\text{hybrid}}(e_{\text{new}}, e_i) = \alpha \cdot S_{\text{cos}}(e_{\text{new}}, e_i) + (1 - \alpha) \cdot \frac{|F(e_{\text{new}}) \cap F(e_i)|}{|F(e_{\text{new}}) \cup F(e_i)|}$$
  де $\alpha = 0.70$, поріг дедуплікації $\theta = 0.88$.
- **Інтегральний пріоритет (2.3):**
  $$P(e) = w_1 \cdot s_{\text{llm}}(e) + w_2 \cdot \min\left(1, \frac{\log_{10}(1 + n_{\text{users}})}{3}\right) + w_3 \cdot I_{\text{prod}}(e)$$
  де $w_1 = 0.50$, $w_2 = 0.30$, $w_3 = 0.20$.
- **Поріг впевненості Confidence Gate / HITL (2.4):**
  $$C(e) = \beta \cdot c_{\text{model}}(e) + (1 - \beta) \cdot a_{\text{owner}}(e)$$
  де $\beta = 0.65$, $a_{\text{owner}} \in \{0, 0.5, 1\}$. Якщо $C(e) < \tau$ (за замовчуванням $0.80$), задача в Asana створюється з префіксом `[HITL: Перевірити]` і призначається на Team Lead.

## Структура репозиторію

- `app/main.py` — точка входу FastAPI та автодокументація Swagger UI (`/docs`).
- `app/config.py` — типізована конфігурація через Pydantic Settings (`.env`).
- `app/logging_config.py` — структурне JSON-логування подій (NFR4).
- `app/api/routes.py` — ендпоінти вебхуків Sentry/Asana, інцидентів, правил маршрутизації та `/health`.
- `app/db/models.py` та `sql/init.sql` — 3-таблична схема PostgreSQL + `pgvector` (`incidents`, `task_mappings`, `routing_rules`).
- `app/services/math_models.py` — реалізація формул (2.1)–(2.5).
- `app/services/webhook_gateway.py` — перевірка HMAC-SHA256, маскування PII/секретів, нормалізація стек-трейсів та XML-ізоляція (OWASP LLM01/LLM02).
- `app/services/deduplicator.py` — векторний пошук у `pgvector` та обчислення $S_{\text{hybrid}}$.
- `app/services/pipeline.py` — 3-кроковий асинхронний пайплайн `TriagePipeline` із Graceful Degradation.
- `app/clients/` — асинхронні клієнти `AsanaClient`, `CalamariClient` та `SentryClient` з політикою retry на HTTP 429/503.
- `scripts/seed_db.py` — початкове заповнення `routing_rules` (табл. 2.4).
- `scripts/evaluate.py` — відтворювана перевірка чисельного прикладу та зведених метрик (розділи 2.2, 3.2).
- `tests/` — модульні, інтеграційні та безпекові тести (сценарії TC1–TC8 із табл. 3.1).

## Швидкий старт (Docker Compose)

1. Скопіюйте конфігурацію та вкажіть реальні ключі API:
   ```bash
   cp .env.example .env
   ```
2. Запустіть систему (2 контейнери: `app` та `postgres` із `pgvector`):
   ```bash
   docker compose up --build -d
   ```
3. Відкрийте Swagger UI:
   - `http://localhost:8000/docs`
   - `http://localhost:8000/health`

## Локальний запуск без Docker

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m scripts.seed_db
uvicorn app.main:app --reload
```

## REST API (табл. 2.3)

| Метод і шлях | Призначення |
| --- | --- |
| `POST /api/v1/webhooks/sentry` | Прийом вебхуків Sentry (`Sentry-Hook-Signature`), постановка в `BackgroundTasks` |
| `POST /api/v1/webhooks/asana` | Handshake `X-Hook-Secret` та зворотна синхронізація `completed` → Sentry `resolved` |
| `GET /api/v1/incidents` | Список оброблених інцидентів (`status`, `category`, `limit`) |
| `GET /api/v1/incidents/{id}` | Детальна інформація про інцидент |
| `GET/POST/PUT/DELETE /api/v1/routing-rules` | Керування таблицею правил маршрутизації |
| `GET /health` | Перевірка доступності сервісу та PostgreSQL |

## Тестування та контроль якості

```bash
ruff check app scripts tests
pytest
python -m scripts.evaluate
```

## Безпека (OWASP Top 10 for LLM Applications)

- **LLM01 (Prompt Injection):** ізоляція недовіреного вмісту логів у `<untrusted_error_payload>` з екрануванням закриваючого тегу.
- **LLM02 (Sensitive Information Disclosure):** регулярне маскування Bearer/JWT-токенів, паролів, API-ключів та email до виклику OpenAI.
- **LLM05 (Improper Output Handling):** жорстка валідація відповідей через Pydantic v2 `TriageDecision`.
- **LLM06 (Excessive Agency):** обов'язковий Confidence Gate $\tau$, відсутність операцій видалення задач та вибір виконавців виключно з `routing_rules`.
