from fastapi.testclient import TestClient

from app.api.main import create_app
from app.db import Database
from app.models import User
from app.services.auth import issue_access_token


TOKEN_SECRET = "test-session-secret-that-is-at-least-32-chars"


def client_and_token():
    db = Database("sqlite:///:memory:")
    db.create_all()
    app = create_app(
        db,
        bot_token="123:test-token",
        session_secret=TOKEN_SECRET,
    )
    with db.session() as session:
        user = User()
        session.add(user)
        session.flush()
        user_id = user.id

    token, _ = issue_access_token(user_id, TOKEN_SECRET)
    return TestClient(app), token
