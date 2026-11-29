"""Provision a dedicated TLS identity for the configured home LAN address."""

import ipaddress
import os
from pathlib import Path
import subprocess
import sys
import tempfile


TLS_DIR = Path("/run/dusty-tls")
IDENTITY = TLS_DIR / "identity"


def lan_address(value):
    address = ipaddress.IPv4Address(value)
    if not any(address in ipaddress.IPv4Network(net) for net in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Choose the private IPv4 address of your Docker host.")
    return str(address)


def openssl(*args):
    subprocess.run(["openssl", *args], check=True, stdout=subprocess.DEVNULL)


def check_identity(ip):
    openssl("verify", "-CAfile", IDENTITY / "ca.crt", "-purpose", "sslserver",
            "-verify_ip", ip, IDENTITY / "server.crt")


def provision(ip):
    ip = lan_address(ip)
    os.umask(0o077)
    if IDENTITY.exists():
        check_identity(ip)
        return
    with tempfile.TemporaryDirectory(dir="/dev/shm") as ram, tempfile.TemporaryDirectory(dir=TLS_DIR) as stage:
        ca_key = Path(ram) / "ca.key"
        certs = Path(stage) / "identity"
        certs.mkdir()
        ca = certs / "ca.crt"
        key = certs / "server.key"
        csr = Path(ram) / "server.csr"
        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc",
                "-keyout", ca_key, "-out", ca, "-days", "730", "-sha256", "-subj", "/CN=Dusty LAN",
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-noenc",
                "-keyout", key, "-out", csr, "-subj", f"/CN={ip}")
        extensions = Path(ram) / "server.ext"
        extensions.write_text(f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                              f"extendedKeyUsage=serverAuth\nsubjectAltName=IP:{ip}\n")
        openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAserial", Path(ram) / "serial",
                "-CAcreateserial", "-days", "365", "-sha256", "-extfile", extensions, "-out", certs / "server.crt")
        openssl("x509", "-in", ca, "-outform", "DER", "-out", certs / "Dusty-LAN.cer")
        certs.rename(IDENTITY)
    check_identity(ip)


if __name__ == "__main__":
    provision(sys.argv[1])
