import sqlite3

from tests.conftest import run_alembic


def test_upgrade_from_scratch_and_no_model_drift(tmp_path):
    db = tmp_path / "fresh.db"

    assert run_alembic(db, "upgrade", "head").returncode == 0

    result = run_alembic(db, "check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_downgrade_and_upgrade_round_trip(tmp_path):
    db = tmp_path / "roundtrip.db"

    assert run_alembic(db, "upgrade", "head").returncode == 0
    assert run_alembic(db, "downgrade", "a547d0299b4b").returncode == 0
    assert run_alembic(db, "upgrade", "head").returncode == 0


def _seed_old_schema(db):
    assert run_alembic(db, "upgrade", "a547d0299b4b").returncode == 0
    connection = sqlite3.connect(db)

    for user_id in (1, 2, 3):
        connection.execute(
            "INSERT INTO users (id, email, nickname, display_name, "
            "password_hash, is_active, email_verified, is_admin) "
            "VALUES (?, ?, ?, ?, 'x', 1, 0, 0)",
            (user_id, f"u{user_id}@x.test", f"u{user_id}", f"U{user_id}"),
        )

    return connection


def test_migration_merges_duplicate_and_reversed_conversations(tmp_path):
    db = tmp_path / "dupes.db"
    connection = _seed_old_schema(db)

    # (1,2) oraz odwrócone (2,1) — stary schemat dopuszczał oba.
    connection.execute("INSERT INTO conversations (id, user1_id, user2_id) VALUES (10, 1, 2)")
    connection.execute("INSERT INTO conversations (id, user1_id, user2_id) VALUES (11, 2, 1)")
    connection.execute("INSERT INTO conversations (id, user1_id, user2_id) VALUES (12, 3, 1)")
    for conversation_id, sender in ((10, 1), (11, 2), (12, 3)):
        connection.execute(
            "INSERT INTO messages (channel, sender_id, content, conversation_id) "
            "VALUES ('general', ?, 'tresc', ?)",
            (sender, conversation_id),
        )
    connection.execute(
        "INSERT INTO messages (channel, sender_id, content) VALUES ('general', 1, 'publiczna')"
    )
    connection.commit()
    connection.close()

    assert run_alembic(db, "upgrade", "head").returncode == 0

    connection = sqlite3.connect(db)
    pairs = connection.execute(
        "SELECT id, user1_id, user2_id FROM conversations ORDER BY id"
    ).fetchall()
    assert pairs == [(10, 1, 2), (12, 1, 3)]

    # Żadna wiadomość nie zginęła, prywatne mają channel = 'private'.
    assert connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 4
    assert connection.execute(
        "SELECT COUNT(*) FROM messages WHERE conversation_id = 10"
    ).fetchone()[0] == 2
    assert connection.execute(
        "SELECT COUNT(*) FROM messages WHERE channel = 'private' "
        "AND conversation_id IS NOT NULL"
    ).fetchone()[0] == 3
    assert connection.execute(
        "SELECT COUNT(*) FROM messages WHERE channel = 'general' "
        "AND conversation_id IS NULL"
    ).fetchone()[0] == 1


def test_migration_refuses_self_conversation(tmp_path):
    db = tmp_path / "self.db"
    connection = _seed_old_schema(db)
    connection.execute("INSERT INTO conversations (id, user1_id, user2_id) VALUES (1, 1, 1)")
    connection.commit()
    connection.close()

    result = run_alembic(db, "upgrade", "head")

    assert result.returncode != 0
    assert "z samym sobą" in result.stderr

    # Baza została nietknięta (wersja nadal sprzed migracji).
    connection = sqlite3.connect(db)
    version = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    assert version == "a547d0299b4b"
