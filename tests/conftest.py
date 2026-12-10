import pytest
from flask_jwt_extended import create_access_token

from auth import hash_password
from models import UserModel, db
from views import app as flask_app


@pytest.fixture()
def app():
    flask_app.config.update(
        TESTING=True,
        JWT_SECRET_KEY="test-ci-secret-key",
    )
    with flask_app.app_context():
        db.create_all()
        yield flask_app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def _create_user_with_token(name: str, role: str) -> tuple[UserModel, dict]:
    user = UserModel(
        name=name,
        password_hash=hash_password("Secret123!"),
        role=role,
    )
    db.session.add(user)
    db.session.commit()
    token = create_access_token(
        identity=str(user.id),
        additional_claims={"roles": [role]},
    )
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def user_account(app):
    return _create_user_with_token("regular_user", "user")


@pytest.fixture()
def other_user_account(app):
    return _create_user_with_token("other_user", "user")


@pytest.fixture()
def auditor_account(app):
    return _create_user_with_token("auditor_user", "auditor")


@pytest.fixture()
def admin_account(app):
    return _create_user_with_token("admin_user", "admin")


@pytest.fixture()
def user_jwt_header(user_account):
    return user_account[1]


@pytest.fixture()
def auditor_jwt_header(auditor_account):
    return auditor_account[1]


@pytest.fixture()
def admin_jwt_header(admin_account):
    return admin_account[1]
