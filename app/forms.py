from __future__ import annotations

from typing import TYPE_CHECKING

from app.models import ShortenedURL
from django.forms import ModelForm

if TYPE_CHECKING:
    _ShortenFormBase = ModelForm[ShortenedURL]
else:
    _ShortenFormBase = ModelForm


class ShortenForm(_ShortenFormBase):
    class Meta:
        model = ShortenedURL
        fields = ["original"]
