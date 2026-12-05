"""Centrifugo: токены подключения/подписки и публикация событий через HTTP API.

Каналы: chat:<id>, discussion:<id>, task:<id>. Сообщения сначала сохраняются в БД,
потом публикуются; сбой Centrifugo не ломает запрос (клиент может перечитать историю по REST).
"""
import logging
import time

import httpx
import jwt

from app.config import settings

log = logging.getLogger("svyazka.realtime")


def connection_token(user_id: int) -> str:
    claims = {"sub": str(user_id), "exp": int(time.time()) + 3600}
    return jwt.encode(claims, settings.centrifugo_secret, algorithm="HS256")


def subscription_token(user_id: int, channel: str) -> str:
    claims = {"sub": str(user_id), "channel": channel, "exp": int(time.time()) + 3600}
    return jwt.encode(claims, settings.centrifugo_secret, algorithm="HS256")


def publish(channel: str, data: dict) -> None:
    if not settings.centrifugo_url:
        return
    try:
        httpx.post(
            f"{settings.centrifugo_url}/api/publish",
            json={"channel": channel, "data": data},
            headers={"X-API-Key": settings.centrifugo_api_key},
            timeout=2,
        )
    except httpx.HTTPError as e:
        log.warning("Centrifugo недоступен: %s", e)
