"""Fetch layer for the Zano Ionic Swap Simulator.

Reads pair and order-book data from the public Zano Trade API
(https://api.trade.zano.org). The API is NOT documented: there is no
/api/docs or OpenAPI spec (both verified 404 during the spike,
8 Dec 2026). Endpoints verified live during the spike:

  POST /api/dex/get-pairs-pages-amount
      {} -> {"success": true, "data": 151}
  POST /api/dex/get-pairs-page
      {"page": 1, "searchText": "", "whitelistedOnly": false,
       "sortOption": "VOLUME_HIGH_TO_LOW"}
      -> list of pairs, 6 per page, page 1-based. Page 0 is rejected
      with 400. The server IGNORES sortOption: pages always come back
      in ascending pair-id order, so sorting is done client-side.
  POST /api/dex/get-pair
      {"id": 643} -> pair detail (rate, volume, both currencies)
  POST /api/orders/get-page
      {"pairId": 643} -> ALL active orders for one pair in one call.
      The `page` parameter is ignored. Without pairId it is 400.

Transport note (spike, 8 Dec 2026): connections from this VM break
often mid-response (IncompleteRead / RemoteDisconnected through
urllib, and one HTTP 403 through urllib while curl answered fine),
so this module calls curl as a subprocess with up to 8 retries and
backoff to 16 s. A single raw call is not enough. After all retries
the tool fails honestly (DEGRADED), never serving stale data as
fresh.
"""

import json
import subprocess
import time

API_BASE = "https://api.trade.zano.org"
MAX_RETRIES = 8
RETRY_BACKOFF = (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 16.0)
USER_AGENT = "zano-ionic-swap-simulator/0.1.0 (read-only public API client)"

__all__ = [
    "API_BASE",
    "MAX_RETRIES",
    "FetchError",
    "PairNotFoundError",
    "AmbiguousPairError",
    "post_json",
    "get_pairs_pages_amount",
    "get_pairs_page",
    "get_pair",
    "get_orders",
    "list_pairs",
    "resolve_pair",
]


class FetchError(Exception):
    """A fetch failed after all retries, or the response was unusable."""


class PairNotFoundError(Exception):
    """No pair matches the given id or ticker specification."""


class AmbiguousPairError(Exception):
    """More than one pair matches the ticker specification.

    Attributes: candidates (list of pair dicts).
    """

    def __init__(self, message, candidates):
        super().__init__(message)
        self.candidates = candidates


def _curl_post(url, payload, timeout):
    """One curl POST. Returns (http_status, body_bytes).

    Raises FetchError on a curl-level failure (non-zero exit, timeout).
    """
    cmd = [
        "curl", "-s", "-m", str(timeout),
        "-X", "POST", url,
        "-H", "Content-Type: application/json",
        "-H", "User-Agent: " + USER_AGENT,
        "-d", json.dumps(payload),
        "-w", "\n%{http_code}",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
    except subprocess.TimeoutExpired as exc:
        raise FetchError("curl timed out after %ss: %s" % (timeout, exc))
    if proc.returncode != 0:
        raise FetchError(
            "curl failed (exit %d): %s"
            % (proc.returncode, proc.stderr.decode("utf-8", "replace").strip())
        )
    out = proc.stdout.decode("utf-8", "replace")
    if "\n" not in out:
        raise FetchError("curl returned no status line")
    body, status = out.rsplit("\n", 1)
    try:
        status_code = int(status.strip())
    except ValueError:
        raise FetchError("curl returned an unparsable status line: %r" % status)
    return status_code, body.encode("utf-8")


def post_json(path, payload, timeout=30):
    """POST to the Trade API and return the `data` field.

    Retries up to MAX_RETRIES on transient failures (curl errors,
    truncated or unparsable JSON, HTTP 429 / 5xx). HTTP 4xx other
    than 429 is a hard failure and is not retried. A well-formed
    response with "success": false is also a hard failure: retrying
    the same payload cannot fix it.
    """
    url = API_BASE + path
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            status, body = _curl_post(url, payload, timeout)
        except FetchError as exc:
            last_error = exc
        else:
            if status in (429, 500, 502, 503, 504):
                last_error = FetchError(
                    "Trade API returned HTTP %d for %s" % (status, path)
                )
            elif status != 200:
                raise FetchError(
                    "Trade API returned HTTP %d for %s (not retried)"
                    % (status, path)
                )
            else:
                try:
                    parsed = json.loads(body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as exc:
                    last_error = FetchError(
                        "Trade API returned unparsable JSON for %s: %s"
                        % (path, exc)
                    )
                else:
                    if not isinstance(parsed, dict) or "data" not in parsed:
                        raise FetchError(
                            "Trade API changed shape for %s: keys %s"
                            % (path, sorted(parsed.keys())
                               if isinstance(parsed, dict) else type(parsed))
                        )
                    if parsed.get("success") is not True:
                        raise FetchError(
                            "Trade API answered success=false for %s: %s"
                            % (path, json.dumps(parsed)[:300])
                        )
                    return parsed["data"]
        if attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)])
    raise FetchError(
        "Trade API did not answer %s after %d tries: %s"
        % (path, MAX_RETRIES, last_error)
    )


def get_pairs_pages_amount():
    """Total number of pair-list pages (6 pairs per page)."""
    data = post_json("/api/dex/get-pairs-pages-amount", {})
    if not isinstance(data, int):
        raise FetchError(
            "get-pairs-pages-amount changed shape: %r" % (data,)
        )
    return data


def get_pairs_page(page, search_text="", whitelisted_only=False):
    """One page of pairs (6 per page, page 1-based)."""
    data = post_json(
        "/api/dex/get-pairs-page",
        {
            "page": page,
            "searchText": search_text,
            "whitelistedOnly": whitelisted_only,
            "sortOption": "VOLUME_HIGH_TO_LOW",
        },
    )
    if not isinstance(data, list):
        raise FetchError("get-pairs-page changed shape: %r" % (data,))
    return data


def get_pair(pair_id):
    """Detail for one pair by numeric id."""
    data = post_json("/api/dex/get-pair", {"id": int(pair_id)})
    if not isinstance(data, dict) or "id" not in data:
        raise FetchError("get-pair changed shape: %r" % (data,))
    return data


def get_orders(pair_id):
    """All active orders for one pair, in one call."""
    data = post_json("/api/orders/get-page", {"pairId": int(pair_id)})
    if not isinstance(data, list):
        raise FetchError("orders/get-page changed shape: %r" % (data,))
    return data


def list_pairs(search_text="", whitelisted_only=False):
    """All pairs matching the filters, paginated client-side.

    Stops at the first empty page or a short page (fewer than 6).
    The server ignores sortOption, so callers sort client-side.
    """
    out = []
    page = 1
    while True:
        batch = get_pairs_page(page, search_text, whitelisted_only)
        if not batch:
            break
        out.extend(batch)
        if len(batch) < 6:
            break
        page += 1
        if page > 1000:
            raise FetchError("pair pagination exceeded 1000 pages")
    return out


def _pair_label(pair):
    """Short label: id + first/second codes + first asset id."""
    first = pair.get("first_currency") or {}
    second = pair.get("second_currency") or {}
    return "%s: %s/%s (first asset %s)" % (
        pair.get("id"),
        (first.get("code") or "?").lower(),
        (second.get("code") or "?").lower(),
        (first.get("asset_id") or "?")[:12],
    )


def resolve_pair(spec):
    """Resolve a pair specification to one pair dict.

    `spec` is either a numeric pair id ("643") or a ticker pair
    ("fusd/zano", case-insensitive). Ticker resolution searches by
    the first code and filters on both codes; if more than one pair
    matches, it raises AmbiguousPairError listing the candidates,
    because tickers collide on Trade (four different pairs are all
    "fusd/zano" with different first asset ids, verified 8 Dec 2026).
    """
    spec = str(spec).strip()
    if spec.isdigit():
        try:
            return get_pair(int(spec))
        except FetchError as exc:
            raise PairNotFoundError("no pair with id %s: %s" % (spec, exc))
    if "/" not in spec:
        raise PairNotFoundError(
            'pair must be a numeric id (e.g. 643) or "first/second" '
            '(e.g. fusd/zano), got %r' % spec
        )
    first_code, second_code = [part.strip().lower() for part in spec.split("/", 1)]
    if not first_code or not second_code:
        raise PairNotFoundError(
            'pair must be "first/second" (e.g. fusd/zano), got %r' % spec
        )
    found = list_pairs(search_text=first_code)
    matches = [
        pair
        for pair in found
        if ((pair.get("first_currency") or {}).get("code") or "").lower()
        == first_code
        and ((pair.get("second_currency") or {}).get("code") or "").lower()
        == second_code
    ]
    if not matches:
        raise PairNotFoundError("no pair matches %r" % spec)
    if len(matches) > 1:
        raise AmbiguousPairError(
            "%r matches %d pairs (ticker collision); use a pair id. "
            "Candidates: %s"
            % (
                spec,
                len(matches),
                "; ".join(_pair_label(pair) for pair in matches),
            ),
            matches,
        )
    return matches[0]
