"""Acceptance checks of lab 8 (table 6 of the assignment) against the real Compose stack.

Run from the project root (Docker and .env are required):
    python scripts/verify_lab8.py
Saves docs/evidence/lab8.json and PNG renderings of the real output.
"""
from datetime import date, timedelta
import sys
from uuid import uuid4

from evidence import CONFIG, Recorder, find_log_lines, render

rec = Recorder("lab8")


def main():
    rec.compose("Запуск окружения", "up", "--build", "-d")
    rec.wait_health()
    rec.compose("Тесты HTTP-уровня и модульные тесты (без БД)", "run", "--rm", "--no-deps",
                "-v", "./tests:/app/tests:ro", "app", "python", "-m", "unittest", "discover",
                "-s", "tests", "-v",
                show="docker compose run --rm --no-deps -v ./tests:/app/tests:ro app python -m unittest discover -s tests -v")

    suffix = uuid4().hex[:6]
    _, headers, hotel = rec.http("Подготовка: создать отель", "POST", "/api/v1/hotels", {
        "name": f"Отель Валидация {suffix}", "city": "Симферополь", "address": "ул. Пушкина, 1",
        "rating": 4.5, "description": "Данные для ЛР8"}, expected=201)
    _, _, room = rec.http("Подготовка: добавить номер", "POST", f"/api/v1/hotels/{hotel['id']}/rooms", {
        "roomNumber": "101", "category": "STANDARD", "pricePerNight": 3500, "capacity": 2}, expected=201)

    rec.http("П1 Несколько ошибочных полей", "POST", "/api/v1/hotels",
             {"name": "", "city": "  ", "address": "ул. Ленина, 1", "rating": 7.5},
             expected=400, code="VALIDATION_ERROR")
    tomorrow = date.today() + timedelta(days=10)
    rec.http("П2 Нарушение связи полей", "POST", "/api/v1/bookings", {
        "userId": str(uuid4()), "roomId": room["id"],
        "checkInDate": str(tomorrow + timedelta(days=3)), "checkOutDate": str(tomorrow)},
        expected=400, code="VALIDATION_ERROR")
    rec.http("П3 Неизвестное поле role", "POST", "/api/v1/hotels", {
        "name": "Отель", "city": "Ялта", "address": "Набережная, 5", "role": "admin"},
        expected=400, code="MALFORMED_JSON")
    rec.http("П4 Синтаксически неверный JSON", "POST", "/api/v1/hotels", raw='{"name":',
             expected=400, code="MALFORMED_JSON")
    rec.http("П5 limit=1000", "GET", "/api/v1/hotels?limit=1000", expected=400, code="VALIDATION_ERROR")
    rec.http("П6 id=abc", "GET", "/api/v1/hotels/abc", expected=400, code="VALIDATION_ERROR")
    rec.http("П7 Бизнес-правило: заезд в прошлом", "POST", "/api/v1/bookings", {
        "userId": str(uuid4()), "roomId": room["id"],
        "checkInDate": "2025-01-10", "checkOutDate": "2025-01-12"}, expected=400, code="INVALID_INPUT")
    rec.http("П8 Ресурс не найден", "GET", f"/api/v1/hotels/{uuid4()}", expected=404, code="NOT_FOUND")

    rec.compose("П9 Остановить БД", "stop", "db")
    try:
        _, headers, _ = rec.http("П9 Запрос при остановленной БД", "GET", "/api/v1/hotels?limit=5",
                                 expected=500, code="INTERNAL_ERROR")
        rid = headers["X-Request-ID"]
        logs = rec.run("П9 Журнал приложения", ["docker", "compose", "logs", "--no-color", "app"],
                       show="docker compose logs --no-color app")
        rec.records.pop()  # keep only the lines of this request, not the whole log
        lines = find_log_lines(logs, rid, context=40)
        assert rid in lines and "Traceback" in lines, "request id / stack trace missing in log"
        rec.note("П9 Строки журнала с тем же requestId",
                 f"docker compose logs --no-color app | grep -A40 {rid}", lines)
    finally:
        rec.compose("Запустить БД снова", "start", "db")
    rec.wait_health()

    user, db = CONFIG["DB_USER"], CONFIG["DB_NAME"]
    rec.compose("Очистка тестовых данных", "exec", "-T", "db", "psql", "-U", user, "-d", db, "-c",
                f"DELETE FROM rooms WHERE hotel_id = '{hotel['id']}'; DELETE FROM hotels WHERE id = '{hotel['id']}';")
    rec.records.pop()
    print("ALL LAB 8 CHECKS PASSED")


def build_images():
    r = rec.records
    render(r, ["Тесты HTTP-уровня и модульные тесты (без БД)"], "lab8-tests",
           "ЛР8: запуск тестов (реальный вывод)")
    render(r, ["П1 Несколько ошибочных полей"], "lab8-p1", "ЛР8: П1")
    render(r, ["П3 Неизвестное поле role"], "lab8-p3", "ЛР8: П3")
    render(r, ["П9 Запрос при остановленной БД", "П9 Строки журнала с тем же requestId"],
           "lab8-p9", "ЛР8: П9 — ответ клиенту и журнал сервера", max_lines=45)


if __name__ == "__main__":
    try:
        main()
    finally:
        rec.save()
        if len(rec.records) > 3:
            build_images()
        # free ports 8086/5436 for the next lab; the pgdata volume is kept
        rec.compose("Остановка окружения", "down", expected_exit=None)
        rec.records.pop()
        rec.save()
    sys.exit(0)
