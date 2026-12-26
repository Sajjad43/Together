"""Start an isolated loopback public-audio development backend."""
import getpass
import os

from dev_configuration import profile_settings


def main():
    try:
        settings = profile_settings('public')
    except ValueError as error:
        raise SystemExit(str(error)) from None
    key = getpass.getpass('Choose a local testing key (at least 24 ASCII characters): ')
    if len(key) < 24 or not key.isascii():
        raise SystemExit('The local testing key must contain at least 24 ASCII characters.')
    os.environ.update(settings)
    os.environ['TOGETHER_PUBLIC_AUDIO_KEY'] = key
    import uvicorn
    uvicorn.run('main:app', host='127.0.0.1', port=8011, workers=1, access_log=False)


if __name__ == '__main__':
    main()
