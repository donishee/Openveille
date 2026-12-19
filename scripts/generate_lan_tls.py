#!/usr/bin/env python3
"""
Générateur de certificat TLS auto-signé (SAN IP LAN + localhost) pour OpenVeille V7 — SDAT.
Permet de chiffrer en HTTPS le trafic entre les postes analystes et la tour Windows/Linux
sur le réseau local interne (LAN), sans dépendance externe (`openssl` non requis).

Usage :
  python scripts/generate_lan_tls.py --ip 192.168.1.50 --hostname openveille.sdat.local
"""

import argparse
import datetime
import ipaddress
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def _detect_local_ipv4() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def generate_lan_cert(
    output_dir: Path,
    lan_ip: str = "",
    hostname: str = "openveille.local",
    days: int = 825,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    key_path = output_dir / "server.key"
    cert_path = output_dir / "server.crt"

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "DJ"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Police Nationale - SDAT"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Cellule Cyber & Veille"),
            x509.NameAttribute(NameOID.COMMON_NAME, hostname),
        ]
    )

    san_entries: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.DNSName(hostname),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    detected_ip = lan_ip.strip() or _detect_local_ipv4()
    if detected_ip and detected_ip != "127.0.0.1":
        try:
            san_entries.append(x509.IPAddress(ipaddress.ip_address(detected_ip)))
        except ValueError:
            pass

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Génère un certificat HTTPS LAN auto-signé pour OpenVeille V7.")
    parser.add_argument("--out", default="certs", help="Répertoire de sortie (défaut: certs)")
    parser.add_argument("--ip", default="", help="IP LAN de la tour SDAT (ex: 192.168.1.50)")
    parser.add_argument("--hostname", default="openveille.sdat.local", help="Nom DNS interne (CN/SAN)")
    parser.add_argument("--days", type=int, default=825, help="Validité en jours (défaut: 825)")
    args = parser.parse_args()

    cert_path, key_path = generate_lan_cert(
        Path(args.out), lan_ip=args.ip, hostname=args.hostname, days=args.days
    )
    print(f"[OK] Certificat HTTPS généré : {cert_path}")
    print(f"[OK] Clé privée générée     : {key_path}")
    print("\nLancement HTTPS sur la tour SDAT :")
    print(
        f"  uvicorn app.main:app --host 0.0.0.0 --port 8443 "
        f"--ssl-certfile {cert_path} --ssl-keyfile {key_path}"
    )


if __name__ == "__main__":
    main()
