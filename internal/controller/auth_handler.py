"""Registration, login and the current user."""
from internal.controller.dto import LoginRequest, RegisterRequest, response_dto
from internal.controller.http import AUTHENTICATED, PUBLIC, Request, Response, Router


class AuthHandler:
    def __init__(self, auth_service):
        self.auth = auth_service

    def register(self, router: Router) -> None:
        router.add("POST", "/api/v1/auth/register", self.sign_up, access=PUBLIC)
        router.add("POST", "/api/v1/auth/login", self.login, access=PUBLIC)
        router.add("GET", "/api/v1/users/me", self.me, access=AUTHENTICATED)

    def sign_up(self, request: Request) -> Response:
        data = request.json(RegisterRequest)
        user = self.auth.register(data.fullName, str(data.email), data.password, data.phone)
        return Response(201, response_dto(user), {"Location": "/api/v1/users/me"})

    def login(self, request: Request) -> Response:
        data = request.json(LoginRequest)
        token, ttl = self.auth.login(data.email, data.password)
        return Response(200, {"accessToken": token, "tokenType": "Bearer", "expiresIn": ttl})

    def me(self, request: Request) -> Response:
        return Response(200, response_dto(self.auth.get_user(request.state["principal"].user_id)))
