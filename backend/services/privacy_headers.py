"""Prevent intentional HTTP caching of sensitive API and transcription responses."""


class NoStoreMiddleware:
    def __init__(self, app, paths):
        self.app = app
        self.paths = paths

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not any(scope['path'].startswith(path) for path in self.paths):
            await self.app(scope, receive, send)
            return

        async def send_no_store(message):
            if message['type'] == 'http.response.start':
                headers = [(key, value) for key, value in message.get('headers', []) if key.lower() != b'cache-control']
                headers.append((b'cache-control', b'no-store'))
                message = {**message, 'headers': headers}
            await send(message)

        await self.app(scope, receive, send_no_store)
