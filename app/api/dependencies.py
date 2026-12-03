from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.models import User
from app.services.auth import InvalidTelegramAuth, decode_access_token


bearer = HTTPBearer(auto_error=True)


def get_database(request: Request):
    return request.app.state.db


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> User:
    try:
        user_id = decode_access_token(credentials.credentials, request.app.state.token_secret)
    except InvalidTelegramAuth as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    with request.app.state.db.session() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="Unknown account")
        return user
