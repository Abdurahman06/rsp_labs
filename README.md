# Лабораторная работа №9 — Аутентификация и авторизация (JWT и ролевая модель)

Предметная область: бронирование номеров в городских отелях. Работа продолжает ЛР8:
валидация и единый формат ошибок сохранены, добавлены регистрация, вход, JWT,
роли `user`/`admin` и проверка владельца брони.

## Запуск

```bash
cp .env.example .env          # один раз; задайте свои DB_PASSWORD, JWT_SECRET, ADMIN_PASSWORD
docker compose up --build -d
curl -i http://127.0.0.1:8086/api/v1/health
```

Остановка: `docker compose down` (данные сохраняются в томе `pgdata`).

## Маршруты и матрица доступа

| Метод и путь | Назначение | Токен | Роли | Владение |
|---|---|---|---|---|
| `GET /api/v1/health` (и `/health`) | Состояние сервиса и PostgreSQL | нет | все | — |
| `POST /api/v1/auth/register` | Регистрация (роль `user`) | нет | все | — |
| `POST /api/v1/auth/login` | Вход, выдача JWT | нет | все | — |
| `GET /api/v1/users/me` | Текущий пользователь | да | user, admin | только свои данные |
| `GET /api/v1/hotels?limit=20&offset=0` | Список отелей | нет | все | — |
| `GET /api/v1/hotels/{hotelId}` | Карточка отеля | нет | все | — |
| `GET /api/v1/hotels/{hotelId}/rooms` | Номера отеля | нет | все | — |
| `POST /api/v1/hotels` | Создать отель | да | admin | — |
| `PUT /api/v1/hotels/{hotelId}` | Изменить отель | да | admin | — |
| `DELETE /api/v1/hotels/{hotelId}` | Удалить отель | да | admin | — |
| `POST /api/v1/hotels/{hotelId}/rooms` | Добавить номер | да | admin | — |
| `POST /api/v1/bookings` | Забронировать номер на себя | да | user, admin | гость = владелец токена |
| `GET /api/v1/bookings` | Список броней | да | user, admin | user — свои, admin — все |
| `GET /api/v1/bookings/{bookingId}` | Бронь | да | user, admin | владелец или admin, иначе 403 |
| `POST /api/v1/bookings/{bookingId}/cancel` | Отменить бронь | да | user, admin | владелец или admin, иначе 403 |

## ЛР 9

### Роли

- `user` — назначается при регистрации; бронирует номера, видит и отменяет только свои брони.
- `admin` — управляет каталогом (отели и номера), видит и отменяет любые брони.
  Учётная запись создаётся при старте приложения из `ADMIN_EMAIL`/`ADMIN_PASSWORD`
  (`.env`), если её ещё нет. Поля `role` в запросе регистрации нет: попытка передать
  `"role":"admin"` отклоняется как неизвестное поле (400 `MALFORMED_JSON`).

### Как устроено

- Пароли хэшируются bcrypt (cost 12, соль внутри хэша) и хранятся в `users.password_hash`;
  ни пароль, ни хэш не возвращаются в ответах и не пишутся в журнал.
- JWT (HS256) содержит `sub` (userId), `role`, `iat`, `exp`, `iss`; ключ `JWT_SECRET`
  (не короче 32 символов) и время жизни `JWT_TTL` берутся только из окружения.
- Промежуточное ПО `authenticate` проверяет `Authorization: Bearer <token>` (подпись,
  алгоритм, срок, издатель), кладёт `userId` и `role` в контекст запроса и применяет
  уровень доступа маршрута: `public`, `authenticated` или `admin`. По умолчанию маршрут закрыт.
- Владение проверяет `BookingService`: user получает 403 на чужую бронь, admin — доступ.
- При неудачном входе ответ одинаков для неизвестного email и неверного пароля:
  `401 UNAUTHORIZED "invalid email or password"`.

| Код | HTTP | Когда |
|---|---|---|
| `UNAUTHORIZED` | 401 | Неверный email или пароль; нет заголовка `Authorization`; токен повреждён, подписан другим ключом или просрочен |
| `FORBIDDEN` | 403 | Роль не допускает операцию; попытка прочитать или отменить чужую бронь |
| `CONFLICT` | 409 | Регистрация с уже занятым email |

### Пример авторизованного запроса

```bash
API=http://127.0.0.1:8086/api/v1
curl -s -X POST $API/auth/register -H "Content-Type: application/json" \
     -d '{"fullName":"Иван Петров","email":"ivan@example.com","password":"StrongPass123"}'
TOKEN=$(curl -s -X POST $API/auth/login -H "Content-Type: application/json" \
     -d '{"email":"ivan@example.com","password":"StrongPass123"}' | jq -r .accessToken)
curl -i $API/bookings -H "Authorization: Bearer $TOKEN"
```

## ЛР 8 (сохраняется)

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

HTTP-тесты поднимают настоящий сервер с роутером, DTO, обработчиком ошибок и
проверкой JWT; хранилище заменено заглушками в памяти — БД не нужна.
`tests/test_auth.py` — тесты безопасности ЛР9, `tests/test_api_errors.py` — ЛР8:

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
# или в контейнере, без БД:
docker compose run --rm --no-deps -v ./tests:/app/tests:ro app python -m unittest discover -s tests -v
```

Интеграционные тесты репозиториев (`tests/test_repositories.py`) выполняются только
на отдельной базе `lab6_test_*` и без неё пропускаются.

Приёмочные проверки: ЛР8 — `python scripts/verify_lab8.py`, ЛР9 — `python scripts/verify_lab9.py`
(нужны Docker и `.env`; вывод сохраняется в `docs/evidence/`).
Отчёты: `docs/REPORT_LAB8.md`, `docs/REPORT_LAB9.md`.
