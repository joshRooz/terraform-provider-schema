"""The one seam for every network call: discovery, the retry policy, and one GET.

This is the only module in the package that imports ``urllib``, which is what keeps
the rest testable with no network at all. What a reply means is read by
:mod:`tfschema.registryread`, and whether a version it names can be read here is
decided by :mod:`tfschema.eligibility`; neither of those needs this module, so
eligibility can be computed with nothing but the metadata already in hand.

**Registry metadata is not uniformly well formed**, and **eligibility is computable
before anything is downloaded**: both of those stories live with the code they are
about, in the two modules named above.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

from tfschema import credentials
from tfschema.credentials import VARIABLE_PREFIX
from tfschema.eligibility import AvailableVersion, RegistryError
from tfschema.jsonread import require_mapping
from tfschema.registryread import parse_available_versions
from tfschema.scope import DEFAULT_HOST

_USER_AGENT = "tfschema (+https://github.com/joshRooz/terraform-provider-schema)"

#: How long one registry request waits. Generous because the retry policy, not the
#: timeout, is what gets past a slow registry.
_TIMEOUT = 30.0

#: Retried rather than failed: the registry rate limits, and a refusal it will not
#: repeat is worth another attempt rather than a failed run.
_RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})

#: Answered by a registry that wants a token, or that will not accept this one.
_UNAUTHORIZED = frozenset({401, 403})

#: Where a host advertises which Terraform services it speaks, as remote service
#: discovery specifies.
DISCOVERY_PATH = "/.well-known/terraform.json"

#: The service identifier for the provider registry protocol, whose value is the base
#: URL every other path is resolved against.
PROVIDERS_SERVICE = "providers.v1"

#: What discovery returns for the public registry. Skipping the round trip for the
#: host that is hard-coded into the default anyway keeps the common case at one
#: request, and a private host is discovered properly rather than being assumed to
#: lay its paths out the same way.
PUBLIC_BASE = "/v1/providers/"


class HttpRegistry:
    """The provider registry protocol, spoken over HTTPS against one host.

    The transport is injectable so that the retry policy can be tested without a
    network, and so that a future accelerator or cache is a constructor argument
    rather than a change to this class.
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        *,
        token: str | None = None,
        attempts: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        fetch: Callable[[str], object] | None = None,
    ) -> None:
        self._host = host
        self._attempts = attempts
        self._sleep = sleep
        self._fetch = fetch or (lambda url: fetch_json(url, timeout=_TIMEOUT, token=token))
        self._base: str | None = None

    def available_versions(self, source: str) -> tuple[AvailableVersion, ...]:
        document = self._get(f"{source}/versions")
        return parse_available_versions(document, where=f"{source}/versions")

    def base_url(self) -> str:
        """Where this host serves the provider registry protocol, discovered once.

        The public registry is known and skipped. Any other host is asked, because
        the protocol says the base URL comes from discovery and a private registry
        commonly serves it from somewhere else entirely — under ``/api/v2/`` for one
        of the usual products. Assuming ``/v1/providers/`` there would produce a 404
        that blamed the provider rather than the assumption.
        """
        if self._base is not None:
            return self._base
        if self._host == DEFAULT_HOST:
            self._base = f"https://{self._host}{PUBLIC_BASE}"
            return self._base

        discovery = f"https://{self._host}{DISCOVERY_PATH}"
        document = self._fetch_with_retries(discovery)
        services = require_mapping(document, discovery)
        advertised = services.get(PROVIDERS_SERVICE)
        if not isinstance(advertised, str) or not advertised:
            raise RegistryError(
                f"{self._host} does not advertise {PROVIDERS_SERVICE}, so it is not a "
                f"provider registry ({discovery} listed: "
                f"{', '.join(sorted(map(str, services))) or 'nothing'})"
            )
        # Relative is resolved against the discovery URL, as the protocol specifies,
        # and the base must end in a slash or the last path segment is thrown away.
        base = urllib.parse.urljoin(discovery, advertised)
        self._base = base if base.endswith("/") else base + "/"
        return self._base

    def _get(self, path: str) -> object:
        return self._fetch_with_retries(urllib.parse.urljoin(self.base_url(), path))

    def _fetch_with_retries(self, url: str) -> object:
        last: Exception | None = None
        for attempt in range(1, self._attempts + 1):
            try:
                return self._fetch(url)
            except RegistryError as error:
                last = error
                if not error.retryable or attempt == self._attempts:
                    raise
                # Exponential backoff: 1, 2, 4 seconds for the default attempt count.
                self._sleep(2.0 ** (attempt - 1))
        raise RegistryError(f"giving up on {url}") from last


def fetch_json(url: str, *, timeout: float, token: str | None = None) -> object:
    """Fetch and decode one JSON document over HTTPS. The only network call there is."""
    request = build_request(url, token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise _http_error(url, error) from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise _transport_error(url, error) from error


def build_request(url: str, token: str | None = None) -> urllib.request.Request:
    """The request one fetch makes. Public because the headers are worth asserting on.

    HTTPS only, and a bearer token only ever over HTTPS: the host can come from a
    command line, so the scheme is checked rather than assumed — a host carrying its
    own scheme must not be able to turn this into a file read, and must not be able
    to make a credential leave the machine in clear text.
    """
    if not url.startswith("https://"):
        raise RegistryError(f"refusing to fetch a non-HTTPS URL: {url}")
    headers = {"User-Agent": _USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)  # noqa: S310


def _http_error(url: str, error: urllib.error.HTTPError) -> RegistryError:
    message = f"{url} returned HTTP {error.code} {error.reason}"
    if error.code in _UNAUTHORIZED:
        message += f". {_how_to_authenticate(url)}"
    return RegistryError(message, retryable=error.code in _RETRY_STATUSES)


def _how_to_authenticate(url: str) -> str:
    """What to do about a 401, in the words of the thing that has to be set.

    A private registry answering 401 — whose HTTP reason phrase is spelled
    ``Unauthorized``, in HTTP's spelling rather than this project's — is the one error
    whose remedy is exact and which nobody can guess: the variable's name is derived
    from the host.
    """
    host = urllib.parse.urlsplit(url).hostname or ""
    variable = credentials.variable_names(host)[0] if host else f"{VARIABLE_PREFIX}<host>"
    return (
        f"If {host or 'this host'} is a private registry, set a token for it: export "
        f"{variable}=..., or run terraform login"
    )


def _transport_error(url: str, error: Exception) -> RegistryError:
    return RegistryError(f"cannot reach {url}: {error}", retryable=True)
