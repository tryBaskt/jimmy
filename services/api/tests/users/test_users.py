import psycopg


def users():
    with psycopg.connect() as conn:
        return conn.execute("SELECT id, email, updated_at > created_at FROM users ORDER BY id").fetchall()


def save(client, email, user="ana"):
    return client.put("/users/me", headers={"x-user-id": user, "x-user-email": email})


def test_saves_each_user_once(client):
    for _ in range(2):
        assert save(client, "ana@example.com").status_code == 204
    save(client, "ben@example.com", user="ben")
    assert users() == [("ana", "ana@example.com", False), ("ben", "ben@example.com", False)]


def test_keeps_up_with_a_new_email_address(client):
    save(client, "ana@example.com")
    save(client, "new@example.com")
    assert users() == [("ana", "new@example.com", True)]


def test_nothing_is_saved_without_a_verified_email_address(client):
    assert client.put("/users/me").status_code == 422
    assert users() == []
