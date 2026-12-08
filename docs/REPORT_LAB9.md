# Отчёт по лабораторной работе №9

**Тема:** Аутентификация и авторизация пользователей (JWT и ролевая модель доступа).
**Дисциплина:** «Разработка серверных приложений».
**Предметная область:** бронирование номеров в городских отелях.

Выполнил: ____________________  Группа: __________

Репозиторий: https://github.com/Abdurahman06/rsp_labs, ветка `lab_9`, тег `lab9`.

## 1. Цель работы

Защитить API аутентификацией на основе JWT, хранить пароли в виде bcrypt-хэшей и
разграничить доступ к эндпоинтам по ролям `user`/`admin` и по принадлежности брони.

## 2. Что сделано

- `POST /api/v1/auth/register`: валидация (email, пароль 8–72 байта, имя), уникальность
  email (409), bcrypt-хэш, ответ 201 без пароля и хэша. Роль всегда `user`; поле `role`
  в запросе запрещено.
- `POST /api/v1/auth/login`: проверка пароля, JWT (HS256) с `sub` = userId, `role`, `iat`,
  `exp`, `iss`; при ошибке — 401 с общим сообщением. Добавлен `GET /api/v1/users/me`.
- `JWT_SECRET` (не короче 32 символов) и `JWT_TTL` читаются из окружения и
  добавлены в `.env.example` и `docker-compose.yml`. Без ключа приложение не стартует.
- Промежуточное ПО `authenticate` проверяет `Authorization: Bearer`, кладёт `Principal`
  (userId, role) в контекст запроса и применяет уровень доступа маршрута.
- RBAC: изменение каталога (отели и номера) — только `admin`. Чтение каталога, health,
  регистрация и вход — публичные. Остальное требует токен (маршрут закрыт по умолчанию).
- Владение: `user` видит, читает и отменяет только свои брони, `admin` — любые.
  `userId` брони берётся из токена, а не из тела запроса.
- Миграция `000002_auth_roles`: роли `GUEST/MANAGER` из ЛР5 заменены на `user/admin`.
- Администратор создаётся при старте из `ADMIN_EMAIL`/`ADMIN_PASSWORD`, если его нет, —
  пароль администратора не хранится в репозитории или миграции.
- Ошибки `UNAUTHORIZED` (401, с заголовком `WWW-Authenticate: Bearer`) и `FORBIDDEN` (403)
  встроены в централизованный обработчик из ЛР8.
- Написано 12 HTTP-тестов безопасности (`tests/test_auth.py`). В OpenAPI добавлены
  `bearerAuth`, `security: []` для публичных операций и ответы 401/403.

## 3. Матрица доступа

| Метод и путь | Аутентификация | Роли | Проверка владения |
|---|---|---|---|
| `GET /health`, `GET /api/v1/health` | нет | все | — |
| `POST /api/v1/auth/register` | нет | все | — |
| `POST /api/v1/auth/login` | нет | все | — |
| `GET /api/v1/users/me` | JWT | user, admin | возвращаются данные владельца токена |
| `GET /api/v1/hotels` | нет | все | — |
| `GET /api/v1/hotels/{hotelId}` | нет | все | — |
| `GET /api/v1/hotels/{hotelId}/rooms` | нет | все | — |
| `POST /api/v1/hotels` | JWT | admin | — |
| `PUT /api/v1/hotels/{hotelId}` | JWT | admin | — |
| `DELETE /api/v1/hotels/{hotelId}` | JWT | admin | — |
| `POST /api/v1/hotels/{hotelId}/rooms` | JWT | admin | — |
| `POST /api/v1/bookings` | JWT | user, admin | гость брони = владелец токена |
| `GET /api/v1/bookings` | JWT | user, admin | user — только свои, admin — все |
| `GET /api/v1/bookings/{bookingId}` | JWT | user, admin | владелец или admin, иначе 403 |
| `POST /api/v1/bookings/{bookingId}/cancel` | JWT | user, admin | владелец или admin, иначе 403 |

## 4. Коды ошибок

Коды встроены в единый формат ЛР8: `{"error": {code, message, details?, requestId, timestamp}}`.

| Код | Статус | Когда возникает в API |
|---|---|---|
| `UNAUTHORIZED` | 401 | Неверный email или пароль при входе (одинаковое сообщение `invalid email or password`); нет заголовка `Authorization` на защищённом маршруте (`authentication required`); заголовок не вида `Bearer <token>`; токен повреждён, подписан другим ключом, с другим алгоритмом или просрочен (`invalid or expired token`) |
| `FORBIDDEN` | 403 | Токен роли `user` на маршруте `admin` (`admin role required`); чтение или отмена чужой брони (`access denied to another user's booking`) |
| `CONFLICT` | 409 | Регистрация с уже зарегистрированным email (`email is already registered`); при одновременной регистрации срабатывает `UNIQUE(email)` и даёт тот же код |

## 5. Ключевые фрагменты кода

Хэширование (`internal/security/passwords.py`) и выпуск/проверка JWT (`internal/security/tokens.py`):

```python
class BcryptHasher:
    def hash(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(self.rounds)).decode("ascii")

    def verify(self, password: str, password_hash: str) -> bool:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))


class JwtProvider:
    def issue(self, user_id: UUID, role: str) -> str:
        now = self._clock()
        claims = {"sub": str(user_id), "role": role, "iss": ISSUER, "iat": int(now.timestamp()),
                  "exp": int((now + timedelta(seconds=self.ttl_seconds)).timestamp())}
        return jwt.encode(claims, self._secret, algorithm="HS256")

    def parse(self, token: str) -> Principal:
        try:
            claims = jwt.decode(token, self._secret, algorithms=["HS256"], issuer=ISSUER,
                                options={"require": ["sub", "role", "iat", "exp", "iss"]})
            ...
            return Principal(user_id=UUID(claims["sub"]), role=role)
        except (jwt.PyJWTError, ValueError, TypeError):
            raise ErrUnauthorized("invalid or expired token") from None
```

Вход (`internal/service/auth_service.py`): одно сообщение для обоих случаев, проверка по
фиктивному хэшу выравнивает время ответа:

```python
def login(self, email: str, password: str) -> tuple[str, int]:
    try:
        user = self.users.get_by_email(email.strip().lower())
    except ErrNotFound:
        self.hasher.verify(password, self._dummy_hash)
        raise ErrUnauthorized(INVALID_CREDENTIALS) from None
    if not self.hasher.verify(password, user.password_hash):
        raise ErrUnauthorized(INVALID_CREDENTIALS)
    return self.tokens.issue(user.id, user.role), self.tokens.ttl_seconds
```

Промежуточное ПО проверки токена и ролей (`internal/controller/middleware.py`):

```python
def authenticate(tokens):
    def middleware(request: Request, next_handler: Handler) -> Response:
        header = request.headers.get("Authorization")
        principal = None
        if header is not None:
            scheme, _, token = header.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise ErrUnauthorized("authorization header must be: Bearer <token>")
            principal = tokens.parse(token.strip())
        request.state["principal"] = principal                 # userId и role -> контекст
        access = request.state["route"].options["access"]
        if access != PUBLIC and principal is None:
            raise ErrUnauthorized("authentication required")
        if access == ADMIN and not principal.is_admin:
            raise ErrForbidden("admin role required")
        return next_handler(request)
    return middleware

# объявление маршрутов (internal/controller/hotel_handler.py)
router.add("GET", "/api/v1/hotels", self.list, access=PUBLIC)
router.add("POST", "/api/v1/hotels", self.create, access=ADMIN)
```

Проверка владения в сервисе (`internal/service/booking_service.py`):

```python
@staticmethod
def _ensure_access(booking: Booking, actor: Principal) -> None:
    if not actor.is_admin and booking.user_id != actor.user_id:
        raise ErrForbidden("access denied to another user's booking")

def cancel(self, booking_id, actor: Principal) -> Booking:
    with self.uow.transaction() as repos:
        booking = repos.bookings.get_by_id(booking_id)
        self._ensure_access(booking, actor)
        ...
```

## 6. Тестирование

`tests/test_auth.py` использует настоящие AuthService, BookingService, bcrypt и JWT за
настоящим HTTP-сервером; хранилище — репозитории в памяти, БД не нужна. Тесты ЛР8
обновлены: они получают токен администратора.

| Тест | Что проверяет |
|---|---|
| `test_register_returns_user_without_password_and_stores_bcrypt_hash` | 201, в ответе нет `password`/`password_hash`, в хранилище `$2b$`-хэш, email в нижнем регистре |
| `test_duplicate_email_is_409_and_role_cannot_be_assigned` | 409 при повторе; `"role":"admin"` → 400 `MALFORMED_JSON` |
| `test_short_password_and_bad_email_are_rejected` | 400 `VALIDATION_ERROR`, поля `email`, `password` |
| `test_login_returns_jwt_with_user_id_and_role` | 200, claims `sub` = userId, `role` = user, `exp - iat` = `JWT_TTL`, пароля в токене нет |
| `test_wrong_password_and_unknown_email_give_the_same_401` | одинаковые 401 и сообщения, `WWW-Authenticate: Bearer` |
| `test_protected_endpoint_without_token_is_401` | `GET /bookings` без токена → 401 |
| `test_broken_forged_and_expired_tokens_are_401` | `invalid.token`, схема Basic, просроченный, подписанный чужим ключом (с ролью admin), изменённая подпись → 401 |
| `test_user_role_cannot_call_admin_endpoint` | `user` → `POST /hotels` → 403, сервис не вызван |
| `test_admin_role_can_call_admin_endpoint` | администратор из `ensure_admin` → вход → 201 |
| `test_user_cannot_read_or_cancel_another_users_booking` | чужая бронь: GET и cancel → 403, владелец → 200 |
| `test_booking_owner_comes_from_token_and_list_shows_only_own` | `userId` брони из токена; user видит только свои, admin — все и может отменить |
| `test_catalog_reading_and_health_stay_public` | каталог доступен без токена |

```bash
python -m unittest discover -s tests -v
```

Результат запуска: `Ran 46 tests in 1.377s`, `OK (skipped=19)` (код выхода 0). Пропущены интеграционные
тесты репозиториев: им нужна отдельная база `lab6_test_*`.

![Запуск тестов](evidence/lab9-tests.png)

## 7. Приёмочные проверки

Миграции 000001 и 000002 применены, администратор создан приложением при старте из `.env`.
Проверки выполнены скриптом
`scripts/verify_lab9.py` (реальные запросы curl, вывод в `docs/evidence/lab9.json`).
`API=http://127.0.0.1:8086/api/v1`.

**Условия запуска.** Docker на машине выполнения был недоступен (нет прав на `docker.sock`),
поэтому проверки выполнены на том же коде локально. Приложение запускалось командой
`python -m cmd.app.main`, база — PostgreSQL 16.2 на `127.0.0.1:55432`, миграции применены
`psql -f migrations/*.up.sql`. Все HTTP-запросы выполнены настоящим `curl`.
Скрипт `scripts/verify_lab9.py` без изменений запускается и в Docker Compose.

| № | Проверка | Ожидаемый результат | Фактический результат |
|---|---|---|---|
| П1 | Регистрация нового пользователя | 201 Created, данные пользователя без password и password_hash | 201; поля ответа: `id`, `fullName`, `email`, `phone`, `role`, `createdAt` — пароля и хэша нет; role = `user` |
| П2 | Повторная регистрация с тем же email | 409, CONFLICT | 409, `CONFLICT`; «email is already registered» |
| П3 | Вход с неверным паролем | 401, UNAUTHORIZED, общее сообщение | 401, `UNAUTHORIZED`; «invalid email or password» |
| П4 | Вход с корректными данными | 200 OK, возвращён JWT (accessToken) | 200; `accessToken` (JWT, 3 части), `tokenType` = Bearer, `expiresIn` = 3600 |
| П5 | Защищённый эндпоинт без заголовка Authorization | 401, UNAUTHORIZED | 401, `UNAUTHORIZED`; «authentication required» |
| П6 | Повреждённый токен (`Bearer invalid.token`) | 401, UNAUTHORIZED | 401, `UNAUTHORIZED`; «invalid or expired token» |
| П7 | Административный эндпоинт (`POST /hotels`) с токеном роли user | 403, FORBIDDEN | 403, `FORBIDDEN`; «admin role required» |
| П8 | Тот же эндпоинт с токеном роли admin | 201 Created | 201, отель создан |
| П9 | Пользователь user читает и отменяет чужую бронь | 403, FORBIDDEN | GET: 403, `FORBIDDEN`; «access denied to another user's booking»; cancel: 403; контроль: admin получает ту же бронь — 200 |

**П1**

![П1](evidence/lab9-p1.png)

**П5**

![П5](evidence/lab9-p5.png)

**П7**

![П7](evidence/lab9-p7.png)

**П9**

![П9](evidence/lab9-p9.png)

### Полный журнал проверок

Вывод сохранён в `docs/evidence/lab9.json`; ниже — тот же вывод (секреты из `.env` заменены на `[REDACTED]`).

#### Запуск окружения (миграции 000001 и 000002 применяются автоматически) — миграции (локально)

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

$ psql -d hotels -f migrations/000002_auth_roles.up.sql
BEGIN
ALTER TABLE
UPDATE 0
ALTER TABLE
ALTER TABLE
COMMIT
```

#### Запуск окружения (миграции 000001 и 000002 применяются автоматически) — приложение (локально)

```text
$ python -m cmd.app.main   # DB_HOST=127.0.0.1 DB_PORT=55432 APP_PORT=8086
2026-12-08 15:34:56,355 INFO [-] internal.database.postgres: Connected to PostgreSQL at 127.0.0.1:55432 (max connections=10)
2026-12-08 15:34:57,061 INFO [-] internal.service.auth_service: Administrator account created from ADMIN_EMAIL
2026-12-08 15:34:57,066 INFO [-] root: City Hotels Booking API listening on 127.0.0.1:8086
```

#### Журнал мигратора

```text
$ (см. применение миграций выше)
миграции применены psql при запуске
```

#### П1 Регистрация нового пользователя

```text
$ curl -s -i -X POST "$API/auth/register" -H "Content-Type: application/json" -d '{"fullName": "Иван Петров", "email": "ivan_3daa8c@example.com", "password": "StrongPass123"}'
HTTP/1.0 201 Created
Location: /api/v1/users/me
X-Request-ID: 8bf0281a-6463-42a3-ac93-177d3640764d

{
  "id": "d320fb99-1e6d-4c6b-81b7-27064c4144bc",
  "fullName": "Иван Петров",
  "email": "ivan_3daa8c@example.com",
  "phone": null,
  "role": "user",
  "createdAt": "2026-12-08T15:35:01.290093-07:00"
}
```

#### П2 Повторная регистрация с тем же email

```text
$ curl -s -i -X POST "$API/auth/register" -H "Content-Type: application/json" -d '{"fullName": "Иван Петров", "email": "ivan_3daa8c@example.com", "password": "StrongPass123"}'
HTTP/1.0 409 Conflict
X-Request-ID: 50df712d-ad80-4a92-af76-94f5389dfa24

{
  "error": {
    "code": "CONFLICT",
    "message": "email is already registered",
    "requestId": "50df712d-ad80-4a92-af76-94f5389dfa24",
    "timestamp": "2026-12-08T22:35:01Z"
  }
}
```

#### П3 Вход с неверным паролем

```text
$ curl -s -i -X POST "$API/auth/login" -H "Content-Type: application/json" -d '{"email": "ivan_3daa8c@example.com", "password": "WrongPass999"}'
HTTP/1.0 401 Unauthorized
WWW-Authenticate: Bearer
X-Request-ID: 909bf182-f608-4cf8-af38-d697833e1ea4

{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "invalid email or password",
    "requestId": "909bf182-f608-4cf8-af38-d697833e1ea4",
    "timestamp": "2026-12-08T22:35:01Z"
  }
}
```

#### П4 Вход с корректными данными

```text
$ curl -s -i -X POST "$API/auth/login" -H "Content-Type: application/json" -d '{"email": "ivan_3daa8c@example.com", "password": "StrongPass123"}'
HTTP/1.0 200 OK
X-Request-ID: 4fb63078-33f1-49e0-aa4a-6c4444d82fcf

{
  "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJkMzIwZmI5OS0xZTZkLTRjNmItODFiNy0yNzA2NGM0MTQ0YmMiLCJyb2xlIjoidXNlciIsImlzcyI6ImNpdHktaG90ZWxzLWFwaSIsImlhdCI6MTc5Njc2OTMwMiwiZXhwIjoxNzk2NzcyOTAyfQ.5AEh-l5KSD2tZZhcwVR2YqRqWGRtiSSwLjOgNt2LZec",
  "tokenType": "Bearer",
  "expiresIn": 3600
}
```

#### П5 Защищённый эндпоинт без заголовка Authorization

```text
$ curl -s -i -X GET "$API/bookings"
HTTP/1.0 401 Unauthorized
WWW-Authenticate: Bearer
X-Request-ID: ebe8fb67-dcd2-463a-bf97-61d41964a512

{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "authentication required",
    "requestId": "ebe8fb67-dcd2-463a-bf97-61d41964a512",
    "timestamp": "2026-12-08T22:35:02Z"
  }
}
```

#### П6 Повреждённый токен

```text
$ curl -s -i -X GET "$API/bookings" -H "Authorization: Bearer invalid.token"
HTTP/1.0 401 Unauthorized
WWW-Authenticate: Bearer
X-Request-ID: 2497b8cd-b8d5-4372-9490-26aafd6e30b2

{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "invalid or expired token",
    "requestId": "2497b8cd-b8d5-4372-9490-26aafd6e30b2",
    "timestamp": "2026-12-08T22:35:02Z"
  }
}
```

#### П7 Административный эндпоинт с токеном роли user

```text
$ curl -s -i -X POST "$API/hotels" -H "Authorization: Bearer $USER_TOKEN" -H "Content-Type: application/json" -d '{"name": "Отель Бета 3daa8c", "city": "Ялта", "address": "Набережная, 7", "rating": 4.7}'
HTTP/1.0 403 Forbidden
X-Request-ID: 41b7257f-b259-42a4-aa77-35923d4cbc3d

{
  "error": {
    "code": "FORBIDDEN",
    "message": "admin role required",
    "requestId": "41b7257f-b259-42a4-aa77-35923d4cbc3d",
    "timestamp": "2026-12-08T22:35:02Z"
  }
}
```

#### Вход администратора (ADMIN_EMAIL из .env)

```text
$ curl -s -i -X POST "$API/auth/login" -H "Content-Type: application/json" -d '{"email": "admin@hotels.example.com", "password": "[REDACTED]"}'
HTTP/1.0 200 OK
X-Request-ID: abf753e4-4f60-43d1-9722-32fae6392428

{
  "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0NjQwYzAyOC1mZTljLTQ2YjMtYmQ0OC1iZjU2Mzc3YzNhNmMiLCJyb2xlIjoiYWRtaW4iLCJpc3MiOiJjaXR5LWhvdGVscy1hcGkiLCJpYXQiOjE3OTY3NjkzMDIsImV4cCI6MTc5Njc3MjkwMn0.4Z4G8eqMpTa6AErFsFQOPkbVGiro1gC2tSKleVzG0tQ",
  "tokenType": "Bearer",
  "expiresIn": 3600
}
```

#### П8 Тот же эндпоинт с токеном роли admin

```text
$ curl -s -i -X POST "$API/hotels" -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"name": "Отель Бета 3daa8c", "city": "Ялта", "address": "Набережная, 7", "rating": 4.7}'
HTTP/1.0 201 Created
Location: /api/v1/hotels/a7a656b9-e075-4c3d-bd4e-41b5acd49ba0
X-Request-ID: 08b7e9a9-f47b-4a29-bcdc-a056862f5813

{
  "id": "a7a656b9-e075-4c3d-bd4e-41b5acd49ba0",
  "name": "Отель Бета 3daa8c",
  "city": "Ялта",
  "address": "Набережная, 7",
  "rating": 4.7,
  "description": "",
  "createdAt": "2026-12-08T15:35:02.491712-07:00"
}
```

#### Подготовка П9: admin добавляет номер

```text
$ curl -s -i -X POST "$API/hotels/a7a656b9-e075-4c3d-bd4e-41b5acd49ba0/rooms" -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json" -d '{"roomNumber": "201", "category": "LUXE", "pricePerNight": 5200, "capacity": 2}'
HTTP/1.0 201 Created
Location: /api/v1/hotels/a7a656b9-e075-4c3d-bd4e-41b5acd49ba0/rooms
X-Request-ID: 1454f8c6-616a-431b-9560-f34a66ef1bd1

{
  "id": "55a0d27a-f636-40e8-a521-d717b5fa2fb2",
  "hotelId": "a7a656b9-e075-4c3d-bd4e-41b5acd49ba0",
  "roomNumber": "201",
  "category": "LUXE",
  "pricePerNight": 5200.0,
  "status": "AVAILABLE",
  "capacity": 2
}
```

#### Подготовка П9: второй пользователь

```text
$ curl -s -i -X POST "$API/auth/register" -H "Content-Type: application/json" -d '{"fullName": "Ольга Смирнова", "email": "olga_3daa8c@example.com", "password": "StrongPass456"}'
HTTP/1.0 201 Created
Location: /api/v1/users/me
X-Request-ID: 00b2f676-1c85-46a5-b088-ed95d0e89546

{
  "id": "2610bf61-637d-4585-ab34-a2f6dd48676e",
  "fullName": "Ольга Смирнова",
  "email": "olga_3daa8c@example.com",
  "phone": null,
  "role": "user",
  "createdAt": "2026-12-08T15:35:02.886418-07:00"
}
```

#### Подготовка П9: вход второго пользователя

```text
$ curl -s -i -X POST "$API/auth/login" -H "Content-Type: application/json" -d '{"email": "olga_3daa8c@example.com", "password": "StrongPass456"}'
HTTP/1.0 200 OK
X-Request-ID: 530d1156-73a4-45dc-89be-dce3efc82f11

{
  "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIyNjEwYmY2MS02MzdkLTQ1ODUtYWIzNC1hMmY2ZGQ0ODY3NmUiLCJyb2xlIjoidXNlciIsImlzcyI6ImNpdHktaG90ZWxzLWFwaSIsImlhdCI6MTc5Njc2OTMwMywiZXhwIjoxNzk2NzcyOTAzfQ.ZiLhrquzzaakvixVpyOoGFM4gIio-8VsiTMJky1XrK4",
  "tokenType": "Bearer",
  "expiresIn": 3600
}
```

#### Подготовка П9: второй пользователь бронирует номер

```text
$ curl -s -i -X POST "$API/bookings" -H "Authorization: Bearer $OWNER_TOKEN" -H "Content-Type: application/json" -d '{"roomId": "55a0d27a-f636-40e8-a521-d717b5fa2fb2", "checkInDate": "2027-01-07", "checkOutDate": "2027-01-10"}'
HTTP/1.0 201 Created
Location: /api/v1/bookings/d41f13ff-ec8a-4b77-8885-44052e1e41a1
X-Request-ID: d810e6c1-1167-4c61-a52d-63c18aa08d95

{
  "id": "d41f13ff-ec8a-4b77-8885-44052e1e41a1",
  "userId": "2610bf61-637d-4585-ab34-a2f6dd48676e",
  "roomId": "55a0d27a-f636-40e8-a521-d717b5fa2fb2",
  "checkInDate": "2027-01-07",
  "checkOutDate": "2027-01-10",
  "totalCost": 15600.0,
  "status": "CONFIRMED"
}
```

#### П9 Пользователь user читает чужую бронь

```text
$ curl -s -i -X GET "$API/bookings/d41f13ff-ec8a-4b77-8885-44052e1e41a1" -H "Authorization: Bearer $USER_TOKEN"
HTTP/1.0 403 Forbidden
X-Request-ID: 5946abd2-e95e-4202-886c-2492b2e66262

{
  "error": {
    "code": "FORBIDDEN",
    "message": "access denied to another user's booking",
    "requestId": "5946abd2-e95e-4202-886c-2492b2e66262",
    "timestamp": "2026-12-08T22:35:03Z"
  }
}
```

#### П9 Пользователь user отменяет чужую бронь

```text
$ curl -s -i -X POST "$API/bookings/d41f13ff-ec8a-4b77-8885-44052e1e41a1/cancel" -H "Authorization: Bearer $USER_TOKEN"
HTTP/1.0 403 Forbidden
X-Request-ID: 1b6dee74-4708-4232-904e-c633bd56b5bc

{
  "error": {
    "code": "FORBIDDEN",
    "message": "access denied to another user's booking",
    "requestId": "1b6dee74-4708-4232-904e-c633bd56b5bc",
    "timestamp": "2026-12-08T22:35:03Z"
  }
}
```

#### Контроль: admin видит ту же бронь

```text
$ curl -s -i -X GET "$API/bookings/d41f13ff-ec8a-4b77-8885-44052e1e41a1" -H "Authorization: Bearer $ADMIN_TOKEN"
HTTP/1.0 200 OK
X-Request-ID: 5a79f96d-7cb1-4baf-8462-18ac2d12e62c

{
  "id": "d41f13ff-ec8a-4b77-8885-44052e1e41a1",
  "userId": "2610bf61-637d-4585-ab34-a2f6dd48676e",
  "roomId": "55a0d27a-f636-40e8-a521-d717b5fa2fb2",
  "checkInDate": "2027-01-07",
  "checkOutDate": "2027-01-10",
  "totalCost": 15600.0,
  "status": "CONFIRMED"
}
```

#### Пароли, хэши и токены в журнале приложения

```text
$ docker compose logs app | grep -c <пароли|токены|$2b$>
Найдено совпадений: 0
```

## 8. Выводы

Пароли хранятся только как bcrypt-хэши с солью и не попадают в ответы API и журнал.
Сервер выпускает подписанные JWT с идентификатором и ролью пользователя, ключ подписи
берётся из окружения. Один компонент промежуточного ПО проверяет токен и роль для каждого
маршрута, поэтому защищённость маршрута видна в таблице маршрутов, а новый маршрут закрыт по
умолчанию. Проверка владения в сервисном слое не даёт пользователю увидеть или отменить чужую
бронь, а администратору оставляет полный доступ. Ошибки 401 и 403 встроены в единый формат
ЛР8 и описаны в OpenAPI вместе со схемой `bearerAuth`.
