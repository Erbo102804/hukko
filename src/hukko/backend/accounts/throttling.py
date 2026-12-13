"""Rate limits per real visitor: behind Cloudflare → Next.js every request reaches Django from 127.0.0.1.

Cloudflare overwrites CF-Connecting-IP with the visitor's address, and the API only listens on
localhost, so the header is trusted when present.
"""
from rest_framework.throttling import ScopedRateThrottle


class VisitorScopedThrottle(ScopedRateThrottle):
    def get_ident(self, request):
        ip = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
        return ip[:64] if ip else super().get_ident(request)
