"""Packs web/extension/dist as a signed CRX3 plus the update.xml Chrome, Edge and Brave read when the AINGEL for Windows
installer sets the extension as required by policy (the way Atalaya ships its extension).

    python pack_crx.py --key KEY.pem --out OUT_DIR --base https://aingel.mapatechstudio.com/downloads/extension

The key fixes the extension id: keep it private and backed up. Without --key a new one is created (new id).
"""

import argparse
import hashlib
import io
import json
import os
import struct
import zipfile

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

HERE = os.path.dirname(os.path.abspath(__file__))


def varint(n):
    out = b""
    while True:
        byte = n & 0x7F
        n >>= 7
        if n:
            out += bytes([byte | 0x80])
        else:
            return out + bytes([byte])


def field(number, data):  # protobuf length-delimited field
    return varint(number << 3 | 2) + varint(len(data)) + data


def load_key(path):
    if os.path.exists(path):
        with open(path, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None), False
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return key, True


def extension_id(public_der):
    return "".join(chr(ord("a") + int(c, 16)) for c in hashlib.sha256(public_der).hexdigest()[:32])


def zip_dir(folder):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(folder):
            for name in sorted(files):
                path = os.path.join(root, name)
                info = zipfile.ZipInfo(os.path.relpath(path, folder).replace(os.sep, "/"), date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(path, "rb") as f:
                    z.writestr(info, f.read())
    return out.getvalue()


def pack(folder, key):
    public_der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    crx_id = hashlib.sha256(public_der).digest()[:16]
    signed_header = field(1, crx_id)  # SignedData { crx_id }
    archive = zip_dir(folder)
    message = b"CRX3 SignedData\x00" + struct.pack("<I", len(signed_header)) + signed_header + archive
    signature = key.sign(message, padding.PKCS1v15(), hashes.SHA256())
    proof = field(1, public_der) + field(2, signature)  # AsymmetricKeyProof
    header = field(2, proof) + field(10000, signed_header)  # CrxFileHeader
    return b"Cr24" + struct.pack("<II", 3, len(header)) + header + archive, extension_id(public_der)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--base", required=True, help="URL of the folder that serves aingel.crx")
    parser.add_argument("--dist", default=os.path.join(HERE, "dist"))
    args = parser.parse_args()
    with open(os.path.join(args.dist, "manifest.json"), encoding="utf-8") as f:
        version = json.load(f)["version"]
    key, created = load_key(args.key)
    crx, ext_id = pack(args.dist, key)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "aingel.crx"), "wb") as f:
        f.write(crx)
    with open(os.path.join(args.out, "update.xml"), "w", encoding="utf-8") as f:
        f.write("<?xml version='1.0' encoding='UTF-8'?>\n"
                "<gupdate xmlns='http://www.google.com/update2/response' protocol='2.0'>\n"
                f"  <app appid='{ext_id}'>\n"
                f"    <updatecheck codebase='{args.base.rstrip('/')}/aingel.crx' version='{version}' />\n"
                "  </app>\n</gupdate>\n")
    print(json.dumps({"id": ext_id, "version": version, "new_key": created}))


if __name__ == "__main__":
    main()
