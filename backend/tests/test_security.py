from app.risico.security import redact_mapping, redact_url


def test_redacts_headers_tokens_and_email():
    redacted = redact_mapping({
        "Authorization": "Bearer secret-token",
        "Cookie": "session=secret",
        "contact": "person@example.com",
        "nested": {"api_key": "abc"},
    })
    assert redacted["Authorization"] == "[REDACTED]"
    assert redacted["Cookie"] == "[REDACTED]"
    assert redacted["contact"] == "[REDACTED_EMAIL]"
    assert redacted["nested"]["api_key"] == "[REDACTED]"


def test_redacts_signed_url_and_userinfo():
    value = redact_url("https://user:password@example.com/wcs?service=WCS&token=secret&layer=RISICO")
    assert "password" not in value
    assert "secret" not in value
    assert "RISICO" in value
