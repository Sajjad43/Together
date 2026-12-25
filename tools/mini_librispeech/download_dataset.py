"""Download the official Mini LibriSpeech dev archive and extract safely."""
from __future__ import annotations
import hashlib
import re
import shutil
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
BASE = 'https://www.openslr.org/resources/31/'
NAME = 'dev-clean-2.tar.gz'
EXPECTED_MD5 = '6d7ab67ac6a1d2c993d050e16d61080d'


def verify_and_extract(archive: Path, destination: Path, expected_md5: str):
    with archive.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'md5').hexdigest()  # Published integrity checksum, not authentication.
    if actual != expected_md5:
        raise ValueError('Archive checksum does not match the published checksum.')
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError('Extraction destination is not empty; refusing to overwrite data.')
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, 'r:gz') as tar:
        members = tar.getmembers()
        if len(members) > 50000 or sum(m.size for m in members) > 2_000_000_000:
            raise ValueError('Archive exceeds extraction safety limits.')
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or '\\' in member.name or ':' in member.name or not (member.isfile() or member.isdir()):
                raise ValueError('Archive contains an unsafe entry.')
            target = destination.joinpath(*path.parts).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError('Archive entry escapes the destination.')
        for member in members:
            target = destination.joinpath(*PurePosixPath(member.name).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise ValueError('Archive entry could not be read.')
                with source, target.open('xb') as output:
                    shutil.copyfileobj(source, output)
    return actual


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    archive = DATA / NAME
    destination = DATA / 'source'
    print('Fetching the official checksum from OpenSLR...', flush=True)
    with urllib.request.urlopen(BASE + 'md5sum.txt', timeout=30) as response:
        checksum_text = response.read(4096).decode('ascii')
    found = re.search(r'^([0-9a-f]{32})\s+\*?dev-clean-2\.tar\.gz\s*$', checksum_text, re.MULTILINE)
    if not found or found.group(1) != EXPECTED_MD5:
        raise ValueError('Official checksum is missing or changed; inspect the source before proceeding.')
    if not archive.exists():
        partial = DATA / (NAME + '.partial')
        if partial.exists():
            raise FileExistsError('A partial archive exists; inspect it before retrying.')
        print('Downloading the 120 MiB dataset from OpenSLR...', flush=True)
        with urllib.request.urlopen(BASE + NAME, timeout=120) as response, partial.open('xb') as output:
            shutil.copyfileobj(response, output)
        partial.rename(archive)
    print(f'Verified published MD5: {verify_and_extract(archive, destination, found.group(1))}', flush=True)
    print(f'Extracted under {destination}')


if __name__ == '__main__':
    main()
