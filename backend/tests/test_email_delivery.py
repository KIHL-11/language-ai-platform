"""Production SMTP sign-in delivery: TLS, credentials, failures, rate limit, integration.

A real in-process SMTP relay (threaded, with STARTTLS and implicit TLS on a
self-signed certificate generated for this test run) stands in for the
provider. No real provider, account, credential or email is used.
"""
from __future__ import annotations

import base64
import logging
import os
import socket
import socketserver
import ssl
import subprocess
import threading
import time
from email import message_from_string
from email.policy import default as email_policy
from datetime import datetime, timezone
from pathlib import Path

import pytest

import app as app_module
from services.auth.browser import configure_email_login
from services.auth.email_delivery import (
    EmailDeliveryFailed, EmailDeliveryMisconfigured, EmailRateLimited, SmtpMailer,
)
from services.auth.email_login import EmailLoginService, mailer_from_environment
from services.auth.sessions import COOKIE_NAME, SessionUnavailable
from test_browser_sessions import sessions  # noqa: F401  (fixture)
from test_durable_ai_chunk_candidates import cloud_candidates  # noqa: F401  (fixture)
from test_email_login import CODE_KEY, EMAIL, ORIGIN, _migration, _reset_identities, client, start, verify

SYNTHETIC_USER = "synthetic-smtp-user"
SYNTHETIC_PASSWORD = "synthetic-smtp-password-not-real"
SENDER = "no-reply@mail.learn.example"
EXPIRES = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------ test relay


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    directory = tmp_path_factory.mktemp("smtp-tls")
    key, cert = directory / "relay.key", directory / "relay.crt"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-keyout", str(key),
         "-out", str(cert), "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
        check=True, capture_output=True)
    return cert, key


class _Relay(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, mode, cert, key):
        self.mode = mode
        self.messages: list[dict] = []
        self.events: list[str] = []
        self.tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        self.tls.load_cert_chain(cert, key)
        super().__init__(("127.0.0.1", 0), _Handler)

    def handle_error(self, request, client_address):  # expected TLS refusals in negative tests
        self.events.append("server-error")


class _Handler(socketserver.StreamRequestHandler):
    def setup(self):
        super().setup()
        self.secure = False

    def _wrap(self):
        self.connection = self.request = self.server.tls.wrap_socket(self.request, server_side=True)
        self.rfile = self.connection.makefile("rb")
        self.wfile = self.connection.makefile("wb", buffering=0)
        self.secure = True

    def _say(self, line):
        self.wfile.write((line + "\r\n").encode())

    def handle(self):
        mode = self.server.mode
        if mode == "hang":
            time.sleep(5)
            return
        if mode == "implicit":
            self._wrap()
        self._say("220 relay.test ESMTP")
        envelope = {"tls": self.secure}
        while True:
            raw = self.rfile.readline()
            if not raw:
                return
            line = raw.decode().rstrip("\r\n")
            verb = line.split(" ", 1)[0].upper()
            self.server.events.append(verb if verb != "AUTH" else f"AUTH(tls={self.secure})")
            if verb in ("EHLO", "HELO"):
                extensions = ["250-relay.test"]
                if mode in ("starttls", "auth_fail") and not self.secure:
                    extensions.append("250-STARTTLS")
                if self.secure or mode == "plaintext":
                    extensions.append("250-AUTH PLAIN LOGIN")
                extensions.append("250 8BITMIME")
                for item in extensions:
                    self._say(item)
            elif verb == "STARTTLS":
                self._say("220 ready")
                self._wrap()
                envelope["tls"] = True
            elif verb == "AUTH":
                _, mechanism, *rest = line.split(" ")
                payload = base64.b64decode(rest[0]).split(b"\0") if rest else []
                envelope["auth"] = (payload[1].decode(), payload[2].decode()) if len(payload) == 3 else None
                if mode == "auth_fail" or envelope["auth"] != (SYNTHETIC_USER, SYNTHETIC_PASSWORD):
                    self._say(f"535 5.7.8 authentication failed for {SYNTHETIC_PASSWORD}")
                else:
                    self._say("235 ok")
            elif verb == "MAIL":
                envelope["from"] = line
                self._say("250 ok")
            elif verb == "RCPT":
                envelope["to"] = line
                self._say("250 ok")
            elif verb == "DATA":
                self._say("354 go")
                body = []
                while True:
                    part = self.rfile.readline().decode()
                    if part in (".\r\n", ".\n", ""):
                        break
                    body.append(part)
                envelope["data"] = "".join(body)
                self.server.messages.append(dict(envelope))
                self._say("250 queued")
            elif verb == "QUIT":
                self._say("221 bye")
                return
            else:
                self._say("502 unknown")


@pytest.fixture
def relay(certificate):
    servers = []

    def make(mode="starttls"):
        server = _Relay(mode, *certificate)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.shutdown()
        server.server_close()


def _parsed(message):
    return message_from_string(message["data"], policy=email_policy)


def _mailer(server, certificate, *, tls="starttls", ca=True, host="localhost", **kwargs):
    return SmtpMailer(host=host, port=server.server_address[1], tls=tls, username=SYNTHETIC_USER,
                      password=SYNTHETIC_PASSWORD, sender=SENDER, timeout=kwargs.pop("timeout", 3.0),
                      ca_file=str(certificate[0]) if ca else None, **kwargs)


# ---------------------------------------------------------------- delivery


@pytest.mark.parametrize("mode", ["starttls", "implicit"])
def test_delivers_code_over_verified_tls_with_auth_inside_tls(relay, certificate, mode):
    server = relay(mode)
    mailer = _mailer(server, certificate, tls=mode)
    mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    [message] = server.messages
    assert message["tls"] is True and message["auth"] == (SYNTHETIC_USER, SYNTHETIC_PASSWORD)
    assert "AUTH(tls=False)" not in server.events and "AUTH(tls=True)" in server.events
    assert f"<{SENDER}>" in message["from"] and f"<{EMAIL}>" in message["to"]
    parsed = _parsed(message)
    assert parsed["Subject"] == "Language AI sign-in code" and parsed["To"] == EMAIL and parsed["From"] == SENDER
    assert "Your Language AI code: 123456" in parsed.get_content()
    assert SYNTHETIC_PASSWORD not in message["data"]


def test_long_codes_and_claim_warning_and_security_notice(relay, certificate):
    server = relay()
    mailer = _mailer(server, certificate)
    mailer.send_login_code(email=EMAIL, code="ABCDEFGHJKMN", expires_at=EXPIRES, purpose="claim")
    mailer.send_security_notice(email=EMAIL, kind="email-added")
    claim, notice = server.messages
    claim_text, notice_text = _parsed(claim).get_content(), _parsed(notice).get_content()
    assert "ABCD-EFGH-JKMN" in claim_text and "Never read it out to anyone" in claim_text
    assert "Account security event: email-added" in notice_text
    with pytest.raises(EmailDeliveryFailed):
        mailer.send_security_notice(email=EMAIL, kind="bad\r\nBcc: x@example.com")


def test_refuses_relay_without_starttls_and_never_sends_password_in_plaintext(relay, certificate):
    server = relay("plaintext")
    with pytest.raises(EmailDeliveryFailed, match="does not offer STARTTLS"):
        _mailer(server, certificate).send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    assert not any(event.startswith("AUTH") for event in server.events)
    assert server.messages == []


@pytest.mark.parametrize("case", ["untrusted", "hostname"])
def test_refuses_unverified_certificates_before_auth(relay, certificate, case):
    server = relay()
    mailer = (_mailer(server, certificate, ca=False) if case == "untrusted"
              else _mailer(server, certificate, host="127.0.0.1"))  # certificate is for localhost only
    with pytest.raises(EmailDeliveryFailed, match="could not be sent"):
        mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    assert not any(event.startswith("AUTH") for event in server.events)


def test_times_out_instead_of_hanging(relay, certificate):
    server = relay("hang")
    started = time.monotonic()
    with pytest.raises(EmailDeliveryFailed):
        _mailer(server, certificate, timeout=1.0).send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    assert time.monotonic() - started < 4


def test_unreachable_relay_fails_closed():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    mailer = SmtpMailer(host="localhost", port=port, tls="starttls", username=SYNTHETIC_USER,
                        password=SYNTHETIC_PASSWORD, sender=SENDER, timeout=2.0)
    with pytest.raises(EmailDeliveryFailed):
        mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)


def test_auth_failure_and_logs_never_reveal_password_code_or_address(relay, certificate, caplog):
    server = relay("auth_fail")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(EmailDeliveryFailed) as raised:
        _mailer(server, certificate).send_login_code(email=EMAIL, code="654321", expires_at=EXPIRES)
    text = str(raised.value) + repr(raised.value) + caplog.text
    for secret in (SYNTHETIC_PASSWORD, "654321", EMAIL):
        assert secret not in text
    assert raised.value.__cause__ is None and raised.value.__suppress_context__
    assert SYNTHETIC_PASSWORD not in repr(_mailer(server, certificate))


def test_process_wide_rate_limit(relay, certificate):
    server = relay()
    now = [1000.0]
    mailer = _mailer(server, certificate, per_minute=2, clock=lambda: now[0])
    for _ in range(2):
        mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    with pytest.raises(EmailRateLimited):
        mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    assert len(server.messages) == 2
    now[0] += 60.0
    mailer.send_login_code(email=EMAIL, code="123456", expires_at=EXPIRES)
    assert len(server.messages) == 3


@pytest.mark.parametrize("recipient", ["a@example.com\r\nBcc: victim@example.com", "Name <a@example.com>", ""])
def test_header_injection_is_refused_before_connecting(relay, certificate, recipient):
    server = relay()
    with pytest.raises(EmailDeliveryFailed):
        _mailer(server, certificate).send_login_code(email=recipient, code="123456", expires_at=EXPIRES)
    assert server.events == []


# ------------------------------------------------------------ configuration


def _env(tmp_path, **overrides):
    values = {
        "CLOUD_EMAIL_DELIVERY": "smtp", "CLOUD_EMAIL_SMTP_HOST": "smtp.relay.example.com",
        "CLOUD_EMAIL_SMTP_PORT": "587", "CLOUD_EMAIL_SMTP_USERNAME": SYNTHETIC_USER,
        "CLOUD_EMAIL_SMTP_PASSWORD": SYNTHETIC_PASSWORD, "CLOUD_EMAIL_FROM": SENDER,
    }
    values.update(overrides)
    return {k: v for k, v in values.items() if v is not None}


def test_configuration_is_validated_and_secrets_never_echoed(tmp_path):
    mailer = SmtpMailer.from_environment("https://learn.example.com", _env(tmp_path))
    assert repr(mailer) == "SmtpMailer(host='smtp.relay.example.com', port=587, tls='starttls')"
    assert SmtpMailer.from_environment("https://learn.example.com",
                                       _env(tmp_path, CLOUD_EMAIL_SMTP_PORT="465"))._tls == "implicit"
    # A trailing root dot on a public name and a punycode name stay allowed.
    assert isinstance(SmtpMailer.from_environment("https://xn--bcher-kva.example.com", _env(tmp_path)), SmtpMailer)
    assert isinstance(SmtpMailer.from_environment("https://learn.example.com.", _env(tmp_path)), SmtpMailer)

    bad = [
        ("http://learn.example.com", {}), ("https://localhost", {}), ("https://app.localhost", {}),
        ("https://learn.test", {}), ("https://intranet", {}),
        # Canonical forms of local names and non-global IP literals (Codex P2 4730884085).
        ("https://localhost.", {}), ("https://staging.test.", {}), ("https://app.localhost.", {}),
        ("https://127.0.0.1", {}), ("https://127.0.0.2", {}), ("https://[::1]", {}),
        ("https://10.0.0.5", {}), ("https://192.168.1.10", {}), ("https://169.254.1.1", {}),
        ("https://100.64.0.1", {}), ("https://[fd00::1]", {}), ("https://0.0.0.0", {}),
        # Non-canonical numeric IPv4 spellings browsers resolve to local addresses (Codex P2 4730904738).
        ("https://127.1", {}), ("https://0177.0.0.1", {}), ("https://0x7f.0.0.1", {}),
        ("https://192.168.257", {}), ("https://2130706433", {}), ("https://0x7f000001", {}),
        ("https://8.8.8.010", {}), ("https://127.0.0.1.", {}),
        # No IP-literal origins at all, including public and encoded IPv6 forms.
        ("https://8.8.8.8", {}), ("https://[2001:4860:4860::8888]", {}), ("https://[::ffff:127.0.0.1]", {}),
        ("https://[64:ff9b::7f00:1]", {}), ("https://[::127.0.0.1]", {}), ("https://[fe80::1]", {}),
        # Percent-encoded and non-ASCII spellings browsers decode to local hosts (Codex P2 4730919636).
        ("https://127.0.0.%31", {}), ("https://\uff11\uff12\uff17.\uff10.\uff10.\uff11", {}),
        ("https://staging.%74est", {}), ("https://staging.\uff54\uff45\uff53\uff54", {}),
        ("https://local\u0068ost.", {}), ("https://xn--localhost.test", {}), ("https://exa_mple.com", {}),
        ("https://ex%61mple.com", {}), ("https://b\u00fccher.example.com", {}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_HOST": None}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_PASSWORD": None}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_PASSWORD_FILE": "/run/secrets/smtp"}),  # both set
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_TLS": "none"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_PORT": "25"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_FROM": "Language AI <x@example.com>"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_TIMEOUT": "120"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_MAX_PER_MINUTE": "0"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_HOST": "smtp.example.com\r\nX: y"}),
        ("https://learn.example.com", {"CLOUD_EMAIL_SMTP_CA_FILE": "relative.pem"}),
    ]
    for origin, overrides in bad:
        with pytest.raises(EmailDeliveryMisconfigured) as raised:
            SmtpMailer.from_environment(origin, _env(tmp_path, **overrides))
        assert SYNTHETIC_PASSWORD not in str(raised.value)


def test_password_file_must_be_private(tmp_path):
    secret = tmp_path / "smtp-password"
    secret.write_text(SYNTHETIC_PASSWORD + "\n")
    env = _env(tmp_path, CLOUD_EMAIL_SMTP_PASSWORD=None, CLOUD_EMAIL_SMTP_PASSWORD_FILE=str(secret))
    secret.chmod(0o644)
    with pytest.raises(EmailDeliveryMisconfigured, match="group or others"):
        SmtpMailer.from_environment("https://learn.example.com", env)
    secret.chmod(0o600)
    assert isinstance(SmtpMailer.from_environment("https://learn.example.com", env), SmtpMailer)
    link = tmp_path / "link"
    link.symlink_to(secret)
    with pytest.raises(EmailDeliveryMisconfigured, match="regular file"):
        SmtpMailer.from_environment("https://learn.example.com", {**env, "CLOUD_EMAIL_SMTP_PASSWORD_FILE": str(link)})


def test_mailer_from_environment_production_paths(tmp_path, monkeypatch):
    for key, value in _env(tmp_path).items():
        monkeypatch.setenv(key, value)
    assert isinstance(mailer_from_environment("https://learn.example.com"), SmtpMailer)
    with pytest.raises(SessionUnavailable) as raised:
        mailer_from_environment("https://localhost:8443")  # staging origins cannot send real email
    assert SYNTHETIC_PASSWORD not in str(raised.value)
    # Production can never fall back to the sandbox outbox, staging flag or not.
    monkeypatch.setenv("CLOUD_EMAIL_DELIVERY", "sandbox-directory")
    monkeypatch.setenv("CLOUD_EMAIL_SANDBOX_DIR", str(tmp_path / "outbox"))
    for staging in ("1", None):
        if staging:
            monkeypatch.setenv("LANGUAGE_AI_STAGING", staging)
        else:
            monkeypatch.delenv("LANGUAGE_AI_STAGING", raising=False)
        with pytest.raises(SessionUnavailable):
            mailer_from_environment("https://learn.example.com")
    assert not (tmp_path / "outbox").exists()


# ------------------------------------------------------------- integration


@pytest.fixture
def smtp_login(sessions, relay, certificate):  # noqa: F811
    repo, clock, *_ = sessions
    _reset_identities(repo.dsn)
    for name in ("0009_email_management.down.sql", "0008_account_identity.down.sql", "0007_email_login.down.sql",
                 "0007_email_login.up.sql", "0008_account_identity.up.sql", "0009_email_management.up.sql"):
        _migration(repo.dsn, name)
    server = relay()
    service = EmailLoginService(repo, _mailer(server, certificate), code_key=CODE_KEY)
    configure_email_login(app_module.app, service)
    try:
        yield repo, clock, server, service
    finally:
        if hasattr(app_module.app.state, "email_login_service"):
            delattr(app_module.app.state, "email_login_service")
        _reset_identities(repo.dsn)
        for name in ("0009_email_management.down.sql", "0008_account_identity.down.sql",
                     "0007_email_login.down.sql"):
            _migration(repo.dsn, name)


def _code_from(server):
    data = _parsed(server.messages[-1]).get_content()
    return data.split("Your Language AI code: ", 1)[1].split("\n", 1)[0].strip()


def test_end_to_end_sign_in_through_smtp_relay(smtp_login):
    repo, clock, server, _ = smtp_login
    browser = client()
    started = start(browser)
    assert started.status_code == 202
    code = _code_from(server)
    assert code not in started.text
    verified = verify(browser, started.json()["challenge_id"], code)
    assert verified.status_code == 200 and browser.cookies.get(COOKIE_NAME)
    assert browser.get("/api/account/me").json()["email"] == EMAIL
    # Per-address throttling from the existing service still applies before SMTP.
    again = start(client())
    assert again.status_code == 429 and len(server.messages) == 1


def test_relay_outage_returns_503_and_leaves_no_usable_code(smtp_login):
    repo, clock, server, service = smtp_login
    server.mode = "auth_fail"
    browser = client()
    failed = start(browser)
    assert failed.status_code == 503
    assert SYNTHETIC_PASSWORD not in failed.text and EMAIL not in failed.text
    import psycopg
    with psycopg.connect(repo.dsn) as connection:
        open_codes = connection.execute(
            "SELECT count(*) FROM cloud_email_login_challenges WHERE email=%s AND closed_at IS NULL", (EMAIL,)
        ).fetchone()[0]
    assert open_codes == 0
