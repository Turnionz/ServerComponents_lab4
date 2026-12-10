import pytest


def test_liveness_timestamp(client):
    response = client.get("/healthz/live")
    assert response.status_code == 200
    assert response.json["status"] == "alive"


@pytest.mark.freeze_time("2026-10-05 12:00:00")
def test_frozen_time_check(client):
    response = client.get("/healthz/live")
    assert response.json["timestamp"].startswith("2026-10-05T12:00:00")


def test_register_and_login_flow(client):
    reg_res = client.post(
        "/register",
        json={"name": "alice", "password": "StrongPassword1"},
    )
    assert reg_res.status_code == 201
    assert reg_res.json["role"] == "user"
    assert "password_hash" not in reg_res.json

    bad_login = client.post(
        "/login",
        json={"name": "alice", "password": "WrongPassword"},
    )
    assert bad_login.status_code == 401

    login_res = client.post(
        "/login",
        json={"name": "alice", "password": "StrongPassword1"},
    )
    assert login_res.status_code == 200
    assert "access_token" in login_res.json


def test_unauthorized_without_token(client):
    response = client.get("/users")
    assert response.status_code == 401


def test_rbac_forbidden_access(client, user_jwt_header):
    response = client.post(
        "/category/global",
        headers=user_jwt_header,
        json={"name": "Global"},
    )
    assert response.status_code == 403
    assert response.json["error"] == "forbidden"


def test_user_cannot_access_foreign_profile_returns_404(
    client,
    user_account,
    other_user_account,
):
    _, user_headers = user_account
    other_user, _ = other_user_account

    response = client.get(f"/user/{other_user.id}", headers=user_headers)
    assert response.status_code == 404


def test_auditor_read_only_access(
    client,
    user_account,
    auditor_jwt_header,
    admin_jwt_header,
):
    user, user_headers = user_account

    cat_res = client.post(
        "/category/global",
        headers=admin_jwt_header,
        json={"name": "Food"},
    )
    assert cat_res.status_code == 201
    cat_id = cat_res.json["id"]

    rec_res = client.post(
        "/record",
        headers=user_headers,
        json={"category_id": cat_id, "amount": 55.0},
    )
    assert rec_res.status_code == 201

    # Auditor може переглядати всіх користувачів та фільтрувати чужі витрати
    users_res = client.get("/users", headers=auditor_jwt_header)
    assert users_res.status_code == 200

    records_res = client.get(
        f"/record?user_id={user.id}",
        headers=auditor_jwt_header,
    )
    assert records_res.status_code == 200
    assert len(records_res.json) == 1

    # Auditor отримує 403 при спробі створити запис
    forbidden_write = client.post(
        "/record",
        headers=auditor_jwt_header,
        json={"user_id": user.id, "category_id": cat_id, "amount": 10.0},
    )
    assert forbidden_write.status_code == 403


def test_admin_can_change_role_and_delete_user(
    client,
    user_account,
    admin_jwt_header,
):
    user, _ = user_account

    role_res = client.patch(
        f"/user/{user.id}/role",
        headers=admin_jwt_header,
        json={"role": "auditor"},
    )
    assert role_res.status_code == 200
    assert role_res.json["role"] == "auditor"

    del_res = client.delete(f"/user/{user.id}", headers=admin_jwt_header)
    assert del_res.status_code == 204
