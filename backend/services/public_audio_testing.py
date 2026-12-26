"""Opt-in loopback-only public-audio testing gates; disabled by default."""
import hashlib
import ipaddress
import os
import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, UploadFile
from services.config_values import boolean

ENROLLMENT_HASHES = frozenset(x.lower() for x in (
    '12B35566AE3418B91EBB3B495C79FB1DC8A76BD69A96B76B2A07D0380AF5BC11',
    'E73A8173758EDDD7ED9364B55A8409E558B733E551CDB970B7CE3D207EA09019',
    '8BFB503A7D0A0C5DF77F13C5CE5C8582EFAB81AD9CF60DC5A4FC3F8276A41844',
    '234CCF14B462BA4C7189E7ABE87FFE5AA69C53FADAA33926B5CDA6980FE4101B',
))
ROUND_HASHES = frozenset(x.lower() for x in (
    '497A015FE9E9F8386DF44BB716BECA25D85F9EA0119BA521EEFF841A1BACE443',
    'A0E2B9BF66BA4055EB6544E49C31070848522242B2583F07C1252CE22C174997',
    '8C1EC62A010E22B08CB892D6F304CE4ECC1DDFA8F322711899D07D438E2398AF',
    'DBF1AE2612B7C523398DAA217A0AA47CCE4224C4BD9915ACD8A7CC15CCD989F0',
    'F55382E6752AF8713F3E439F8793535EB87068335F08910436E518F469CB9ECB',
    '9AFDB3ACC815237781A353C5434E14942C2191B2059A7E20D40A038987C067E2',
    '123E65A705D44CFDDACC8E1BB567333E1D17142E229A6B1C5718D844A8D77FEB',
    'B1AACCD9092571048665539F23C5AB31A0801F0947A3772F5241FD284FEF828B',
    'D3100C9777ABF4A1607ABF11148FCC9F9B344DCE37B3C852C1FF10C4CF8A9745',
    '2A9BF876335FC28F791846CBD059900F373567703BFA1730A0E05E38CEB2F417',
    '3BB8E6F88226F615ED9D10DA165346767443542BB03190238BD2D3140F262F10',
))


def _testing_flag(name):
    try:
        return boolean(name)
    except ValueError:
        raise HTTPException(503, 'Testing configuration is unavailable.') from None


def enabled():
    return os.getenv('TOGETHER_ENV', '').strip().lower() == 'development' and _testing_flag('TOGETHER_PUBLIC_AUDIO_TESTING')


def diagnostics_enabled():
    return enabled() and _testing_flag('TOGETHER_PUBLIC_AUDIO_DIAGNOSTICS')


def exclusive_mode():
    return enabled() and _testing_flag('TOGETHER_PUBLIC_AUDIO_EXCLUSIVE')


def require_local(request: Request):
    try:
        peer = ipaddress.ip_address(request.client.host)
        host = urlsplit('http://' + request.headers.get('host', '')).hostname
        host_ok = host == 'localhost' or bool(host and ipaddress.ip_address(host).is_loopback)
        if not peer.is_loopback or not host_ok: raise ValueError()
    except (AttributeError, ValueError):
        raise HTTPException(403, 'Local testing access required.') from None


def require_test_key(request: Request, supplied: str | None):
    if not enabled(): raise HTTPException(404, 'Not found.')
    require_local(request)
    key = os.getenv('TOGETHER_PUBLIC_AUDIO_KEY', '')
    if len(key) < 24 or not key.isascii() or not supplied or not supplied.isascii() or not secrets.compare_digest(key, supplied):
        raise HTTPException(403, 'Testing access denied.')


async def require_public_audio(upload: UploadFile, *, enrollment: bool):
    allowed = ENROLLMENT_HASHES if enrollment else ROUND_HASHES
    digest = hashlib.sha256(); size = 0
    try:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            if size > 25 * 1024 * 1024: raise HTTPException(413, 'Test recording is too large.')
            digest.update(chunk)
    finally:
        await upload.seek(0)
    if not size or digest.hexdigest() not in allowed:
        raise HTTPException(422, 'Only the supplied public benchmark WAV files are allowed.')
