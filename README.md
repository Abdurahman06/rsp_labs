# Лабораторная работа №8 — Валидация входных данных и централизованная обработка ошибок

Предметная область: бронирование номеров в городских отелях. Работа продолжает ЛР7:
те же PostgreSQL, миграция, репозитории и сервисы; изменён транспортный слой.

## Запуск

```bash
cp .env.example .env          # один раз; задайте свой DB_PASSWORD (латиница и цифры)
docker compose up --build -d
curl -i http://127.0.0.1:8086/api/v1/health
```

Остановка: `docker compose down` (данные сохраняются в томе `pgdata`).

## Маршруты

| Метод и путь | Назначение | Успешный ответ |
|---|---|---|
| `GET /api/v1/health` (и `/health`) | Состояние сервиса и PostgreSQL | `200` / `503` |
| `GET /api/v1/hotels?limit=20&offset=0` | Список отелей | `200` |
| `POST /api/v1/hotels` | Создать отель | `201` и `Location` |
| `GET /api/v1/hotels/{hotelId}` | Получить отель | `200` |
| `PUT /api/v1/hotels/{hotelId}` | Полностью изменить отель | `200` |
| `DELETE /api/v1/hotels/{hotelId}` | Удалить отель | `204` |
| `GET /api/v1/hotels/{hotelId}/rooms` | Номера отеля | `200` |
| `POST /api/v1/hotels/{hotelId}/rooms` | Добавить номер | `201` |
| `POST /api/v1/bookings` | Создать бронь | `201` и `Location` |
| `GET /api/v1/bookings/{bookingId}` | Получить бронь | `200` |
| `POST /api/v1/bookings/{bookingId}/cancel` | Отменить бронь | `200` |

## ЛР 8

### Валидация

Правила описаны декларативно в DTO (`internal/controller/dto.py`, библиотека Pydantic 2):
обязательность, длина строк, диапазоны чисел, форматы UUID и дат, перечисления.
Связь полей: `checkOutDate` должна быть позже `checkInDate`. Параметры `limit` (1–100),
`offset` (≥ 0) и идентификаторы в пути (UUID) тоже проверяются. Неизвестные поля
запрещены (`extra="forbid"`), строгий режим не превращает `"5"` в число.
Бизнес-правила, зависящие от времени и состояния (заезд не в прошлом, номер свободен),
остаются в сервисах; ограничения PostgreSQL — последний рубеж.

### Формат ошибок

Все ошибки формирует один компонент — `internal/controller/errors.py`
(подключён как промежуточное ПО `error_handler`). Обработчики только выбрасывают
исключения. Ответ всегда такой:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "request validation failed",
    "details": [{ "field": "rating", "issue": "Input should be less than or equal to 5" }],
    "requestId": "946e6624-40bc-4e56-abe0-5ddc60f16423",
    "timestamp": "2026-12-08T13:44:07Z"
  }
}
```

| Код | HTTP | Когда |
|---|---|---|
| `VALIDATION_ERROR` | 400 | Нарушены правила DTO, параметров запроса или пути |
| `MALFORMED_JSON` | 400 | Синтаксическая ошибка JSON, неверный тип значения, неизвестное поле |
| `INVALID_INPUT` | 400 | Нарушено бизнес-правило сервиса |
| `NOT_FOUND` | 404 | Ресурс не найден или неизвестный путь |
| `METHOD_NOT_ALLOWED` | 405 | Метод не поддерживается для пути (заголовок `Allow`) |
| `CONFLICT` | 409 | Конфликт состояния: номер занят, бронь уже отменена, дубликат |
| `PAYLOAD_TOO_LARGE` | 413 | Тело больше 1 МБ |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Тело не `application/json` |
| `INTERNAL_ERROR` | 500 | Любая непредвиденная ошибка; клиент видит только общее сообщение |

Каждый ответ содержит заголовок `X-Request-ID`; его значение повторяется в
`error.requestId` и в каждой строке журнала (`[requestId]` в формате лога).
Для 500 полный текст и стек вызовов пишутся только в журнал:
`docker compose logs app | grep <requestId>`.

### Тесты

HTTP-тесты поднимают настоящий сервер с роутером, DTO и обработчиком ошибок,
сервисы заменены заглушками — БД не нужна:

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
# или в контейнере, без БД:
docker compose run --rm --no-deps -v ./tests:/app/tests:ro app python -m unittest discover -s tests -v
```

Интеграционные тесты репозиториев (`tests/test_repositories.py`) выполняются только
на отдельной базе `lab6_test_*` и без неё пропускаются.

Приёмочные проверки таблицы 6 методички: `python scripts/verify_lab8.py`
(нужны Docker и `.env`; вывод сохраняется в `docs/evidence/lab8.json`).
Отчёт: `docs/REPORT_LAB8.md`.
