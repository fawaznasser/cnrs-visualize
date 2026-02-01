import os
import time
from dataclasses import dataclass
from typing import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


DEFAULT_USERS = "admin:admin:admin,analyst:analyst:analyst,viewer:viewer:viewer"


@dataclass
class User:
    username: str
    role: str


def _users_from_env() -> dict[str, tuple[str, str]]:
    raw = os.getenv("APP_USERS", DEFAULT_USERS)
    users: dict[str, tuple[str, str]] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        if len(parts) != 3:
            continue
        username, password, role = parts
        users[username] = (password, role)
    return users


def authenticate_user(username: str, password: str) -> User | None:
    users = _users_from_env()
    if username not in users:
        return None
    expected_password, role = users[username]
    if password != expected_password:
        return None
    return User(username=username, role=role)


def _jwt_secret() -> str:
    return os.getenv("JWT_SECRET", "dev-secret")


def _jwt_algorithm() -> str:
    return os.getenv("JWT_ALGORITHM", "HS256")


def _jwt_expires_minutes() -> int:
    try:
        return int(os.getenv("JWT_EXPIRES_MINUTES", "480"))
    except ValueError:
        return 480


def create_access_token(user: User) -> str:
    now = int(time.time())
    payload = {
        "sub": user.username,
        "role": user.role,
        "iat": now,
        "exp": now + _jwt_expires_minutes() * 60,
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=_jwt_algorithm())


def _dev_bypass_enabled() -> bool:
    return os.getenv("DEV_AUTH_BYPASS", "true").lower() in {"1", "true", "yes"}


def decode_token(token: str) -> User:
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[_jwt_algorithm()])
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    username = payload.get("sub")
    role = payload.get("role")
    if not username or not role:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return User(username=username, role=role)


security = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> User:
    if _dev_bypass_enabled():
        return User(username="dev", role="admin")

    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token")

    return decode_token(credentials.credentials)


def require_role(roles: list[str]) -> Callable:
    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return user

    return dependency