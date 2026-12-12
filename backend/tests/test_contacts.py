from sqlalchemy import text


def test_search_requires_three_chars_and_escapes_wildcards(alice, make_user):
    make_user("axb_user")
    make_user("a_b_user")

    assert alice.get("/api/contacts/search/ab").status_code == 422
    assert alice.get("/api/contacts/search/%25%25%25").json() == []  # '%%%'

    found = alice.get("/api/contacts/search/a_b").json()
    assert [u["nickname"] for u in found] == ["a_b_user"]  # '_' dosłownie


def test_inactive_users_hidden_and_cannot_be_added(alice, bob, db):
    db.execute(text("UPDATE users SET is_active = 0 WHERE id = :id"), {"id": bob.id})
    db.commit()

    assert alice.get("/api/contacts/search/bob").json() == []
    assert alice.post(f"/api/contacts/{bob.id}").status_code == 404


def test_contacts_are_one_sided(alice, bob):
    alice.add_contact(bob)

    assert [c["user_id"] for c in alice.get("/api/contacts").json()] == [bob.id]
    assert bob.get("/api/contacts").json() == []
