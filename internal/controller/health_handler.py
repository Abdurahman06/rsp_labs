"""GET /health and /api/v1/health: 200 when PostgreSQL answers, 503 otherwise."""
from internal.controller.http import PUBLIC, Request, Response, Router


class HealthHandler:
    def __init__(self, health_service):
        self.health = health_service

    def register(self, router: Router) -> None:
        router.add("GET", "/health", self.get, access=PUBLIC)
        router.add("GET", "/api/v1/health", self.get, access=PUBLIC)

    def get(self, request: Request) -> Response:
        payload = self.health.get_status()
        return Response(200 if payload["status"] == "ok" else 503, payload)
