"""Acceptance checks of lab 9 (table 5 of the assignment) against the real Compose stack.

Run from the project root (Docker and .env with JWT_SECRET/ADMIN_* are required):
    python scripts/verify_lab9.py
Saves docs/evidence/lab9.json and PNG renderings of the real output.
"""
from datetime import date, timedelta
import re
from uuid import uuid4

from evidence import CONFIG, Recorder, render

rec = Recorder("lab9")
created = {"users": [], "hotel": None}


def main():
    rec.compose("Запуск окружения (миграции 000001 и 000002 применяются автоматически)",
                "up", "--build", "-d")
    rec.wait_health()
    rec.compose("Журнал мигратора", "logs", "--no-color", "migrate")
    rec.compose("Тесты безопасности и валидации (без БД)", "run", "--rm", "--no-deps",
                "-v", "./tests:/app/tests:ro", "app", "python", "-m", "unittest", "discover",
                "-s", "tests", "-v",
                show="docker compose run --rm --no-deps -v ./tests:/app/tests:ro app python -m unittest discover -s tests -v")

    suffix = uuid4().hex[:6]
    user_email, owner_email = f"ivan_{suffix}@example.com", f"olga_{suffix}@example.com"
    _, _, user = rec.http("П1 Регистрация нового пользователя", "POST", "/api/v1/auth/register", {
        "fullName": "Иван Петров", "email": user_email, "password": "StrongPass123"}, expected=201)
    assert not {"password", "passwordHash", "password_hash"} & set(user)
    created["users"].append(user["id"])
    rec.http("П2 Повторная регистрация с тем же email", "POST", "/api/v1/auth/register", {
        "fullName": "Иван Петров", "email": user_email, "password": "StrongPass123"},
        expected=409, code="CONFLICT")
    rec.http("П3 Вход с неверным паролем", "POST", "/api/v1/auth/login", {
        "email": user_email, "password": "WrongPass999"}, expected=401, code="UNAUTHORIZED")
    _, _, login = rec.http("П4 Вход с корректными данными", "POST", "/api/v1/auth/login", {
        "email": user_email, "password": "StrongPass123"}, expected=200)
    user_token = login["accessToken"]
    rec.http("П5 Защищённый эндпоинт без заголовка Authorization", "GET", "/api/v1/bookings",
             expected=401, code="UNAUTHORIZED")
    rec.http("П6 Повреждённый токен", "GET", "/api/v1/bookings", auth_header="Bearer invalid.token",
             expected=401, code="UNAUTHORIZED")
    hotel_body = {"name": f"Отель Бета {suffix}", "city": "Ялта", "address": "Набережная, 7", "rating": 4.7}
    rec.http("П7 Административный эндпоинт с токеном роли user", "POST", "/api/v1/hotels", hotel_body,
             token=user_token, token_name="USER_TOKEN", expected=403, code="FORBIDDEN")
    _, _, admin_login = rec.http("Вход администратора (ADMIN_EMAIL из .env)", "POST", "/api/v1/auth/login", {
        "email": CONFIG["ADMIN_EMAIL"], "password": CONFIG["ADMIN_PASSWORD"]}, expected=200)
    admin_token = admin_login["accessToken"]
    _, _, hotel = rec.http("П8 Тот же эндпоинт с токеном роли admin", "POST", "/api/v1/hotels", hotel_body,
                           token=admin_token, token_name="ADMIN_TOKEN", expected=201)
    created["hotel"] = hotel["id"]
    _, _, room = rec.http("Подготовка П9: admin добавляет номер", "POST", f"/api/v1/hotels/{hotel['id']}/rooms",
                          {"roomNumber": "201", "category": "LUXE", "pricePerNight": 5200, "capacity": 2},
                          token=admin_token, token_name="ADMIN_TOKEN", expected=201)
    _, _, owner = rec.http("Подготовка П9: второй пользователь", "POST", "/api/v1/auth/register", {
        "fullName": "Ольга Смирнова", "email": owner_email, "password": "StrongPass456"}, expected=201)
    created["users"].append(owner["id"])
    _, _, owner_login = rec.http("Подготовка П9: вход второго пользователя", "POST", "/api/v1/auth/login", {
        "email": owner_email, "password": "StrongPass456"}, expected=200)
    start = date.today() + timedelta(days=30)
    _, _, booking = rec.http("Подготовка П9: второй пользователь бронирует номер", "POST", "/api/v1/bookings", {
        "roomId": room["id"], "checkInDate": str(start), "checkOutDate": str(start + timedelta(days=3))},
        token=owner_login["accessToken"], token_name="OWNER_TOKEN", expected=201)
    rec.http("П9 Пользователь user читает чужую бронь", "GET", f"/api/v1/bookings/{booking['id']}",
             token=user_token, token_name="USER_TOKEN", expected=403, code="FORBIDDEN")
    rec.http("П9 Пользователь user отменяет чужую бронь", "POST", f"/api/v1/bookings/{booking['id']}/cancel",
             token=user_token, token_name="USER_TOKEN", expected=403, code="FORBIDDEN")
    rec.http("Контроль: admin видит ту же бронь", "GET", f"/api/v1/bookings/{booking['id']}",
             token=admin_token, token_name="ADMIN_TOKEN", expected=200)

    logs = rec.run("Журнал приложения", ["docker", "compose", "logs", "--no-color", "app"])
    rec.records.pop()
    leaks = [s for s in ("StrongPass123", "StrongPass456", CONFIG["ADMIN_PASSWORD"], user_token[:40])
             if s in logs] + re.findall(r"\$2b\$\d\d\$", logs)
    rec.note("Пароли, хэши и токены в журнале приложения", "docker compose logs app | grep -c <пароли|токены|$2b$>",
             f"Найдено совпадений: {len(leaks)}")
    assert not leaks, "secrets found in application log"
    print("ALL LAB 9 CHECKS PASSED")


def cleanup():
    user, db = CONFIG["DB_USER"], CONFIG["DB_NAME"]
    ids = ",".join(f"'{i}'" for i in created["users"]) or "NULL"
    hotel = f"'{created['hotel']}'" if created["hotel"] else "NULL"
    rec.compose("Очистка тестовых данных", "exec", "-T", "db", "psql", "-U", user, "-d", db, "-c",
                f"DELETE FROM bookings WHERE user_id IN ({ids}); DELETE FROM rooms WHERE hotel_id = {hotel}; "
                f"DELETE FROM hotels WHERE id = {hotel}; DELETE FROM users WHERE id IN ({ids});",
                expected_exit=None)
    rec.records.pop()


def build_images():
    r = rec.records
    render(r, ["Тесты безопасности и валидации (без БД)"], "lab9-tests", "ЛР9: запуск тестов (реальный вывод)")
    render(r, ["П1 Регистрация нового пользователя"], "lab9-p1", "ЛР9: П1")
    render(r, ["П5 Защищённый эндпоинт без заголовка Authorization"], "lab9-p5", "ЛР9: П5")
    render(r, ["П7 Административный эндпоинт с токеном роли user"], "lab9-p7", "ЛР9: П7")
    render(r, ["П9 Пользователь user читает чужую бронь", "П9 Пользователь user отменяет чужую бронь"],
           "lab9-p9", "ЛР9: П9")


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            cleanup()
        finally:
            rec.save()
            if len(rec.records) > 3:
                build_images()
            # free ports 8086/5436 for the next lab; the pgdata volume is kept
            rec.compose("Остановка окружения", "down", expected_exit=None)
            rec.records.pop()
