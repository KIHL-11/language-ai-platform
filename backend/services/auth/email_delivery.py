"""Production sign-in email delivery over authenticated, verified-TLS SMTP.

Provider-neutral: Amazon SES, Postmark, Resend and most transactional services
accept SMTP submission. The adapter keeps the existing login architecture
(codes, challenges, sessions, cookies, CSRF): it only implements the mailer
protocol ``send_login_code`` / ``send_security_notice``.

Safety properties:
- TLS is mandatory and verified: implicit TLS (port 465) or STARTTLS that the
  server must offer (port 587). There is no plaintext fallback, certificate and
  host name are always checked, TLS 1.2 is the minimum.
- AUTH happens only inside TLS. Credentials come from the environment or from
  an owner-only secret file, never from arguments; ``repr`` and every error
  message omit them, and nothing logs a code, an address or a password.
- Each send has a bounded timeout. A process-wide rate limit caps outgoing
  messages per minute on top of the per-address throttling in email_login.
- Header injection is refused: CR/LF and non-address characters never reach a
  header.
- Only an https application origin with a public DNS host name (no IP
  literals, no reserved or local names) may use it, so a
  staging origin cannot send real email and production cannot fall back to the
  sandbox outbox (which itself stays limited to local staging origins).

Configuration (all required unless marked optional):
  CLOUD_EMAIL_DELIVERY=smtp
  CLOUD_EMAIL_SMTP_HOST, CLOUD_EMAIL_SMTP_PORT (465 or 587)
  CLOUD_EMAIL_SMTP_TLS          optional: implicit|starttls (default by port)
  CLOUD_EMAIL_SMTP_USERNAME
  CLOUD_EMAIL_SMTP_PASSWORD or CLOUD_EMAIL_SMTP_PASSWORD_FILE (exactly one)
  CLOUD_EMAIL_FROM              sender address on a verified domain
  CLOUD_EMAIL_SMTP_CA_FILE      optional extra trust anchor (private relay)
  CLOUD_EMAIL_SMTP_TIMEOUT      optional seconds, 1-30 (default 10)
  CLOUD_EMAIL_MAX_PER_MINUTE    optional process-wide cap, 1-600 (default 30)
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import smtplib
import ssl
import stat
import threading
import time
from collections import deque
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path
from urllib.parse import urlsplit

LOG = logging.getLogger("language_ai.auth.email_delivery")

DEFAULT_TIMEOUT = 10.0
MAX_TIMEOUT = 30.0
DEFAULT_PER_MINUTE = 30
MAX_PER_MINUTE = 600
# A relay host name or IP literal; never whitespace, CR/LF or URL syntax.
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,252})$")
_ADDRESS = re.compile(
    r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)
_LOCAL_SUFFIXES = (".localhost", ".test", ".local", ".internal", ".invalid", ".example")
_LOCAL_HOSTS = {"localhost"}
_NUMERIC_LABEL = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)")


class EmailDeliveryMisconfigured(ValueError):
    """The SMTP configuration is incomplete or unsafe. Never carries a secret."""


class EmailDeliveryFailed(RuntimeError):
    """A message could not be handed to the relay. Deliberately unspecific."""


class EmailRateLimited(EmailDeliveryFailed):
    """The process-wide sending cap was reached."""


class _RateLimiter:
    def __init__(self, per_minute: int, clock=time.monotonic):
        self.per_minute = per_minute
        self._clock = clock
        self._sent: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            now = self._clock()
            while self._sent and now - self._sent[0] >= 60.0:
                self._sent.popleft()
            if len(self._sent) >= self.per_minute:
                raise EmailRateLimited("Sign-in email sending is temporarily limited")
            self._sent.append(now)


def _read_secret_file(path: str) -> str:
    target = Path(path)
    if not target.is_absolute():
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE must be an absolute path")
    try:
        info = target.lstat()
    except OSError as exc:
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE cannot be read") from exc
    if not stat.S_ISREG(info.st_mode):
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE must be a regular file")
    if info.st_mode & 0o077:
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE must not be readable by group or others")
    if info.st_uid != os.getuid():
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE must belong to the service user")
    value = target.read_text(encoding="utf-8").strip()
    if not value or "\n" in value or "\r" in value:
        raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PASSWORD_FILE must hold exactly one line")
    return value


def _require_public_https_origin(origin: str) -> None:
    parts = urlsplit(origin)
    # Canonicalize: a trailing DNS root dot ("localhost.", "staging.test.") names
    # the same host, so it must not slip past the reserved-name checks.
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or not host:
        raise EmailDeliveryMisconfigured("SMTP delivery requires an https application origin")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
        # WHATWG URL parsing treats a host whose last label is numeric (decimal or
        # 0x-hex) as IPv4 and canonicalizes 127.1, 0177.0.0.1, 0x7f.0.0.1 or
        # 192.168.257 to an address. Such spellings are refused outright instead of
        # being mistaken for DNS names.
        if _NUMERIC_LABEL.fullmatch(host.rsplit(".", 1)[-1]):
            raise EmailDeliveryMisconfigured("SMTP delivery refuses non-canonical numeric origins")
    if address is not None:
        # No IP-literal origins at all: a production origin is a DNS name (public
        # certificate, __Host- cookie), and address encodings (IPv4-mapped,
        # NAT64, IPv4-compatible, ...) make "is this local?" checks bypassable.
        raise EmailDeliveryMisconfigured("SMTP delivery requires a DNS host name origin, not an IP address")
    if host in _LOCAL_HOSTS or host.endswith(_LOCAL_SUFFIXES) or "." not in host:
        raise EmailDeliveryMisconfigured("SMTP delivery is refused for local or reserved origins")


class SmtpMailer:
    """Send sign-in codes and security notices through an authenticated TLS SMTP relay."""

    def __init__(self, *, host: str, port: int, tls: str, username: str, password: str, sender: str,
                 timeout: float = DEFAULT_TIMEOUT, per_minute: int = DEFAULT_PER_MINUTE,
                 ca_file: str | None = None, clock=time.monotonic):
        if not _HOST.fullmatch(host or ""):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_HOST is invalid")
        if port not in (465, 587) and not (1024 <= port <= 65535):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_PORT must be 465, 587 or an unprivileged port")
        if tls not in ("implicit", "starttls"):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_TLS must be implicit or starttls")
        if not username or any(c in username for c in "\r\n"):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_USERNAME is invalid")
        if not password or any(c in password for c in "\r\n"):
            raise EmailDeliveryMisconfigured("The SMTP password is missing or invalid")
        if not _ADDRESS.fullmatch(sender or ""):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_FROM must be a plain email address")
        if not (1.0 <= timeout <= MAX_TIMEOUT):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_TIMEOUT must be between 1 and 30 seconds")
        if not (1 <= per_minute <= MAX_PER_MINUTE):
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_MAX_PER_MINUTE must be between 1 and 600")
        self._host, self._port, self._tls = host, port, tls
        self._username, self.__password = username, password
        self._sender, self._timeout = sender, timeout
        self._context = ssl.create_default_context(cafile=ca_file) if ca_file else ssl.create_default_context()
        self._context.minimum_version = ssl.TLSVersion.TLSv1_2
        self._context.check_hostname = True
        self._context.verify_mode = ssl.CERT_REQUIRED
        self._limiter = _RateLimiter(per_minute, clock)

    def __repr__(self) -> str:  # never expose credentials
        return f"SmtpMailer(host={self._host!r}, port={self._port}, tls={self._tls!r})"

    @classmethod
    def from_environment(cls, origin: str, environ=os.environ) -> "SmtpMailer":
        _require_public_https_origin(origin)
        host = environ.get("CLOUD_EMAIL_SMTP_HOST", "").strip()
        port_text = environ.get("CLOUD_EMAIL_SMTP_PORT", "").strip()
        username = environ.get("CLOUD_EMAIL_SMTP_USERNAME", "").strip()
        sender = environ.get("CLOUD_EMAIL_FROM", "").strip().lower()
        inline = environ.get("CLOUD_EMAIL_SMTP_PASSWORD", "")
        secret_file = environ.get("CLOUD_EMAIL_SMTP_PASSWORD_FILE", "").strip()
        if not host or not port_text or not username or not sender:
            raise EmailDeliveryMisconfigured("Incomplete SMTP configuration")
        if bool(inline) == bool(secret_file):
            raise EmailDeliveryMisconfigured(
                "Set exactly one of CLOUD_EMAIL_SMTP_PASSWORD and CLOUD_EMAIL_SMTP_PASSWORD_FILE")
        password = inline.strip() if inline else _read_secret_file(secret_file)
        try:
            port = int(port_text)
            timeout = float(environ.get("CLOUD_EMAIL_SMTP_TIMEOUT", "").strip() or DEFAULT_TIMEOUT)
            per_minute = int(environ.get("CLOUD_EMAIL_MAX_PER_MINUTE", "").strip() or DEFAULT_PER_MINUTE)
        except ValueError as exc:
            raise EmailDeliveryMisconfigured("Numeric SMTP settings are invalid") from exc
        tls = environ.get("CLOUD_EMAIL_SMTP_TLS", "").strip() or ("implicit" if port == 465 else "starttls")
        ca_file = environ.get("CLOUD_EMAIL_SMTP_CA_FILE", "").strip() or None
        if ca_file and not Path(ca_file).is_absolute():
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_CA_FILE must be an absolute path")
        try:
            return cls(host=host, port=port, tls=tls, username=username, password=password, sender=sender,
                       timeout=timeout, per_minute=per_minute, ca_file=ca_file)
        except (OSError, ssl.SSLError) as exc:
            raise EmailDeliveryMisconfigured("CLOUD_EMAIL_SMTP_CA_FILE cannot be loaded") from exc

    # -------------------------------------------------------------- protocol

    def send_login_code(self, *, email, code, expires_at, purpose="login"):
        from services.auth.email_login import CLAIM_WARNING, CODE_SUBJECTS, format_code

        subject = CODE_SUBJECTS.get(purpose, CODE_SUBJECTS["login"])
        body = ((CLAIM_WARNING if purpose == "claim" else "")
                + f"Your Language AI code: {format_code(code)}\n"
                + f"It expires at {expires_at.astimezone(timezone.utc):%Y-%m-%d %H:%M} UTC.\n\n"
                + "If you did not ask for this code, you can ignore this message.\n")
        self._send(email, subject, body)

    def send_security_notice(self, *, email, kind):
        if not re.fullmatch(r"[a-z0-9-]{1,40}", kind or ""):
            raise EmailDeliveryFailed("Invalid notice kind")
        body = (f"Account security event: {kind}\n"
                "If this was not you, sign in and sign out everywhere, then contact support.\n")
        self._send(email, "Language AI account security notice", body)

    # --------------------------------------------------------------- sending

    def _message(self, recipient: str, subject: str, body: str) -> EmailMessage:
        if not _ADDRESS.fullmatch(recipient or ""):
            raise EmailDeliveryFailed("Invalid recipient")
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = recipient
        message["Subject"] = subject
        message["Date"] = format_datetime(datetime.now(timezone.utc))
        message["Message-ID"] = make_msgid(domain=self._sender.rsplit("@", 1)[1])
        message["Auto-Submitted"] = "auto-generated"
        message.set_content(body)
        return message

    def _send(self, recipient: str, subject: str, body: str) -> None:
        message = self._message(recipient, subject, body)
        self._limiter.acquire()
        try:
            if self._tls == "implicit":
                client = smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout, context=self._context)
            else:
                client = smtplib.SMTP(self._host, self._port, timeout=self._timeout)
            with client:
                client.ehlo()
                if self._tls == "starttls":
                    if not client.has_extn("starttls"):
                        raise EmailDeliveryFailed("The SMTP relay does not offer STARTTLS")
                    client.starttls(context=self._context)
                    client.ehlo()
                client.login(self._username, self.__password)
                refused = client.send_message(message, from_addr=self._sender, to_addrs=[recipient])
                if refused:
                    raise EmailDeliveryFailed("The SMTP relay refused the recipient")
        except EmailDeliveryFailed:
            LOG.warning("Sign-in email delivery refused by policy or relay")
            raise
        except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
            # The class name only: server replies can echo addresses or credentials.
            LOG.warning("Sign-in email delivery failed (%s)", type(exc).__name__)
            raise EmailDeliveryFailed("Sign-in email could not be sent") from None
