# Отчёт по лабораторной работе №8

**Тема:** Валидация входных данных и централизованная обработка ошибок.
**Дисциплина:** «Разработка серверных приложений».
**Предметная область:** бронирование номеров в городских отелях.

Выполнил: ____________________  Группа: __________

Репозиторий: https://github.com/Abdurahman06/rsp_labs, ветка `lab_8`, тег `lab8`.

## 1. Цель работы

Описать правила проверки входных данных декларативно рядом с полями DTO и обрабатывать
все ошибки в одном компоненте. Ответы об ошибках должны иметь единый формат, не раскрывать
внутренних подробностей и связываться с журналом сервера через идентификатор запроса.

## 2. Что сделано

- Подключена библиотека валидации Pydantic 2. DTO работают в строгом режиме (`strict=True`)
  и запрещают неизвестные поля (`extra="forbid"`), пробелы по краям строк обрезаются.
- Ручная маршрутизация ЛР7 (цепочки `if parts == [...]`) заменена декларативной таблицей
  маршрутов. Параметры пути типизированы (`/api/v1/hotels/{hotelId:uuid}`).
- Добавлены промежуточное ПО `request_id` → `error_handler` → `routing` и единый формат
  ошибки `Error`. Функция `error_response` из ЛР7 и все `try/except` в обработчиках удалены.
- requestId хранится в contextvar и попадает в каждую строку журнала.
- Добавлены маршруты номеров `GET/POST /api/v1/hotels/{hotelId}/rooms`: без них бронь
  через API нельзя было подготовить.
- Удалены демонстрационные маршруты `/lab6/*` со своим форматом ошибок.
- Написано 12 тестов HTTP-уровня (`tests/test_api_errors.py`). Они не требуют БД.
- В `openapi.yaml` описаны схема `Error` и ответы 400, 404, 409, 415, 500 для всех операций.

## 3. Правила валидации

Правила не слабее ограничений БД из миграции ЛР5 (`migrations/000001_init_schema.up.sql`).

### HotelRequest — `POST /hotels`, `PUT /hotels/{hotelId}`

| Поле | Правило в DTO | Ограничение БД |
|---|---|---|
| `name` | обязательное, строка, после обрезки пробелов 1–200 символов | `VARCHAR(200) NOT NULL`, `CHECK (btrim(name) <> '')` |
| `city` | обязательное, строка, 1–100 | `VARCHAR(100) NOT NULL`, `CHECK (btrim(city) <> '')` |
| `address` | обязательное, строка, 1–300 | `VARCHAR(300) NOT NULL`, `CHECK (btrim(address) <> '')` |
| `rating` | число 0–5, не более 3 цифр и 2 знаков после запятой; по умолчанию 0 | `NUMERIC(3,2) CHECK (rating BETWEEN 0 AND 5)` |
| `description` | строка до 2000 символов; по умолчанию `""` | `TEXT NOT NULL DEFAULT ''` |
| *прочие* | запрещены (`extra="forbid"`) | — |

### RoomRequest — `POST /hotels/{hotelId}/rooms`

| Поле | Правило в DTO | Ограничение БД |
|---|---|---|
| `roomNumber` | обязательное, 1–20 символов | `VARCHAR(20)`, `CHECK (btrim(room_number) <> '')`, `UNIQUE (hotel_id, room_number)` |
| `category` | одно из `STANDARD`, `LUXE`, `SUITE` | `CHECK (category IN (...))` |
| `pricePerNight` | число ≥ 0, до 12 цифр, 2 знака после запятой | `NUMERIC(12,2) CHECK (price_per_night >= 0)` |
| `capacity` | целое 1–20 (строка или дробь — ошибка типа) | `INT CHECK (capacity > 0)` |
| `status` | одно из `AVAILABLE`, `OCCUPIED`, `MAINTENANCE`; по умолчанию `AVAILABLE` | `CHECK (status IN (...))` |

### CreateBookingRequest — `POST /bookings`

| Поле | Правило в DTO | Ограничение БД |
|---|---|---|
| `userId` | обязательное, UUID | `UUID NOT NULL REFERENCES users` |
| `roomId` | обязательное, UUID | `UUID NOT NULL REFERENCES rooms` |
| `checkInDate` | обязательное, дата `YYYY-MM-DD` | `DATE NOT NULL` |
| `checkOutDate` | обязательное, дата; **позже `checkInDate`** и не более 30 ночей (связь двух полей) | `CHECK (check_out_date > check_in_date)` |

Правило «заезд не в прошлом» зависит от текущей даты, поэтому оно осталось в
`BookingService` и даёт `INVALID_INPUT`. Там же остались правила «номер свободен» и
«даты не пересекаются» (`CONFLICT`).

### Параметры запроса и пути

| Параметр | Правило |
|---|---|
| `limit` | целое 1–100, по умолчанию 20 |
| `offset` | целое 0–1 000 000, по умолчанию 0 |
| `hotelId`, `bookingId` в пути | UUID (`/hotels/abc` → 400 `VALIDATION_ERROR`, поле `hotelId`) |

## 4. Коды ошибок

Формат ответа:

```json
{"error": {"code": "...", "message": "...", "details": [{"field": "...", "issue": "..."}],
           "requestId": "<совпадает с X-Request-ID>", "timestamp": "2026-12-08T13:44:07Z"}}
```

| Код | Статус | Когда возникает |
|---|---|---|
| `VALIDATION_ERROR` | 400 | Нарушены правила DTO, параметров запроса или пути (в `details` — все ошибочные поля) |
| `MALFORMED_JSON` | 400 | Синтаксическая ошибка JSON, неверный тип значения JSON, тело не объект, неизвестное поле |
| `INVALID_INPUT` | 400 | Нарушено бизнес-правило сервиса (`ErrInvalidInput`) |
| `NOT_FOUND` | 404 | Ресурс не найден (`ErrNotFound`) или неизвестный путь |
| `CONFLICT` | 409 | Конфликт (`ErrConflict`, `ErrAlreadyExists`): номер занят, бронь уже отменена, дубликат |
| `INTERNAL_ERROR` | 500 | Любая непредвиденная ошибка; клиент получает только `internal server error` |
| `METHOD_NOT_ALLOWED` | 405 | *добавлен:* метод не поддерживается для пути, заголовок `Allow` |
| `PAYLOAD_TOO_LARGE` | 413 | *добавлен:* тело больше 1 МБ |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | *добавлен:* `Content-Type` не `application/json` |

Граница между `MALFORMED_JSON` и `VALIDATION_ERROR` проведена по типу ошибки Pydantic.
Ошибки структуры (`json_invalid`, `extra_forbidden`, `*_type` — например, строка вместо
целого) означают, что JSON не подходит к контракту. Нарушение правила (`missing`,
`string_too_short`, `less_than_equal`, `uuid_parsing`, ошибка связи полей) — это
`VALIDATION_ERROR`.

## 5. Ключевые фрагменты кода

Промежуточное ПО (`internal/controller/middleware.py`). `request_id` — внешний слой,
поэтому заголовок есть в любом ответе, включая 404 и 500:

```python
def request_id(request: Request, next_handler: Handler) -> Response:
    rid = str(uuid4())
    token = request_id_var.set(rid)          # contextvar -> каждая строка журнала
    try:
        request.state["request_id"] = rid
        response = next_handler(request)
        response.headers["X-Request-ID"] = rid
        return response
    finally:
        request_id_var.reset(token)


def error_handler(request: Request, next_handler: Handler) -> Response:
    try:
        return next_handler(request)
    except Exception as exc:  # the only place that turns exceptions into responses
        error = to_api_error(exc)
        return Response(error.status, error_body(error), dict(error.headers))
```

Централизованный обработчик (`internal/controller/errors.py`). Неизвестная ошибка
всегда становится 500 с общим сообщением, полный текст и стек уходят только в журнал:

```python
def to_api_error(exc: BaseException) -> ApiError:
    if isinstance(exc, ApiError):
        return exc
    if isinstance(exc, ValidationError):
        return from_validation_error(exc, "body")
    if isinstance(exc, ErrInvalidInput):
        return ApiError(400, "INVALID_INPUT", str(exc))
    if isinstance(exc, ErrNotFound):
        return ApiError(404, "NOT_FOUND", str(exc))
    if isinstance(exc, (ErrConflict, ErrAlreadyExists)):
        return ApiError(409, "CONFLICT", str(exc))
    LOG.error("Unhandled error: %s: %s", type(exc).__name__, exc, exc_info=exc)
    return ApiError(500, "INTERNAL_ERROR", "internal server error")


def error_body(error: ApiError) -> dict:
    body = {"code": error.code, "message": error.message}
    if error.details:
        body["details"] = error.details
    body["requestId"] = request_id_var.get()
    body["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"error": body}
```

Обработчик после рефакторинга не содержит обработки ошибок (`internal/controller/hotel_handler.py`):

```python
router.add("POST", "/api/v1/hotels", self.create)
router.add("GET", "/api/v1/hotels/{hotelId:uuid}", self.get)

def create(self, request: Request) -> Response:
    hotel = self.hotels.create(request.json(HotelRequest))   # DTO: строгий разбор и правила
    return Response(201, response_dto(hotel), {"Location": f"/api/v1/hotels/{hotel.id}"})
```

Правила DTO (`internal/controller/dto.py`, фрагмент):

```python
class RequestDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

class CreateBookingRequest(RequestDTO):
    userId: UUID
    roomId: UUID
    checkInDate: date
    checkOutDate: date

    @field_validator("checkOutDate")
    @classmethod
    def check_period(cls, value, info):
        check_in = info.data.get("checkInDate")
        if check_in is not None and value <= check_in:
            raise ValueError("checkOutDate must be later than checkInDate")
        ...
```

Формат журнала: `%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s`.

## 6. Тестирование

Тесты поднимают настоящий HTTP-сервер с роутером, DTO, промежуточным ПО и обработчиком
ошибок. Сервисы заменены `Mock`, поэтому БД не нужна. Запуск одной командой:

```bash
python -m unittest discover -s tests -v
```

| Тест | Что проверяет |
|---|---|
| `test_every_invalid_field_is_reported_in_details` | 400 `VALIDATION_ERROR`, в `details` поля `name`, `address`, `rating`; сервис не вызван |
| `test_check_out_must_be_later_than_check_in` | связь полей, поле `checkOutDate` |
| `test_unknown_field_is_rejected_as_malformed_json` | `"role":"admin"` → `MALFORMED_JSON`, `unknown field` |
| `test_syntax_error_and_wrong_type_are_malformed_json` | `{"name":` и `"capacity":"2"` → `MALFORMED_JSON` |
| `test_query_and_path_parameters_are_validated` | `limit=1000`, `/hotels/abc` → `VALIDATION_ERROR` |
| `test_valid_request_reaches_service_with_typed_values` | корректный запрос: 201, `Location`, обрезка пробелов, `Decimal` |
| `test_business_rule_violation_is_invalid_input` | ошибка сервиса → 400 `INVALID_INPUT` |
| `test_missing_resource_and_unknown_path_are_404` | 404 `NOT_FOUND` для ресурса и пути |
| `test_conflict_is_409` | 409 `CONFLICT` |
| `test_internal_error_is_hidden_from_client_and_logged_with_request_id` | 500: общее сообщение, нет текста SQL в ответе, полный текст и стек в журнале |
| `test_framework_errors_use_the_same_format` | 405 и 415 в том же формате |
| `test_every_response_has_request_id` | `X-Request-ID` в ответах 200, 204, `/health` |

Во всех тестах ошибок проверяется, что `requestId` в теле совпадает с заголовком
`X-Request-ID`, а `timestamp` имеет формат ISO 8601 UTC.

Результат запуска: `Ran 34 tests in 0.661s`, `OK (skipped=19)` (код выхода 0). Пропущены интеграционные
тесты репозиториев: им нужна отдельная база `lab6_test_*`.

![Запуск тестов](evidence/lab8-tests.png)

## 7. Приёмочные проверки

Проверки выполнены скриптом
`scripts/verify_lab8.py` (реальные запросы curl, вывод сохранён в `docs/evidence/lab8.json`).
`API=http://127.0.0.1:8086/api/v1`.

**Условия запуска.** Docker на машине выполнения был недоступен (нет прав на `docker.sock`),
поэтому проверки выполнены на том же коде локально. Приложение запускалось командой
`python -m cmd.app.main`, база — PostgreSQL 16.2 на `127.0.0.1:55432`, миграции применены
`psql -f migrations/*.up.sql`. Шаги `docker compose stop db` / `start db` заменены
равнозначными `pg_ctl stop` / `pg_ctl start`, журнал приложения читался из файла вывода
процесса. Все HTTP-запросы выполнены настоящим `curl`.
Скрипт `scripts/verify_lab8.py` без изменений запускается и в Docker Compose.

| № | Проверка | Ожидаемый результат | Фактический результат |
|---|---|---|---|
| П1 | Создание ресурса с несколькими ошибочными полями | 400, VALIDATION_ERROR, в details — все ошибочные поля | 400, `VALIDATION_ERROR`; details: `name`, `city`, `rating`; «request validation failed» |
| П2 | Нарушение связи полей (выезд раньше заезда) | 400, VALIDATION_ERROR | 400, `VALIDATION_ERROR`; details: `checkOutDate`; «request validation failed» |
| П3 | Неизвестное поле в теле (`"role":"admin"`) | 400, MALFORMED_JSON | 400, `MALFORMED_JSON`; details: `role`; «request body is not valid JSON for this operation» |
| П4 | Синтаксически неверный JSON (`{"name":`) | 400, MALFORMED_JSON | 400, `MALFORMED_JSON`; «request body is not valid JSON for this operation» |
| П5 | GET списка с `limit=1000` | 400, VALIDATION_ERROR, поле limit | 400, `VALIDATION_ERROR`; details: `limit`; «request validation failed» |
| П6 | GET ресурса с `id=abc` | 400, VALIDATION_ERROR | 400, `VALIDATION_ERROR`; details: `hotelId`; «request validation failed» |
| П7 | Нарушение бизнес-правила из ЛР7 (заезд в прошлом) | 400, INVALID_INPUT | 400, `INVALID_INPUT`; «Check-in cannot be in the past» |
| П8 | Ресурс не найден | 404, NOT_FOUND | 404, `NOT_FOUND`; «Record not found» |
| П9 | Запрос при остановленной БД | 500, INTERNAL_ERROR, общее сообщение; в журнале — полный текст ошибки с тем же requestId | 500, `INTERNAL_ERROR`; «internal server error»; в журнале строка `ERROR [<тот же requestId>]` и стек вызовов с причиной `psycopg_pool.PoolTimeout`; после запуска БД сервис снова отвечает |

**П1**

![П1](evidence/lab8-p1.png)

**П3**

![П3](evidence/lab8-p3.png)

**П9: ответ клиенту и строка журнала с тем же requestId**

![П9: ответ клиенту и строка журнала с тем же requestId](evidence/lab8-p9.png)

### Полный журнал проверок

Вывод сохранён в `docs/evidence/lab8.json`; ниже — тот же вывод (секреты из `.env` заменены на `[REDACTED]`).

#### Запуск окружения — миграции (локально)

```text
$ psql -f migrations/*.up.sql
$ psql -d hotels -f migrations/000001_init_schema.up.sql
BEGIN
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE INDEX
CREATE INDEX
CREATE INDEX
COMMIT
```

#### Запуск окружения — приложение (локально)

```text
$ python -m cmd.app.main   # DB_HOST=127.0.0.1 DB_PORT=55432 APP_PORT=8086
2026-12-08 15:34:38,743 INFO [-] internal.database.postgres: Connected to PostgreSQL at 127.0.0.1:55432 (max connections=10)
2026-12-08 15:34:38,747 INFO [-] root: City Hotels Booking API listening on 127.0.0.1:8086
```

#### Подготовка: создать отель

```text
$ curl -s -i -X POST "$API/hotels" -H "Content-Type: application/json" -d '{"name": "Отель Валидация 02e81d", "city": "Симферополь", "address": "ул. Пушкина, 1", "rating": 4.5, "description": "Данные для ЛР8"}'
HTTP/1.0 201 Created
Location: /api/v1/hotels/a2bd9555-f637-4a7a-a4ae-8a6663b8994d
X-Request-ID: 62de6ca9-ba88-4a44-9bc1-59ea0460addb

{
  "id": "a2bd9555-f637-4a7a-a4ae-8a6663b8994d",
  "name": "Отель Валидация 02e81d",
  "city": "Симферополь",
  "address": "ул. Пушкина, 1",
  "rating": 4.5,
  "description": "Данные для ЛР8",
  "createdAt": "2026-12-08T15:34:42.541259-07:00"
}
```

#### Подготовка: добавить номер

```text
$ curl -s -i -X POST "$API/hotels/a2bd9555-f637-4a7a-a4ae-8a6663b8994d/rooms" -H "Content-Type: application/json" -d '{"roomNumber": "101", "category": "STANDARD", "pricePerNight": 3500, "capacity": 2}'
HTTP/1.0 201 Created
Location: /api/v1/hotels/a2bd9555-f637-4a7a-a4ae-8a6663b8994d/rooms
X-Request-ID: 17fee8f4-fb3f-40e9-a0c4-f4d2ddd3aa76

{
  "id": "1203809f-0c98-4503-ad46-79b1e9b029e9",
  "hotelId": "a2bd9555-f637-4a7a-a4ae-8a6663b8994d",
  "roomNumber": "101",
  "category": "STANDARD",
  "pricePerNight": 3500.0,
  "status": "AVAILABLE",
  "capacity": 2
}
```

#### П1 Несколько ошибочных полей

```text
$ curl -s -i -X POST "$API/hotels" -H "Content-Type: application/json" -d '{"name": "", "city": "  ", "address": "ул. Ленина, 1", "rating": 7.5}'
HTTP/1.0 400 Bad Request
X-Request-ID: c0b14479-99e7-4947-8d6d-9e6435951849

{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "request validation failed",
    "details": [
      {
        "field": "name",
        "issue": "String should have at least 1 character"
      },
      {
        "field": "city",
        "issue": "String should have at least 1 character"
      },
      {
        "field": "rating",
        "issue": "Input should be less than or equal to 5"
      }
    ],
    "requestId": "c0b14479-99e7-4947-8d6d-9e6435951849",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П2 Нарушение связи полей

```text
$ curl -s -i -X POST "$API/bookings" -H "Content-Type: application/json" -d '{"userId": "69c42f70-8937-48b8-8a77-4974f4311694", "roomId": "1203809f-0c98-4503-ad46-79b1e9b029e9", "checkInDate": "2026-12-21", "checkOutDate": "2026-12-18"}'
HTTP/1.0 400 Bad Request
X-Request-ID: d3c223d3-4fcd-42e4-a7eb-11414fa05935

{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "request validation failed",
    "details": [
      {
        "field": "checkOutDate",
        "issue": "checkOutDate must be later than checkInDate"
      }
    ],
    "requestId": "d3c223d3-4fcd-42e4-a7eb-11414fa05935",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П3 Неизвестное поле role

```text
$ curl -s -i -X POST "$API/hotels" -H "Content-Type: application/json" -d '{"name": "Отель", "city": "Ялта", "address": "Набережная, 5", "role": "admin"}'
HTTP/1.0 400 Bad Request
X-Request-ID: a2f4ae3d-6bd2-432f-9043-4c4e87f4a03e

{
  "error": {
    "code": "MALFORMED_JSON",
    "message": "request body is not valid JSON for this operation",
    "details": [
      {
        "field": "role",
        "issue": "unknown field"
      }
    ],
    "requestId": "a2f4ae3d-6bd2-432f-9043-4c4e87f4a03e",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П4 Синтаксически неверный JSON

```text
$ curl -s -i -X POST "$API/hotels" -H "Content-Type: application/json" -d '{"name":'
HTTP/1.0 400 Bad Request
X-Request-ID: d68e04d1-2c7a-4b62-bd92-7e1888eca994

{
  "error": {
    "code": "MALFORMED_JSON",
    "message": "request body is not valid JSON for this operation",
    "requestId": "d68e04d1-2c7a-4b62-bd92-7e1888eca994",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П5 limit=1000

```text
$ curl -s -i -X GET "$API/hotels?limit=1000"
HTTP/1.0 400 Bad Request
X-Request-ID: a6d2de69-287d-4eaa-9a55-a6acb34bd31a

{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "request validation failed",
    "details": [
      {
        "field": "limit",
        "issue": "Input should be less than or equal to 100"
      }
    ],
    "requestId": "a6d2de69-287d-4eaa-9a55-a6acb34bd31a",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П6 id=abc

```text
$ curl -s -i -X GET "$API/hotels/abc"
HTTP/1.0 400 Bad Request
X-Request-ID: b7f64301-85fb-4ef1-8893-9862f90af31f

{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "request validation failed",
    "details": [
      {
        "field": "hotelId",
        "issue": "must be a valid UUID"
      }
    ],
    "requestId": "b7f64301-85fb-4ef1-8893-9862f90af31f",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П7 Бизнес-правило: заезд в прошлом

```text
$ curl -s -i -X POST "$API/bookings" -H "Content-Type: application/json" -d '{"userId": "f6fd4814-ca31-4379-9f60-e1c00918aa09", "roomId": "1203809f-0c98-4503-ad46-79b1e9b029e9", "checkInDate": "2025-01-10", "checkOutDate": "2025-01-12"}'
HTTP/1.0 400 Bad Request
X-Request-ID: 56dd152b-b179-488c-b828-0594f1e42d91

{
  "error": {
    "code": "INVALID_INPUT",
    "message": "Check-in cannot be in the past",
    "requestId": "56dd152b-b179-488c-b828-0594f1e42d91",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П8 Ресурс не найден

```text
$ curl -s -i -X GET "$API/hotels/e2da0de3-6f22-4a86-99cf-d57d5b848b3c"
HTTP/1.0 404 Not Found
X-Request-ID: c9dd6c76-6b2a-44a3-984e-80803bec208f

{
  "error": {
    "code": "NOT_FOUND",
    "message": "Record not found",
    "requestId": "c9dd6c76-6b2a-44a3-984e-80803bec208f",
    "timestamp": "2026-12-08T22:34:42Z"
  }
}
```

#### П9 Остановить БД

```text
$ pg_ctl -D $PGDATA stop -m fast   # аналог docker compose stop db
waiting for server to shut down.... done
server stopped
```

#### П9 Запрос при остановленной БД

```text
$ curl -s -i -X GET "$API/hotels?limit=5"
HTTP/1.0 500 Internal Server Error
X-Request-ID: e3f65e36-1309-4a13-8eec-ac62779df7b1

{
  "error": {
    "code": "INTERNAL_ERROR",
    "message": "internal server error",
    "requestId": "e3f65e36-1309-4a13-8eec-ac62779df7b1",
    "timestamp": "2026-12-08T22:34:45Z"
  }
}
```

#### П9 Строки журнала с тем же requestId

```text
$ cat app.log | grep -A40 e3f65e36-1309-4a13-8eec-ac62779df7b1
2026-12-08 15:34:45,194 ERROR [e3f65e36-1309-4a13-8eec-ac62779df7b1] api.errors: Unhandled error: RepositoryError: Database operation failed
Traceback (most recent call last):
  File "/home/dev2/Projects/РСП/Lab_8/internal/repository/postgres/db.py", line 23, in mapped_errors
    yield
  File "/home/dev2/Projects/РСП/Lab_8/internal/repository/postgres/base.py", line 45, in list
    with self.source.connection() as conn:
  File "/home/dev2/.local/share/uv/python/cpython-3.11.18-linux-x86_64-gnu/lib/python3.11/contextlib.py", line 137, in __enter__
    return next(self.gen)
           ^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/.venv/lib/python3.11/site-packages/psycopg_pool/pool.py", line 169, in connection
    conn = self.getconn(timeout=timeout)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/.venv/lib/python3.11/site-packages/psycopg_pool/pool.py", line 203, in getconn
    raise PoolTimeout(
psycopg_pool.PoolTimeout: couldn't get a connection after 2.00 sec

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "/home/dev2/Projects/РСП/Lab_8/internal/controller/middleware.py", line 28, in error_handler
    return next_handler(request)
           ^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/controller/http.py", line 69, in <lambda>
    handler = (lambda mw, nxt: lambda request: mw(request, nxt))(middleware, handler)
                                               ^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/controller/middleware.py", line 38, in middleware
    return next_handler(request)
           ^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/controller/http.py", line 124, in dispatch
    return route.handler(request)
           ^^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/controller/hotel_handler.py", line 22, in list
    return Response(200, response_dto(self.hotels.list(query.limit, query.offset)))
                                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/service/hotel_service.py", line 44, in list
    return self.hotels.list(limit, offset)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/dev2/Projects/РСП/Lab_8/internal/repository/postgres/base.py", line 44, in list
    with mapped_errors():
  File "/home/dev2/.local/share/uv/python/cpython-3.11.18-linux-x86_64-gnu/lib/python3.11/contextlib.py", line 158, in __exit__
    self.gen.throw(typ, value, traceback)
```

#### Запустить БД снова

```text
$ pg_ctl -D $PGDATA start   # аналог docker compose start db
waiting for server to start.... done
server started
```

## 8. Выводы

Правила проверки входных данных описаны декларативно в DTO и совпадают с ограничениями БД
или строже их. Связь полей и параметры запроса и пути тоже проверяются, неизвестные поля и
неверный JSON отклоняются до бизнес-логики. Все ошибки обрабатывает один компонент, поэтому
ответы имеют единый формат с машиночитаемым кодом, а обработчики стали короче. Ошибка 500
не раскрывает подробностей: клиент получает только общее сообщение и requestId, по которому
полный стек находится в журнале. Бизнес-правила, зависящие от времени и состояния, остались
в сервисе, а ограничения PostgreSQL — последним рубежом защиты данных.
