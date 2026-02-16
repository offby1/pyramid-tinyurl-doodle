from __future__ import annotations

from typing import TYPE_CHECKING

from django.conf import settings
from django.contrib import admin
from django.db import models
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString


class ShortenedURL(models.Model):
    created_at = models.DateTimeField(default=timezone.now)
    original = models.URLField(max_length=1024)
    short = models.CharField(max_length=settings.HASH_LENGTH, primary_key=True)

    @admin.display(description="short", ordering="short")
    def fixed_font_short(self) -> SafeString:
        return format_html(
            "<tt>{}</tt>",
            self.short,
        )

    @admin.display(description="created_at", ordering="created_at")
    def iso_timestamp_created_at(self) -> SafeString:
        return format_html(
            "<tt>{}</tt>",
            self.created_at.isoformat(),
        )

    def __str__(self) -> str:
        return f"{self.short} => {self.original[0:100]}"


if TYPE_CHECKING:
    _ShortenedURLAdminBase = admin.ModelAdmin[ShortenedURL]
else:
    _ShortenedURLAdminBase = admin.ModelAdmin


@admin.register(ShortenedURL)
class ShortenedURLAdmin(_ShortenedURLAdminBase):
    @admin.display(description="Original")
    def truncated_original(self, obj: ShortenedURL) -> str:
        return obj.original[0:100]

    list_display = [
        "fixed_font_short",
        "truncated_original",
        "iso_timestamp_created_at",
    ]
    list_filter = ["created_at"]
    ordering = ["-created_at"]
    search_fields = ["original", "short"]
