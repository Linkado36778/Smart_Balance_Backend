"""Configuracao individual de selecao manual (GET/PATCH /user/{user_id}/settings)."""

import pytest

from application.models.application_models import User


def settings_of(response):
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    return body["data"]


def test_get_settings_default_is_false(client, make_user):
    """Teste 12."""
    user = make_user()
    assert settings_of(client.get(f"/user/{user['id']}/settings")) == {"require_manual_food_selection": False}


def test_patch_settings_persists(client, make_user, db):
    """Teste 13: PATCH grava no banco e o GET devolve o valor armazenado."""
    user = make_user()
    url = f"/user/{user['id']}/settings"

    assert settings_of(client.patch(url, json={"require_manual_food_selection": True})) == {
        "require_manual_food_selection": True
    }
    assert settings_of(client.get(url)) == {"require_manual_food_selection": True}
    db.expire_all()
    assert db.get(User, user["id"]).require_manual_food_selection is True

    assert settings_of(client.patch(url, json={"require_manual_food_selection": False})) == {
        "require_manual_food_selection": False
    }
    assert settings_of(client.get(url)) == {"require_manual_food_selection": False}


def test_settings_are_individual(client, make_user):
    first, second = make_user(), make_user()
    client.patch(f"/user/{first['id']}/settings", json={"require_manual_food_selection": True})
    assert settings_of(client.get(f"/user/{second['id']}/settings"))["require_manual_food_selection"] is False


def test_settings_survive_full_user_update(client, make_user):
    """PATCH /update_User (corpo completo do usuario) nao altera a preferencia."""
    user = make_user()
    client.patch(f"/user/{user['id']}/settings", json={"require_manual_food_selection": True})
    response = client.patch(f"/update_User/{user['id']}", json={
        "email": user["email"], "birthdate": "1990-05-17", "weight_kg": 70.0, "height_m": 1.78,
        "sex": "M", "password": user["_password"], "is_active": True,
    })
    assert response.status_code == 200, response.text
    assert settings_of(client.get(f"/user/{user['id']}/settings"))["require_manual_food_selection"] is True


def test_settings_of_unknown_user_return_404(client):
    """Teste 14."""
    assert client.get("/user/999999/settings").status_code == 404
    response = client.patch("/user/999999/settings", json={"require_manual_food_selection": True})
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


@pytest.mark.parametrize(
    "payload",
    [
        {"require_manual_food_selection": "sim"},
        {"require_manual_food_selection": "true"},
        {"require_manual_food_selection": 1},
        {"require_manual_food_selection": None},
        {},
        {"require_manual_food_selection": True, "email": "outro@example.test"},
        {"is_active": False},
    ],
)
def test_invalid_settings_payload_returns_422(client, make_user, payload):
    """Teste 15: somente booleano JSON; nenhum outro campo e aceito."""
    user = make_user()
    response = client.patch(f"/user/{user['id']}/settings", json=payload)
    assert response.status_code == 422, response.text
    assert settings_of(client.get(f"/user/{user['id']}/settings")) == {"require_manual_food_selection": False}
