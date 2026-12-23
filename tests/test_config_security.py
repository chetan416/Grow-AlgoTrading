"""Tests for the mode guard, secret providers, log redaction and secret scanning."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError

from growalgo.config.settings import (
    LIVE_CONFIRMATION_ENV,
    LIVE_CONFIRMATION_PHRASE,
    LiveActivationError,
    Settings,
    assert_mode_permitted,
    live_activation_problems,
)
from growalgo.domain.modes import TradingMode
from growalgo.security.redaction import (
    REDACTED,
    RedactingFilter,
    clear_registered_secrets,
    redact,
    register_secret,
)
from growalgo.security.secret_scan import forbidden_filename, scan_text
from growalgo.security.secrets import (
    EnvSecretProvider,
    KeychainSecretProvider,
    MissingSecretError,
    SecretName,
)

# Obviously fake values used only in tests.
FAKE_SECRET = "zz-test-not-a-real-secret-0001"  # secret-scan: allow


@pytest.fixture(autouse=True)
def _clean_registry() -> Iterator[None]:
    clear_registered_secrets()
    yield
    clear_registered_secrets()


# ---------------------------------------------------------------- modes


def _valid_record(path: Path, **overrides: object) -> Path:
    record: dict[str, object] = {
        "tech_savvy_undertaking_completed": True,
        "static_ip_registered": True,
        "groww_written_answers_archived": True,
        "strategy_validation_passed": True,
        "m13_operational_signoff": True,
        "signed_by": "owner",
        "signed_on": "2027-01-01",
    }
    record.update(overrides)
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


class TestModes:
    def test_default_mode_is_research(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("GROWALGO_MODE", raising=False)
        assert Settings().mode is TradingMode.RESEARCH

    def test_settings_do_not_read_dotenv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / ".env").write_text("GROWALGO_MODE=LIVE\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("GROWALGO_MODE", raising=False)
        assert Settings().mode is TradingMode.RESEARCH

    @pytest.mark.parametrize("mode", [TradingMode.RESEARCH, TradingMode.PAPER])
    def test_non_live_modes_need_no_checks(self, mode: TradingMode) -> None:
        assert live_activation_problems(Settings(mode=mode), environ={}) == []

    def test_live_refused_without_anything(self, tmp_path: Path) -> None:
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=tmp_path / "none.json")
        with pytest.raises(LiveActivationError, match="LIVE mode refused"):
            assert_mode_permitted(settings, environ={})

    def test_live_refused_without_confirmation(self, tmp_path: Path) -> None:
        record = _valid_record(tmp_path / "c.json")
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=record)
        problems = live_activation_problems(settings, environ={})
        assert any(LIVE_CONFIRMATION_ENV in p for p in problems)

    def test_live_refused_with_wrong_phrase(self, tmp_path: Path) -> None:
        record = _valid_record(tmp_path / "c.json")
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=record)
        env = {LIVE_CONFIRMATION_ENV: "yes"}
        assert live_activation_problems(settings, environ=env)

    def test_live_refused_with_incomplete_compliance(self, tmp_path: Path) -> None:
        record = _valid_record(tmp_path / "c.json", static_ip_registered=False)
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=record)
        problems = live_activation_problems(
            settings, environ={LIVE_CONFIRMATION_ENV: LIVE_CONFIRMATION_PHRASE}
        )
        assert problems == ["compliance item not satisfied: static_ip_registered"]

    def test_live_refused_with_malformed_record(self, tmp_path: Path) -> None:
        path = tmp_path / "c.json"
        path.write_text("{not json", encoding="utf-8")
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=path)
        problems = live_activation_problems(
            settings, environ={LIVE_CONFIRMATION_ENV: LIVE_CONFIRMATION_PHRASE}
        )
        assert problems and "invalid" in problems[0]

    def test_live_refused_with_extra_fields(self, tmp_path: Path) -> None:
        record = _valid_record(tmp_path / "c.json", override_all=True)
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=record)
        assert live_activation_problems(
            settings, environ={LIVE_CONFIRMATION_ENV: LIVE_CONFIRMATION_PHRASE}
        )

    def test_live_permitted_only_when_all_conditions_hold(self, tmp_path: Path) -> None:
        record = _valid_record(tmp_path / "c.json")
        settings = Settings(mode=TradingMode.LIVE, compliance_record_path=record)
        assert_mode_permitted(settings, environ={LIVE_CONFIRMATION_ENV: LIVE_CONFIRMATION_PHRASE})


# ---------------------------------------------------------------- secrets


class _MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.store.pop((service, username), None)


class _BrokenKeyring(_MemoryKeyring):
    def get_password(self, service: str, username: str) -> str | None:
        raise KeyringError("locked")


@pytest.fixture
def memory_keyring() -> Iterator[_MemoryKeyring]:
    previous = keyring.get_keyring()
    backend = _MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


class TestSecrets:
    def test_keychain_returns_secretstr(self, memory_keyring: _MemoryKeyring) -> None:
        memory_keyring.set_password("growalgo", "GROWW_API_KEY", FAKE_SECRET)
        value = KeychainSecretProvider().get(SecretName.GROWW_API_KEY)
        assert value.get_secret_value() == FAKE_SECRET
        assert FAKE_SECRET not in repr(value)
        assert FAKE_SECRET not in str(value)

    def test_keychain_missing_secret(self, memory_keyring: _MemoryKeyring) -> None:
        with pytest.raises(MissingSecretError, match="GROWW_API_SECRET not found"):
            KeychainSecretProvider().get(SecretName.GROWW_API_SECRET)

    def test_keychain_backend_failure_is_missing_secret(self) -> None:
        previous = keyring.get_keyring()
        keyring.set_keyring(_BrokenKeyring())
        try:
            with pytest.raises(MissingSecretError, match="keychain unavailable"):
                KeychainSecretProvider().get(SecretName.GROWW_API_KEY)
        finally:
            keyring.set_keyring(previous)

    def test_env_provider(self) -> None:
        provider = EnvSecretProvider({"GROWW_TOTP_SECRET": FAKE_SECRET})
        assert provider.get(SecretName.GROWW_TOTP_SECRET).get_secret_value() == FAKE_SECRET
        with pytest.raises(MissingSecretError):
            provider.get(SecretName.GROWW_API_KEY)

    def test_empty_value_is_missing(self) -> None:
        with pytest.raises(MissingSecretError):
            EnvSecretProvider({"GROWW_API_KEY": ""}).get(SecretName.GROWW_API_KEY)

    def test_loaded_secret_is_redacted_from_logs(self) -> None:
        EnvSecretProvider({"GROWW_API_KEY": FAKE_SECRET}).get(SecretName.GROWW_API_KEY)
        assert FAKE_SECRET not in redact(f"calling api with {FAKE_SECRET}")


# ---------------------------------------------------------------- redaction


class TestRedaction:
    @pytest.mark.parametrize(
        "text",
        [
            "Authorization: Bearer abc.def-ghi_123",
            "api_key=sk_live_1234567890",  # secret-scan: allow
            'access_token: "tok_abcdefghijklmnop"',  # secret-scan: allow
            "totp_secret=JBSWY3DPEHPK3PXP",  # secret-scan: allow
            "hash 0123456789abcdef0123456789abcdef01",
            # Fake JWT assembled at runtime so no source line contains a token.
            "jwt " + ".".join(["eyJhbGciOiJIUzI1NiJ9", "eyJzdWIiOiIxMjM0NSJ9", "c2lnbmF0dXJl"]),
        ],
    )
    def test_patterns_redacted(self, text: str) -> None:
        out = redact(text)
        assert REDACTED in out

    def test_ordinary_text_untouched(self) -> None:
        text = "BUY 10 RELIANCE @ 2950.50 risk=0.5% order_ref=AB12CD34"
        assert redact(text) == text

    def test_registered_secret_redacted_anywhere(self) -> None:
        register_secret("short-but-secret")
        assert redact("x=short-but-secret;") == f"x={REDACTED};"

    def test_tiny_values_not_registered(self) -> None:
        register_secret("ab")
        assert redact("tab cab") == "tab cab"

    def test_logging_filter_redacts_args_and_exceptions(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        register_secret(FAKE_SECRET)
        logger = logging.getLogger("growalgo.test.redaction")
        caplog.handler.addFilter(RedactingFilter())
        with caplog.at_level(logging.INFO, logger=logger.name):
            logger.info("token is %s", FAKE_SECRET)
            try:
                raise ValueError(f"failed with {FAKE_SECRET}")
            except ValueError:
                logger.exception("boom")
        assert FAKE_SECRET not in caplog.text
        assert REDACTED in caplog.text


# ---------------------------------------------------------------- secret scan


class TestSecretScan:
    @pytest.mark.parametrize(
        "line",
        [
            'GROWW_API_SECRET = "abcd1234efgh5678ijkl"',  # secret-scan: allow
            "api_key: ABCDEFGHIJKLMNOPQRST",  # secret-scan: allow
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123",  # secret-scan: allow
            "-----BEGIN RSA PRIVATE KEY-----",  # secret-scan: allow
        ],
    )
    def test_detects_credentials(self, line: str) -> None:
        assert scan_text("config.py", line)

    def test_findings_do_not_contain_values(self) -> None:
        findings = scan_text("x.py", 'api_key = "ABCDEFGHIJKLMNOPQRST"')  # secret-scan: allow
        assert all("ABCDEFGH" not in repr(f) for f in findings)

    @pytest.mark.parametrize(
        "line",
        [
            "GROWW_API_KEY=''",  # empty placeholder, as in .env.example
            "Store GROWW_API_SECRET in the Keychain.",
            "api_key = settings.api_key",
            'token = "abc"',
            'api_key = "ABCDEFGHIJKLMNOPQRST"  # secret-scan: allow',
        ],
    )
    def test_ignores_non_secrets(self, line: str) -> None:
        assert scan_text("x.py", line) == []

    @pytest.mark.parametrize(
        ("path", "blocked"),
        [
            (".env", True),
            ("config/.env", True),
            (".env.local", True),
            (".env.example", False),
            ("certs/server.pem", True),
            ("keys/id.key", True),
            ("src/env.py", False),
            ("docs/environment.md", False),
        ],
    )
    def test_forbidden_filenames(self, path: str, blocked: bool) -> None:
        assert forbidden_filename(path) is blocked
