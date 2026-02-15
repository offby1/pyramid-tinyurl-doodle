# Best Practices Review

## 🔴 Critical Issues

### 1. Missing Error Handling in External API Call
**Location:** `app/views.py:90-102` (`_do_the_google_thang`)

```python
response = requests.post(
    url="https://www.google.com/recaptcha/api/siteverify",
    ...
).json()
```

**Issues:**
- No timeout specified - could hang indefinitely
- No error handling for network failures, timeouts, or invalid JSON
- If Google's API is down, the entire app blocks

**Fix:**
```python
try:
    response = requests.post(
        url="https://www.google.com/recaptcha/api/siteverify",
        data=...,
        timeout=5.0  # 5 second timeout
    )
    response.raise_for_status()
    return response.json()["success"]
except (requests.RequestException, KeyError, ValueError) as e:
    logger.error(f"reCAPTCHA verification failed: {e}")
    return False  # Fail closed
```

### 2. Missing Return Statement (Bug)
**Location:** `app/views.py:116-119`

```python
g_captcha_response = post_data["g-recaptcha-response"]
if not g_captcha_response:
    logger.debug(f"{g_captcha_response=} is false-y; returning False")
    # Missing: return False

return _do_the_google_thang(request, g_captcha_response)
```

**Issue:** When `g_captcha_response` is empty, code logs "returning False" but doesn't actually return, then proceeds to call Google's API with an empty value.

**Fix:** Add `return False` after the log statement.

### 3. Unhandled KeyError
**Location:** `app/views.py:200` (`_shorten_GET`)

```python
original = request.GET["input_url"]  # Raises KeyError if missing
```

**Issue:** Will crash with 500 error if `input_url` parameter is missing.

**Fix:**
```python
original = request.GET.get("input_url")
if not original:
    return HttpResponse("Missing input_url parameter", status=400)
```

### 4. Unhandled IP Address Parsing Errors
**Location:** `app/views.py:161, 165`

```python
return ipaddress.IPv4Address(forwarded_for)  # Can raise ValueError
```

**Issue:** Invalid IP addresses will cause ValueError, resulting in 500 error.

**Fix:**
```python
try:
    return ipaddress.IPv4Address(forwarded_for)
except ValueError:
    logger.warning(f"Invalid IP address: {forwarded_for}")
    return None
```

### 5. Potential NoneType Error
**Location:** `app/views.py:170-173` (`_is_from_whitelisted_IP`)

```python
def _is_from_whitelisted_IP(request):
    remote_addr = _get_client_address(request)  # Can return None
    if remote_addr in settings.RUDYBOT_IP_ADDRESSES:  # TypeError if None
```

**Issue:** `_get_client_address` can return None (if both headers missing), causing TypeError.

**Fix:** Add None check:
```python
remote_addr = _get_client_address(request)
if remote_addr is None:
    return False
```

## 🟡 Security Concerns

### 6. Debug Toolbar in Production
**Location:** `project/base_settings.py:62-63`

```python
INSTALLED_APPS = [
    "debug_toolbar",  # Should not be in base settings!
```

**Issue:** Debug toolbar is enabled in base_settings, meaning it could run in production if not careful. It exposes sensitive information.

**Fix:** Move to `dev_settings.py` only:
```python
# In dev_settings.py:
from .base_settings import *
INSTALLED_APPS = INSTALLED_APPS + ["debug_toolbar"]
```

### 7. X-Forwarded-For Header Validation
**Location:** `app/views.py:158-161`

**Issue:** Only takes the first value from X-Forwarded-For, doesn't handle comma-separated lists. Nginx should be configured to only set this header, but defense in depth suggests validating it.

**Recommendation:** Document that nginx must be configured to prevent header spoofing, or parse the rightmost IP.

### 8. Overly Broad Exception Handling
**Location:** `project/base_settings.py:30`

```python
except Exception as e:
    logger.info("%s", f"{secret_file_name=}: {e}")
```

**Issue:** Catching bare `Exception` hides bugs. Should catch specific exceptions (IOError, PermissionError, etc.).

### 9. Generic Exception Type
**Location:** `app/views.py:43`

```python
raise Exception(f"{long_url} doesn't seem to be a string, or a bytes")
```

**Issue:** Should raise `TypeError` or `ValueError`, not generic `Exception`.

## 🟠 Performance Issues

### 10. Database Count Query on Every Page Load
**Location:** `app/views.py:78`

```python
context["approximate_table_size"] = ShortenedURL.objects.count()
```

**Issue:** Runs a full table scan on every homepage render. For a table with 10,000+ rows, this is wasteful.

**Fix:** Cache the count with timeout:
```python
from django.core.cache import cache

def get_approximate_table_size():
    count = cache.get('table_size')
    if count is None:
        count = ShortenedURL.objects.count()
        cache.set('table_size', count, timeout=300)  # 5 minute cache
    return count
```

### 11. No Database Index on `original` Field
**Location:** `app/models.py:10`

**Issue:** While `short` is the primary key, lookups by `original` (in `get_or_create`) could be slow without an index.

**Fix:** Add `db_index=True`:
```python
original = models.URLField(max_length=1024, db_index=True)
```

### 12. Recent Entries Query on Every Page Load
**Location:** `app/views.py:83`

```python
context["recent_entries"] = ShortenedURL.objects.order_by("-created_at")[:10]
```

**Issue:** Runs on every homepage load. Could be cached.

## 🟢 Code Quality Issues

### 13. Unprofessional Function Name
**Location:** `app/views.py:89`

```python
def _do_the_google_thang(request, g_captcha_response):
```

**Recommendation:** Rename to `_verify_recaptcha_with_google` or similar.

### 14. Confusing Function Name
**Location:** `app/views.py:64`

```python
def maybe_render(request, context=None, status=None):
```

**Issue:** Name doesn't indicate it handles both HTML rendering and plain-text responses.

**Recommendation:** Rename to `render_response` or `render_with_content_negotiation`.

### 15. Suspicious URL Normalization
**Location:** `app/views.py:20-29`

```python
if not parsed.netloc:
    parsed = parsed._replace(netloc="example.com")
```

**Issue:** Filling in `example.com` for missing domain seems wrong. Why would someone submit a URL without a domain? This could mask bugs.

**Recommendation:** Either reject invalid URLs or document why this is intentional.

### 16. Hard-Coded URL
**Location:** `app/views.py:76`

```python
gitlab_home_page = "https://gitlab.com/offby1/teensy/"
```

**Recommendation:** Move to settings:
```python
# In settings:
SOURCE_CODE_URL = "https://gitlab.com/offby1/teensy/"
```

### 17. Module-Level Side Effects
**Location:** `project/base_settings.py:198-208`

```python
for basename in ("aws_access_key_id", "aws_secret_access_key"):
    fullname = Path("/run/secrets") / basename
    try:
        with open(fullname) as inf:
            os.environ[basename.UPPER()] = inf.read()
```

**Issue:** Modifying `os.environ` at import time can cause issues with test isolation and unexpected side effects.

**Recommendation:** Move to an initialization function called from `wsgi.py` or `asgi.py`.

### 18. Unconventional Settings Pattern
**Location:** `project/base_settings.py:38-39`

```python
if (SECRET_KEY := get_secret("DJANGO_SECRET_KEY")) is None:
    del SECRET_KEY
```

**Issue:** Deleting the variable is unusual. If SECRET_KEY is None, Django will fail with a confusing error about the attribute not existing.

**Recommendation:** Raise a clear error if SECRET_KEY is missing:
```python
SECRET_KEY = get_secret("DJANGO_SECRET_KEY")
if SECRET_KEY is None:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set")
```

## 🔵 Testing Gaps

### 19. Missing Tests
- No tests for `converters.py`
- No tests for `middleware.py` behavior (only that header is set)
- No tests for `forms.py` validation
- No tests for error conditions (network failures, invalid IPs, missing parameters)
- No tests for edge cases in hash generation
- No tests for concurrent creation of same URL

### 20. Test Coverage for Error Paths
Most tests only cover the happy path. Error conditions are largely untested.

## 📋 Minor Issues

### 21. Inconsistent Type Hints
Some functions have type hints (`base_settings.py:22`), most don't.

### 22. Magic Numbers
`HASH_LENGTH = 10` is defined but the reasoning isn't documented. Why 10? What's the collision probability?

### 23. No Rate Limiting
Beyond reCAPTCHA, there's no protection against a single IP creating thousands of URLs.

**Recommendation:** Consider django-ratelimit or similar.

### 24. No Logging Configuration
Logging levels and handlers should be explicitly configured per environment.

### 25. No Circuit Breaker
If Google's reCAPTCHA API goes down, every POST request will wait for timeout. Consider a circuit breaker pattern.

## Summary

**Critical (fix soon):** Issues #1-5
**Important (fix when able):** Issues #6-12
**Nice to have:** Issues #13-25

The codebase is generally well-structured for a personal project, but production use would benefit from addressing the critical error handling issues and performance optimizations.
