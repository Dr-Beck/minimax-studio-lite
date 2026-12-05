"""Verify publisher-signed update metadata using Windows CNG."""
import base64
import ctypes
import hashlib
import json
import re
import struct
from urllib.parse import urlsplit

ALGORITHM = 'RSA-3072-PKCS1v15-SHA256'
REPOSITORY = 'Dr-Beck/minimax-studio-lite'
LATEST_URL = 'https://github.com/' + REPOSITORY + '/releases/latest/download/studio-update.json'
# Publisher supplies the public key before release. Never accept a key from the
# downloaded envelope or from user settings. Empty means fail closed.
PINNED_KEYS = {'minimax-release-2026-01': {
    'modulus': 'ytjsQCFdhie8ZogwOUqxcmzj2rslLpakzT6FYVc+8jpl+LI6DOjtNABhX528ZVUKoyYS5OZNZQl4O67zNlyXJKGzjuyq56Bbc/fEj74dB7Wcdhgs/OL8ZA+Y1wq42ur0gFlWv2B6Nf9tu/04uqnMZP45eTaxZt8yBq4JsCZNT6g94CzTMUnbHhVV00p/hgYs4s5IpC0LvxsGZoQEeRpepE4lVFPUUHHVmK4vHA/AdqHeXQ/VnZIUmRDcLFw2F8swEchar3sXNsyyo3IOij6rdLAQooqOn9nhwDRH0TPrJ42We2x27TrOEyFajCwF2wmu3Zp260NHsQZnSYrOfVRaYxa2Lw+g67JjUfgHs5wVdWEeEJaDOtmGosCqZ01yVmj3e6EjjEECRCQJRuR9i/xIKEAP6/kXVxZhC6QpZVI3F4ndQzeNTjFTQ5QjshPAWhHspQ76hH7GHUffUSGAxcN1/X4Rwz+IIbuWjRWFNHYp1h8Fq2XCAwrwRq7R+Jsy8sKl',
    'exponent': 'AQAB',
}}
_DIGEST_LIMIT = 1024 * 1024


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Повторяющееся поле манифеста обновления.')
        result[key] = value
    return result


def _json(raw):
    return json.loads(raw.decode('utf-8'), object_pairs_hook=_object)


def _base64(value, maximum):
    if not isinstance(value, str) or len(value) > maximum * 2:
        raise ValueError('Некорректное поле подписи обновления.')
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError('Некорректное поле подписи обновления.') from exc
    if len(decoded) > maximum:
        raise ValueError('Слишком большое поле манифеста.')
    return decoded


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,6}\.[0-9]{1,6}', value):
        raise ValueError('Некорректная версия обновления.')
    return tuple(map(int, value.split('.')))


def verify_rsa_cng(modulus, exponent, signature, data):
    if len(modulus) != 384 or not exponent or len(exponent) > 8 or len(signature) != 384:
        raise ValueError('Некорректный ключ или подпись обновления.')
    from ctypes import wintypes
    class Padding(ctypes.Structure):
        _fields_ = [('algorithm', wintypes.LPCWSTR)]
    bcrypt = ctypes.WinDLL('bcrypt', use_last_error=True)
    handle, key = wintypes.HANDLE(), wintypes.HANDLE()
    bcrypt.BCryptOpenAlgorithmProvider.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.ULONG]
    bcrypt.BCryptImportKeyPair.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
    bcrypt.BCryptVerifySignature.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
    bcrypt.BCryptDestroyKey.argtypes = [wintypes.HANDLE]
    bcrypt.BCryptCloseAlgorithmProvider.argtypes = [wintypes.HANDLE, wintypes.ULONG]
    blob = struct.pack('<6I', 0x31415352, 3072, len(exponent), len(modulus), 0, 0) + exponent + modulus
    blob_buffer = ctypes.create_string_buffer(blob)
    digest = hashlib.sha256(data).digest()
    digest_buffer, signature_buffer = ctypes.create_string_buffer(digest), ctypes.create_string_buffer(signature)
    def checked(status):
        if status != 0:
            raise ValueError('Не удалось проверить подпись издателя.')
    try:
        checked(bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(handle), 'RSA', None, 0))
        checked(bcrypt.BCryptImportKeyPair(handle, None, 'RSAPUBLICBLOB', ctypes.byref(key), blob_buffer, len(blob), 0))
        padding = Padding('SHA256')
        checked(bcrypt.BCryptVerifySignature(key, ctypes.byref(padding), digest_buffer, len(digest), signature_buffer, len(signature), 2))
    finally:
        if key: bcrypt.BCryptDestroyKey(key)
        if handle: bcrypt.BCryptCloseAlgorithmProvider(handle, 0)


def validate(raw, *, current_version, edition, keys=None):
    """Return verified payload; keys override is reserved for isolated tests."""
    if len(raw) > _DIGEST_LIMIT:
        raise ValueError('Манифест обновления слишком велик.')
    envelope = _json(raw)
    if not isinstance(envelope, dict) or set(envelope) != {'schema', 'algorithm', 'key_id', 'payload', 'signature'} or envelope['schema'] != 1 or envelope['algorithm'] != ALGORITHM:
        raise ValueError('Неизвестный формат подписи обновления.')
    trusted = PINNED_KEYS if keys is None else keys
    key = trusted.get(envelope['key_id']) if isinstance(envelope['key_id'], str) else None
    if not isinstance(key, dict):
        raise ValueError('Неизвестный ключ издателя.')
    data = _base64(envelope['payload'], _DIGEST_LIMIT)
    verify_rsa_cng(_base64(key['modulus'], 384), _base64(key['exponent'], 8), _base64(envelope['signature'], 384), data)
    payload = _json(data)
    if not isinstance(payload, dict) or set(payload) != {'schema','product','version','minimum_version','editions','archive'} or payload['schema'] != 1 or payload['product'] != 'MiniMax Studio':
        raise ValueError('Неизвестный формат обновления Studio.')
    if edition not in ('full', 'lite') or not isinstance(payload['editions'], list) or not payload['editions'] or any(x not in ('full','lite') for x in payload['editions']) or edition not in payload['editions']:
        raise ValueError('Обновление предназначено для другой редакции Studio.')
    current, target, minimum = _version(current_version), _version(payload['version']), _version(payload['minimum_version'])
    if minimum > target or (target > current and minimum > current):
        raise ValueError('Версия обновления несовместима с установленной Studio.')
    archive = payload['archive']
    if not isinstance(archive, dict) or set(archive) != {'url','bytes','sha256'} or type(archive['bytes']) is not int or not 0 < archive['bytes'] <= 10 * 1024**3 or not isinstance(archive['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', archive['sha256']):
        raise ValueError('Некорректное описание архива обновления.')
    url = archive['url']
    if not isinstance(url, str): raise ValueError('Некорректный адрес обновления.')
    parts = urlsplit(url)
    prefix = '/' + REPOSITORY + '/releases/download/'
    tail = parts.path[len(prefix):] if parts.path.startswith(prefix) else ''
    if parts.scheme != 'https' or parts.netloc != 'github.com' or parts.query or parts.fragment or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.zip', tail):
        raise ValueError('Архив находится вне доверенного выпуска Studio.')
    return payload
