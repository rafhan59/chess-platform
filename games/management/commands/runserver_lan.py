"""runserver for playing over your own Wi-Fi, with voice chat.

    python manage.py runserver_lan

Browsers only give a page the microphone over https (or on localhost). This serves the same
site twice from one process: http on 0.0.0.0:8000 as before, and https on port 8443 with a
certificate it makes itself. Nobody vouches for that certificate, so each device shows a
warning the first time. For testing at home only: a public site gets a real certificate.
"""
import datetime
import ipaddress
import os
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from daphne.management.commands.runserver import Command as RunserverCommand
from django.conf import settings

CERT_DIR = settings.BASE_DIR / ".certs"
VALID_DAYS = 365


class Command(RunserverCommand):
    help = "Run the site on your Wi-Fi over http and https, so voice chat works on other devices."
    default_addr = "0.0.0.0"

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument("--https-port", type=int, default=8443)

    def inner_run(self, *args, **options):
        port = options["https_port"]
        hosts = certificate_hosts()
        cert, key = ensure_certificate(hosts)
        settings.LOCAL_HTTPS_PORT = port  # the game page links to it from http
        tls = f"ssl:port={port}:interface={_escape(self.addr)}:privateKey={_escape(key)}:certKey={_escape(cert)}"
        plain_server = self.server_cls

        def server_cls(endpoints, **kwargs):
            return plain_server(endpoints=[*endpoints, tls], **kwargs)
        self.server_cls = server_cls
        for host in hosts:
            self.stdout.write(f"With voice chat: https://{host}:{port}/")
        super().inner_run(*args, **options)


def _escape(value):
    """Twisted endpoint strings use ':' and '\\' themselves (think of C:\\...)."""
    return str(value).replace("\\", "\\\\").replace(":", "\\:")


def certificate_hosts():
    """localhost, this computer's Wi-Fi address and the names in ALLOWED_HOSTS."""
    hosts = ["localhost", "127.0.0.1"]
    hosts += [h for h in settings.ALLOWED_HOSTS if h != "*" and not h.startswith(("[", "."))]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # sends nothing; only picks the outgoing address
            hosts.append(s.getsockname()[0])
    except OSError:
        pass
    return list(dict.fromkeys(hosts))


def _san(host):
    try:
        return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        return x509.DNSName(host)


def ensure_certificate(hosts, folder=CERT_DIR):
    """Return (certificate path, key path), reusing the last one while it still fits: a new
    certificate means a new warning on every device."""
    cert_path, key_path = folder / "lan.crt", folder / "lan.key"
    now = datetime.datetime.now(datetime.timezone.utc)
    names = [_san(h) for h in hosts]
    if cert_path.exists() and key_path.exists():
        old = x509.load_pem_x509_certificate(cert_path.read_bytes())
        covered = old.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if old.not_valid_after_utc > now + datetime.timedelta(days=7) and all(n in covered for n in names):
            return cert_path, key_path

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Chessly on this Wi-Fi")])
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    folder.mkdir(exist_ok=True)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path
