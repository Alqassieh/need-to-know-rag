import pytest
from pydantic import ValidationError

from needtoknow.config import WEAK_DATABASE_PASSWORDS, Settings


def _url(password: str) -> str:
    auth = f"needtoknow:{password}" if password else "needtoknow"
    return f"postgresql+psycopg://{auth}@db:5432/needtoknow"


@pytest.mark.parametrize("password", sorted(WEAK_DATABASE_PASSWORDS))
def test_prod_refuses_default_database_passwords(password: str) -> None:
    with pytest.raises(ValidationError, match="default/example database password"):
        Settings(app_env="prod", database_url=_url(password))


def test_prod_accepts_a_real_password() -> None:
    settings = Settings(app_env="prod", database_url=_url("Vq7-long-random-value-93ka"))
    assert settings.app_env == "prod"


def test_dev_allows_the_default_password() -> None:
    assert Settings(app_env="dev", database_url=_url("needtoknow")).app_env == "dev"


def test_the_error_does_not_echo_the_password() -> None:
    with pytest.raises(ValidationError) as info:
        Settings(app_env="prod", database_url=_url("change-me"))
    assert "change-me" not in str(info.value)
