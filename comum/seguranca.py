"""
Segurança do canal de controle.

1. TLS (no mínimo TLS 1.2; TLS 1.3 quando os dois lados suportam — RFC 8446)
   cifra todo o tráfego. O agente usa um certificado autoassinado gerado na
   primeira execução (pasta certificados/).

2. Autenticação MÚTUA por desafio-resposta com segredo compartilhado (a senha
   exibida na janela do agente). A senha nunca trafega: cada lado prova que a
   conhece calculando um HMAC-SHA256 sobre dois desafios aleatórios (nonces),
   um escolhido por cada lado. Um "papel" diferente ("controlador"/"agente")
   entra em cada prova para impedir que uma prova seja refletida de volta.

3. Vínculo com o canal (channel binding): a impressão digital SHA-256 do
   certificado TLS entra no HMAC. Se alguém no meio do caminho (MITM)
   apresentar outro certificado, as impressões vistas pelos dois lados diferem,
   as provas não batem e a conexão é derrubada. Por isso o controlador não
   precisa conhecer o certificado do agente de antemão.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import os
import secrets
import socket
import ssl
from pathlib import Path
from typing import Tuple

ROTULO = b"TRABALHO-SO-ADM-REMOTA-v1"
SEM_TLS = "SEM-TLS"
_ALFABETO_SENHA = "abcdefghjkmnpqrstuvwxyz23456789"   # sem caracteres ambíguos (0/o, 1/l/i)


def gerar_senha(grupos: int = 3, tamanho: int = 4) -> str:
    """Senha aleatória de sessão, ex.: 'k7mp-2xq9-hr4d' (~59 bits de entropia)."""
    return "-".join("".join(secrets.choice(_ALFABETO_SENHA) for _ in range(tamanho))
                    for _ in range(grupos))


def novo_desafio() -> str:
    """Nonce de 256 bits em hexadecimal."""
    return secrets.token_hex(32)


def calcular_prova(senha: str, papel: str, desafio_agente: str,
                   desafio_controlador: str, impressao: str) -> str:
    """HMAC-SHA256(senha, ROTULO | papel | desafio_agente | desafio_controlador | impressao_tls)."""
    mensagem = b"|".join([ROTULO, papel.encode(), desafio_agente.encode(),
                          desafio_controlador.encode(), impressao.encode()])
    return hmac.new(senha.encode("utf-8"), mensagem, hashlib.sha256).hexdigest()


def provas_iguais(a: object, b: object) -> bool:
    """Comparação em tempo constante (evita ataque de temporização)."""
    return hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def impressao_digital(der: bytes) -> str:
    """SHA-256 do certificado em DER, formatado como AA:BB:CC:..."""
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def impressao_curta(impressao: str) -> str:
    return impressao if impressao == SEM_TLS else impressao[:23]


def impressao_do_arquivo(caminho_cert: Path) -> str:
    der = ssl.PEM_cert_to_DER_cert(Path(caminho_cert).read_text(encoding="ascii"))
    return impressao_digital(der)


def _nome_dns(nome: str):
    limpo = "".join(c for c in nome if c.isascii() and (c.isalnum() or c in "-.")).strip("-.")
    return limpo or None


def garantir_certificado(pasta: Path) -> Tuple[Path, Path]:
    """Gera (uma única vez) um certificado autoassinado ECDSA P-256 para o agente."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    cert = pasta / "agente_certificado.pem"
    chave = pasta / "agente_chave_privada.pem"
    if cert.exists() and chave.exists():
        return cert, chave

    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError as exc:  # pragma: no cover - depende da instalação
        raise RuntimeError("O pacote 'cryptography' é necessário para gerar o certificado TLS. "
                           "Rode instalar.bat (Windows) ou instalar.sh (Linux).") from exc

    host = socket.gethostname()
    chave_privada = ec.generate_private_key(ec.SECP256R1())
    nome = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, f"Agente Trabalho SO {host}"[:64]),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Trabalho de Sistemas Operacionais"),
    ])
    sans = [x509.DNSName("localhost")]
    dns = _nome_dns(host)
    if dns:
        sans.insert(0, x509.DNSName(dns))
    agora = _dt.datetime.now(_dt.timezone.utc)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave_privada.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - _dt.timedelta(days=1))
        .not_valid_after(agora + _dt.timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(chave_privada, hashes.SHA256())
    )
    pem_chave = chave_privada.private_bytes(serialization.Encoding.PEM,
                                            serialization.PrivateFormat.PKCS8,
                                            serialization.NoEncryption())
    # A chave privada é criada com permissão 600 (só o dono lê) em sistemas POSIX.
    fd = os.open(chave, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as arquivo:
        arquivo.write(pem_chave)
    cert.write_bytes(certificado.public_bytes(serialization.Encoding.PEM))
    return cert, chave


def contexto_servidor(cert: Path, chave: Path) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert), str(chave))
    return ctx


def contexto_cliente() -> ssl.SSLContext:
    """O controlador não valida a cadeia do certificado (é autoassinado):
    a autenticidade do agente é garantida pelo HMAC vinculado à impressão
    digital do certificado (ver docstring do módulo)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx
