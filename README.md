# Defektologiya platformasi

FastAPI web service and Telegram bot for the Defektologiya project.

## Railway variables

- `BOT_TOKEN` — fresh Telegram bot token from BotFather. Never commit it to GitHub.
- `SITE_URL` — public Railway domain (optional; shown by the bot).

The web service starts even if `BOT_TOKEN` is not set. The Telegram bot starts polling once the token is configured.

## Local run

```bash
python -m pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

Health endpoint: `/health`.

## Security

If a bot token has been exposed, revoke it with BotFather and set the replacement only in Railway Variables. Do not put credentials in source code or chat messages.
