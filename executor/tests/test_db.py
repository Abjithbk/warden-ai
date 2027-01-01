from db import normalize_url


def test_adds_psycopg_driver_to_postgresql_url():
    assert normalize_url("postgresql://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"


def test_handles_postgres_scheme():
    assert normalize_url("postgres://u:p@h:5432/db") == "postgresql+psycopg://u:p@h:5432/db"


def test_keeps_url_that_already_has_driver():
    url = "postgresql+psycopg://u:p@h:5432/db"
    assert normalize_url(url) == url


def test_keeps_query_string():
    result = normalize_url("postgresql://u:p@h:5432/db?sslmode=require")
    assert result.endswith("/db?sslmode=require")