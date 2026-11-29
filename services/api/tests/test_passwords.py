from app.accounts import passwords


def test_hash_and_verify():
    h = passwords.hash_password("correct horse battery")
    assert h.startswith("$argon2id$")
    assert passwords.verify_password(h, "correct horse battery")
    assert not passwords.verify_password(h, "wrong")


def test_missing_hash_never_verifies():
    assert not passwords.verify_password(None, "anything")
    # Not even the password behind the dummy hash used for timing.
    assert not passwords.verify_password(None, "not-a-real-password")


def test_garbage_hash_does_not_raise():
    assert not passwords.verify_password("not-a-hash", "x")


def test_current_hashes_do_not_need_rehash():
    assert not passwords.needs_rehash(passwords.hash_password("correct horse battery"))
