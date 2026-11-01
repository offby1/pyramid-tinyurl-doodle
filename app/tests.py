import logging
import urllib
from typing import Any
from unittest.mock import Mock, patch

import pytest
from app import views
from app.models import ShortenedURL
from django.conf import settings
from django.test import Client
from django.test.client import RequestFactory

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def set_needed_django_settings(settings: Any) -> None:
    settings.DEBUG = True
    settings.RECAPTCHA_BACKDOOR = False

def test_short_link_on_homepage_redirects_to_original_url(settings: Any) -> None:
    c = Client()
    original = "https://my.what.a.long.url/you/have/grandma"
    settings.RECAPTCHA_BACKDOOR = True
    post_response = c.post(
        "/shorten-/",
        data={
            "original": original,
        },
    )
    assert post_response.status_code == 201
    short = ShortenedURL.objects.get(original=original).short
    lengthen_url = post_response.headers["Location"]
    assert short in lengthen_url
    homepage_response = c.get("/").content.decode()
    assert f"""<a href="{lengthen_url}">{short}</a>""" in homepage_response

    lengthen_response = c.get(lengthen_url)

    # It's not clear which of 301 or 302 are strictly correct, so I'm using 302 because
    # * that's how I've always done it
    # * it's how tinyurl.com does it
    assert lengthen_response.status_code == 302

    assert lengthen_response.url == original  # type: ignore[attr-defined]


def test_failed_recaptcha_gets_us_a_401() -> None:
    c = Client()
    original = "https://my.what.a.long.url/you/have/grandma"
    response = c.post(
        "/shorten-/",
        data={
            "original": original,
        },
    )
    assert response.status_code == 401


def test_fills_in_missing_url_components() -> None:
    assert views._fill_in_missing_url_components("wat") == "https://example.com/wat"
    assert views._fill_in_missing_url_components("hot/or/not") == "https://example.com/hot/or/not"


def test_rudybot_compatibility(rf: RequestFactory) -> None:
    assert ShortenedURL.objects.count() == 0

    original = urllib.parse.unquote(
        "https%3A%2F%2Fmy.what.a.long.url%2Fyou%2Fhave%2Fgrandma%2Fmy.what.a.long.url%2Fyou%2Fhave%2Fgrandma%2Fmy.what.a.long.url%2Fyou%2Fhave%2Fgrandma%2Fmy.what.a.long.url%2Fyou%2Fhave%2Fgrandma%2F",
        errors="strict",
    )
    request = rf.get(
        "/shorten-/",
        data={
            "input_url": original,
        },
        headers={
            "accept": "text/plain",
            "X-Forwarded-For": str(next(iter(settings.RUDYBOT_IP_ADDRESSES))),
        },
    )
    response = views.shorten(request)

    assert response.status_code == 200
    assert ShortenedURL.objects.count() == 1
    shorty_obj = ShortenedURL.objects.first()
    assert shorty_obj is not None
    shorty = shorty_obj.short
    assert shorty == "kKc31g9Var"
    assert response.content == f"http://testserver/{shorty}/".encode()


def test_tells_rudybot_to_go_piss_up_a_rope_if_IP_address_is_wrong(
    rf: RequestFactory,
) -> None:
    rudybot_ip_str = str(next(iter(settings.RUDYBOT_IP_ADDRESSES)))

    for header_dict, expected_status in (
        (
            {"X-Forwarded-For": rudybot_ip_str, "REMOTE_ADDR": "127.0.0.1"},
            200,
        ),  # typical case in prod
        ({"REMOTE_ADDR": "127.0.0.1"}, 200),  # me testing stuff, bypassing nginx
        ({"X-Forwarded-For": "66.249.66.13"}, 401),  # random person on Internet
        (
            {"X-Forwarded-For": "66.249.66.13", "REMOTE_ADDR": "127.0.0.1"},
            401,
        ),  # random person on Internet who somehow managed to forge the REMOTE_ADDR header
        (
            {"X-Forwarded-For": "66.249.66.13", "REMOTE_ADDR": rudybot_ip_str},
            401,
        ),  # similar
    ):
        request = rf.get(
            "/shorten-/",
            data={
                "input_url": "original",
            },
            headers=header_dict,
        )
        response = views.shorten(request)

        assert response.status_code == expected_status


@pytest.mark.parametrize(
    "url",
    [
        ("/",),
        ("/some-random-404",),
        ("/admin"),
    ],
)
def test_adds_x_robots_tag_header(url: str) -> None:
    c = Client()
    response = c.get(url)
    assert response.headers["X-Robots-Tag"] == "none"


def test_serves_robots_dot_txt() -> None:
    c = Client()
    response = c.get("/robots.txt")
    assert response.status_code == 200
    assert b"Disallow:" in response.content


def test_recaptcha_verification_has_timeout(rf: RequestFactory) -> None:
    """Verify that the reCAPTCHA API call includes a timeout parameter."""
    with patch("app.views.requests.post") as mock_post:
        mock_post.return_value.json.return_value = {"success": True}

        request = rf.post("/")
        request.META["REMOTE_ADDR"] = "127.0.0.1"

        views._verify_recaptcha_with_google(request, "fake-response")

        # Should be called with a timeout
        assert "timeout" in mock_post.call_args.kwargs


def test_shorten_get_without_input_url_returns_400(rf: RequestFactory) -> None:
    """Verify that GET /shorten-/ without input_url parameter returns 400, not 500."""
    request = rf.get("/shorten-/", headers={"X-Forwarded-For": "127.0.0.1"})
    response = views.shorten(request)

    # Should return 400 Bad Request, not crash with KeyError (500)
    assert response.status_code == 400


@pytest.mark.parametrize(
    "kwargs,expected_status,description",
    [
        ({"headers": {"X-Forwarded-For": "not-a-valid-ip"}}, 401, "invalid X-Forwarded-For"),
        ({"REMOTE_ADDR": "invalid-ip-address"}, 401, "invalid REMOTE_ADDR"),
        ({"headers": {"X-Forwarded-For": "::1"}}, 200, "IPv6 loopback in X-Forwarded-For"),
        ({"REMOTE_ADDR": "2001:4860:4860::8888"}, 401, "IPv6 public in REMOTE_ADDR"),
    ],
)
def test_shorten_get_with_invalid_ip_address(rf: RequestFactory, kwargs: dict[str, Any], expected_status: int, description: str) -> None:
    """Verify that invalid/IPv6 IP addresses are handled gracefully, not crash with ValueError."""
    request = rf.get(
        "/shorten-/",
        data={"input_url": "https://example.com"},
        **kwargs
    )
    response = views.shorten(request)

    # Should not crash with ValueError (500)
    assert response.status_code == expected_status, f"Failed for {description}"
