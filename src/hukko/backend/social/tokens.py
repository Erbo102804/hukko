"""Decrypt a connected account's tokens, refreshing them shortly before they expire."""
from __future__ import annotations

import time

from accounts.twofactor import box
from reelpilot.web.platforms import Platform, PlatformError, Tokens
from studio.models import SocialAccount


def tokens_of(account: SocialAccount) -> Tokens:
    b = box()
    return Tokens(b.open(account.access_token), b.open(account.refresh_token), account.expires_at or 0.0)


def save_tokens(account: SocialAccount, tokens: Tokens) -> None:
    b = box()
    account.access_token = b.seal(tokens.access_token)
    if tokens.refresh_token:
        account.refresh_token = b.seal(tokens.refresh_token)
    account.expires_at = tokens.expires_at
    account.save(update_fields=["access_token", "refresh_token", "expires_at"])


def fresh_tokens(platform: Platform, account: SocialAccount) -> Tokens:
    tokens = tokens_of(account)
    now = time.time()
    if tokens.expires_at > now + platform.refresh_margin:
        return tokens
    try:
        new = platform.refresh(tokens)
    except PlatformError:
        if tokens.expires_at > now + 60:
            return tokens  # refresh failed but the current token still works
        raise
    save_tokens(account, new)
    return new
