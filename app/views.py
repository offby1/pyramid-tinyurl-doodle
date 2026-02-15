import binascii
import hashlib
import ipaddress
import logging
import urllib.parse
from typing import Optional, Union

import requests
from app.forms import ShortenForm
from app.models import ShortenedURL
from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.template.response import TemplateResponse
from django.urls import reverse
from django.views.decorators.http import require_http_methods

logger = logging.getLogger(__name__)


def _fill_in_missing_url_components(url_string: str) -> str:
    parsed = urllib.parse.urlparse(url_string)

    if not parsed.scheme:
        parsed = parsed._replace(scheme="https")

    if not parsed.netloc:
        parsed = parsed._replace(netloc="example.com")

    return urllib.parse.urlunparse(parsed)


def lengthen(request: HttpRequest, short: Optional[str] = None) -> HttpResponseRedirect:
    obj = get_object_or_404(ShortenedURL, short=short)
    return HttpResponseRedirect(_fill_in_missing_url_components(obj.original))


def _enhashify(long_url: Union[str, bytes]) -> str:
    if isinstance(long_url, str):
        long_url_bytes = long_url.encode("utf-8")
    elif isinstance(long_url, bytes):
        long_url_bytes = long_url
    else:
        raise TypeError(f"{long_url} doesn't seem to be a string, or a bytes")

    hash_object = hashlib.sha256(long_url_bytes)
    binary_hash = hash_object.digest()

    # This conversion must be kept in sync with .converters.HashConverter
    human_hash_bytes = binascii.b2a_base64(binary_hash)
    human_hash_bytes = human_hash_bytes.replace(b"+", b"").replace(b"/", b"")[
        : settings.HASH_LENGTH
    ]

    return human_hash_bytes.decode("utf-8")


def _response_content_type(request: HttpRequest) -> str:
    if request.accepts("text/html"):
        return "text/html"

    return "text/plain"


def maybe_render(
    request: HttpRequest,
    context: Optional[dict[str, object]] = None,
    status: Optional[int] = None,
) -> HttpResponse:
    if context is None:
        context = {}

    content_type = _response_content_type(request)
    if content_type != "text/html":
        return HttpResponse(
            context.get("short_url", ""),
            content_type=content_type,
            status=200,
        )

    gitlab_home_page = "https://gitlab.com/offby1/teensy/"

    context["approximate_table_size"] = ShortenedURL.objects.count()
    context["display_captcha"] = "short" not in context
    context["form"] = ShortenForm(request.POST) if request.method == "POST" else ShortenForm()
    context["git_info"] = settings.GIT_INFO
    context["gitlab_home_page"] = gitlab_home_page
    context["recent_entries"] = ShortenedURL.objects.order_by("-created_at")[:10]
    context["this_commit_url"] = f"{gitlab_home_page}commit/{settings.GIT_INFO}"

    return render(request, "homepage.html", context=context, status=status)


def _verify_recaptcha_with_google(request: HttpRequest, g_captcha_response: str) -> bool:
    try:
        response = requests.post(
            url="https://www.google.com/recaptcha/api/siteverify",
            data=dict(
                secret=settings.RECAPTCHA_SECRET,
                response=g_captcha_response,
                remoteip=request.META[
                    "REMOTE_ADDR"  # request.headers["X-Forwarded-For"] might work too, if we're behind nginx and I've
                    # configured it to add that header
                ],
            ),
            timeout=5.0,
        )
        response.raise_for_status()
        result = response.json()
        logger.debug("Google's pronouncement: %s", result)
        return bool(result["success"])
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.error(f"reCAPTCHA verification failed: {e}")
        return False  # Fail closed


def _check_recaptcha_response(request: HttpRequest) -> bool:
    post_data = request.POST
    if settings.RECAPTCHA_BACKDOOR:
        logger.debug(f"{settings.RECAPTCHA_BACKDOOR=} so returning True")
        return True

    if "g-recaptcha-response" not in post_data:
        logger.debug(f"{post_data=} has no g-recaptcha-response, returning False")
        return False

    g_captcha_response = post_data["g-recaptcha-response"]
    if not g_captcha_response:
        logger.debug(f"{g_captcha_response=} is false-y; returning False")
        return False

    return _verify_recaptcha_with_google(request, g_captcha_response)


def _shorten_POST(request: HttpRequest) -> HttpResponse:
    if not _check_recaptcha_response(request):
        return TemplateResponse(
            request,
            status=401,
            template="recaptcha_fail.html",
        )

    form = ShortenForm(request.POST)
    if not form.is_valid():
        return maybe_render(request)

    original = form.cleaned_data["original"]
    short = _enhashify(original)
    ShortenedURL.objects.get_or_create(
        short=short,
        original=original,
    )

    response = maybe_render(
        request,
        context={
            "short": short,
        },
        status=201,
    )
    response.headers["Location"] = reverse("lengthen", kwargs=dict(short=short))
    return response


def _parse_ip_address(
    ip_string: Optional[str], source_name: str
) -> Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
    """Parse an IP address string, returning None if invalid."""
    if ip_string is None:
        return None

    logger.debug(f"{source_name}: {ip_string}")
    try:
        return ipaddress.ip_address(ip_string)
    except ValueError:
        logger.warning(f"Invalid IP address in {source_name}: {ip_string}")
        return None


# This mimics pyramid's "client_addr" attribute
# https://docs.pylonsproject.org/projects/pyramid/en/latest/api/request.html#pyramid.request.Request.client_addr
def _get_client_address(
    request: HttpRequest,
) -> Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
    # This works because I've got `proxy_set_header X-Forwarded-For $remote_addr;` in my nginx config and [the
    # annoyingly-terse nginx docs](http://nginx.org/en/docs/http/ngx_http_core_module.html#var_remote_addr) *suggest*
    # that $remote_addr can be trusted
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for is not None:
        return _parse_ip_address(forwarded_for, "X-Forwarded-For")

    return _parse_ip_address(request.META.get("REMOTE_ADDR"), "REMOTE_ADDR")


def _is_from_whitelisted_IP(request: HttpRequest) -> bool:
    remote_addr = _get_client_address(request)
    if remote_addr is None:
        logger.debug("Could not parse client IP address")
        return False

    if remote_addr in settings.RUDYBOT_IP_ADDRESSES:
        logger.debug(f"{remote_addr=} is in {settings.RUDYBOT_IP_ADDRESSES=}, so True")
        return True

    logger.debug(f"{remote_addr=} is not in {settings.RUDYBOT_IP_ADDRESSES=} ...")

    if remote_addr.is_private:
        logger.debug(f"{remote_addr=} is private, so True")
        return True

    logger.debug(f"{remote_addr=} is not private ...")

    if remote_addr.is_loopback:
        logger.debug(f"{remote_addr=} is loopback, so True")
        return True

    logger.debug(f"{remote_addr=} is not loopback ...")

    logger.debug("... so nah")
    return False


# Backwards compatibility for rudybot
def _shorten_GET(request: HttpRequest) -> HttpResponse:
    if not (_is_from_whitelisted_IP(request)):
        return HttpResponse(status=401)

    original = request.GET.get("input_url")
    if original is None:
        return HttpResponse(b"Missing input_url parameter", status=400)

    short = _enhashify(original)
    ShortenedURL.objects.get_or_create(
        short=short,
        original=original,
    )

    # TODO -- [ancient texts](https://github.com/offby1/rudybot/blob/master/tinyurl.rkt#L30) portend that rudybot sends "Accept: text/json", but then just dumps it into the channel as plain text
    response = HttpResponse(
        request.build_absolute_uri(reverse("lengthen", kwargs=dict(short=short))),
        headers={"Content-Type": "text/plain"},
        status=200,
    )

    return response


@require_http_methods(["GET", "POST"])
def shorten(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        return _shorten_POST(request)

    return _shorten_GET(request)


def homepage(request: HttpRequest) -> HttpResponse:
    return maybe_render(request)


# https://developers.google.com/search/docs/crawling-indexing/robots/intro
def robots_dot_txt(request: HttpRequest) -> HttpResponse:
    return HttpResponse(
        "User-agent: *\nDisallow: /\n",
        headers={"Content-Type": "text/plain"},
        status=200,
    )
