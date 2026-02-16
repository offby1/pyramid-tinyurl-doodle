# Honestly I don't understand this stuff, but I have two separate goals:

# 1) prevent the site from showing up in Google search results.  Those results benefit nobody.

# 2) prevent Google from crawling the site in the first place.  Crawls distract me because the requests appear in my logs, and I'd prefer to see only *real* requests (i.e., from humans creating or using the short URLs).

# Afaict, this middleware takes care of #1; serving "robots.txt" should handle #2.

# https://developers.google.com/search/docs/crawling-indexing/block-indexing
# https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag#xrobotstag

from typing import Callable

from django.http import HttpRequest, HttpResponse


class NoIndexMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        response["X-Robots-Tag"] = "none"
        return response
