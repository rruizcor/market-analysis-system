"""Password hashing, token handling, and the user repository contract."""
from __future__ import annotations

from datetime import timedelta

import pytest

from config.settings import Settings
from src.auth.passwords import hash_password, verify_password
from src.auth.tokens import InvalidTokenError, create_access_token, decode_access_token
from src.models.users import User, UserAccount, UserRole
from src.services.users import EmailAlreadyRegisteredError, UserRepository


@pytest.fixture
def auth_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        jwt_secret_key="a" * 48,
        access_token_expire_minutes=30,
    )


def make_user(**overrides: object) -> User:
    defaults: dict[str, object] = {
        "email": "buyer@example.com",
        "display_name": "Test Buyer",
        "roles": [UserRole.BUYER],
    }
    defaults.update(overrides)
    return User(**defaults)  # type: ignore[arg-type]


class TestPasswordHashing:
    def test_hash_then_verify(self) -> None:
        stored = hash_password("correct horse battery staple")
        assert verify_password("correct horse battery staple", stored)

    def test_wrong_password_is_rejected(self) -> None:
        assert not verify_password("wrong", hash_password("right password"))

    def test_hash_is_salted(self) -> None:
        """Two identical passwords must not produce the same hash."""
        assert hash_password("same password") != hash_password("same password")

    def test_hash_does_not_contain_the_password(self) -> None:
        assert "hunter2hunter2" not in hash_password("hunter2hunter2")

    def test_long_passwords_are_not_truncated(self) -> None:
        """bcrypt ignores bytes past 72; pre-hashing must stop that collapsing.

        Without the SHA-256 pre-hash, these two passwords share their first 72
        bytes and would authenticate each other's accounts.
        """
        base = "x" * 72
        stored = hash_password(base + "AAAA")
        assert verify_password(base + "AAAA", stored)
        assert not verify_password(base + "BBBB", stored)

    def test_unicode_passwords_work(self) -> None:
        stored = hash_password("正しい馬バッテリーステープル")
        assert verify_password("正しい馬バッテリーステープル", stored)

    def test_empty_password_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="must not be empty"):
            hash_password("")

    def test_verify_handles_a_corrupt_hash(self) -> None:
        """A damaged row must deny access, not raise a 500."""
        assert not verify_password("anything", "not-a-bcrypt-hash")

    def test_verify_rejects_empty_input(self) -> None:
        assert not verify_password("", hash_password("something"))


class TestTokens:
    def test_round_trip(self, auth_settings: Settings) -> None:
        user = make_user()
        payload = decode_access_token(create_access_token(user, auth_settings), auth_settings)
        assert payload.sub == user.id
        assert payload.roles == [UserRole.BUYER]

    def test_roles_are_carried(self, auth_settings: Settings) -> None:
        user = make_user(roles=[UserRole.BUYER, UserRole.SELLER])
        payload = decode_access_token(create_access_token(user, auth_settings), auth_settings)
        assert set(payload.roles) == {UserRole.BUYER, UserRole.SELLER}

    def test_tokens_are_unique_per_issue(self, auth_settings: Settings) -> None:
        """A jti per token is what makes individual revocation possible later."""
        user = make_user()
        first = decode_access_token(create_access_token(user, auth_settings), auth_settings)
        second = decode_access_token(create_access_token(user, auth_settings), auth_settings)
        assert first.jti != second.jti

    def test_expired_token_is_rejected(self, auth_settings: Settings) -> None:
        token = create_access_token(
            make_user(), auth_settings, expires_in=timedelta(seconds=-1)
        )
        with pytest.raises(InvalidTokenError, match="expired"):
            decode_access_token(token, auth_settings)

    def test_token_signed_with_another_key_is_rejected(self, auth_settings: Settings) -> None:
        token = create_access_token(make_user(), auth_settings)
        attacker = auth_settings.model_copy(update={"jwt_secret_key": "b" * 48})
        with pytest.raises(InvalidTokenError):
            decode_access_token(token, attacker)

    def test_garbage_is_rejected(self, auth_settings: Settings) -> None:
        with pytest.raises(InvalidTokenError):
            decode_access_token("not.a.token", auth_settings)

    def test_unsigned_token_is_rejected(self, auth_settings: Settings) -> None:
        """An 'alg: none' token must never be accepted."""
        import jwt as pyjwt

        forged = pyjwt.encode({"sub": "someone"}, key="", algorithm="none")
        with pytest.raises(InvalidTokenError):
            decode_access_token(forged, auth_settings)


class TestUserModel:
    def test_email_is_normalized(self) -> None:
        assert make_user(email="  Buyer@Example.COM ").email == "buyer@example.com"

    def test_roles_are_deduplicated(self) -> None:
        user = make_user(roles=[UserRole.BUYER, UserRole.BUYER])
        assert user.roles == [UserRole.BUYER]

    def test_a_user_needs_a_role(self) -> None:
        with pytest.raises(ValueError, match="at least one role"):
            make_user(roles=[])

    def test_has_role(self) -> None:
        user = make_user(roles=[UserRole.SELLER])
        assert user.has_role(UserRole.SELLER)
        assert not user.has_role(UserRole.BUYER)

    def test_public_user_carries_no_secret(self) -> None:
        """User is a response model — a hash must not be able to ride along."""
        assert "password_hash" not in make_user().model_dump()


class TestUserRepositoryContract:
    """Runs against both the in-memory and SQL implementations."""

    @staticmethod
    def _account(email: str = "buyer@example.com", **overrides: object) -> UserAccount:
        return UserAccount(
            user=make_user(email=email, **overrides),
            password_hash=hash_password("a good long password"),
        )

    async def test_add_then_get(self, user_repo: UserRepository) -> None:
        stored = await user_repo.add(self._account())
        assert await user_repo.get(stored.id) == stored

    async def test_unknown_id_is_none(self, user_repo: UserRepository) -> None:
        assert await user_repo.get("ghost") is None

    async def test_lookup_by_email(self, user_repo: UserRepository) -> None:
        account = self._account()
        await user_repo.add(account)
        found = await user_repo.get_account_by_email("buyer@example.com")
        assert found is not None
        assert found.user.id == account.user.id

    async def test_email_lookup_is_case_insensitive(self, user_repo: UserRepository) -> None:
        await user_repo.add(self._account())
        assert await user_repo.get_account_by_email("BUYER@EXAMPLE.COM") is not None

    async def test_unknown_email_is_none(self, user_repo: UserRepository) -> None:
        assert await user_repo.get_account_by_email("nobody@example.com") is None

    async def test_duplicate_email_is_rejected(self, user_repo: UserRepository) -> None:
        await user_repo.add(self._account())
        with pytest.raises(EmailAlreadyRegisteredError):
            await user_repo.add(self._account())

    async def test_password_hash_survives_the_round_trip(
        self, user_repo: UserRepository
    ) -> None:
        account = self._account()
        await user_repo.add(account)
        found = await user_repo.get_account_by_email(account.user.email)
        assert found is not None
        assert verify_password("a good long password", found.password_hash)

    async def test_roles_survive_the_round_trip(self, user_repo: UserRepository) -> None:
        account = self._account(roles=[UserRole.BUYER, UserRole.SELLER])
        await user_repo.add(account)
        stored = await user_repo.get(account.user.id)
        assert stored is not None
        assert set(stored.roles) == {UserRole.BUYER, UserRole.SELLER}

    async def test_get_returns_no_hash(self, user_repo: UserRepository) -> None:
        """The plain get() path must not be able to leak credentials."""
        account = self._account()
        await user_repo.add(account)
        stored = await user_repo.get(account.user.id)
        assert stored is not None
        assert "password_hash" not in stored.model_dump()


class TestProductionStartupGuard:
    def test_default_secret_is_flagged(self) -> None:
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        assert any("JWT_SECRET_KEY" in problem for problem in settings.get_insecure_defaults())

    def test_short_secret_is_flagged(self) -> None:
        settings = Settings(_env_file=None, jwt_secret_key="short")  # type: ignore[call-arg]
        assert any("shorter than" in problem for problem in settings.get_insecure_defaults())

    def test_memory_persistence_is_flagged(self) -> None:
        settings = Settings(_env_file=None, jwt_secret_key="a" * 48)  # type: ignore[call-arg]
        assert any("PERSISTENCE" in problem for problem in settings.get_insecure_defaults())

    def test_simulated_payments_are_flagged(self) -> None:
        """Shipping with the simulator would take orders and move no money."""
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None, jwt_secret_key="a" * 48, persistence="database"
        )
        assert any("PAYMENT_PROVIDER" in problem for problem in settings.get_insecure_defaults())

    def test_a_properly_configured_production_setup_is_clean(self) -> None:
        settings = Settings(  # type: ignore[call-arg]
            _env_file=None,
            app_env="production",
            jwt_secret_key="a" * 48,
            persistence="database",
            payment_provider="stripe",
        )
        assert settings.is_production()
        assert settings.get_insecure_defaults() == []
