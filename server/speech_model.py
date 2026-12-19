"""Install one pinned multilingual Whisper model at build time. No runtime downloads."""
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

DIRECTORY = Path(os.environ.get('KMAY_WHISPER_MODEL', '~/.cache/kmay/whisper-base')).expanduser()
REVISION = 'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'
FILES = {
    'config.json': '56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a',
    'model.bin': 'd01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9',
    'tokenizer.json': 'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab',
    'vocabulary.txt': '34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913',
}


def installed():
    return all((DIRECTORY / name).is_file() for name in FILES)


def download():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = DIRECTORY / name
        if target.is_file():
            with target.open('rb') as f:
                if hashlib.file_digest(f, 'sha256').hexdigest() == expected:
                    continue
        url = f'https://huggingface.co/Systran/faster-whisper-base/resolve/{REVISION}/{name}'
        with NamedTemporaryFile(dir=DIRECTORY, delete=False) as temp:
            path = Path(temp.name)
        try:
            with urlopen(url, timeout=90) as source, path.open('wb') as output:
                digest = hashlib.sha256()
                while chunk := source.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError(f'Unexpected Whisper model checksum for {name}')
            path.chmod(0o644)
            path.replace(target)
        finally:
            path.unlink(missing_ok=True)


if __name__ == '__main__':
    download()
