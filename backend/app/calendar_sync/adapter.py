"""CalDAV wire operations; callers own credentials, selection, and reconciliation."""
from dataclasses import dataclass
import re
from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree as ET

import httpx

DAV = "DAV:"
CAL = "urn:ietf:params:xml:ns:caldav"
MAX_CALDAV_RESPONSE_BYTES = 10 * 1024 * 1024


class CalDAVError(Exception):
    """Base error; transport failures leave write outcomes uncertain."""


class ProtocolError(CalDAVError):
    pass


class AuthenticationError(CalDAVError):
    pass


class ConflictError(CalDAVError):
    pass


class NotFoundError(CalDAVError):
    pass


class UnsupportedSyncCollection(CalDAVError):
    """The REPORT operation is explicitly unsupported; a full listing may be used."""


class SyncTokenInvalid(CalDAVError):
    """The stored token expired server-side; rebuild the cache from a complete listing."""


@dataclass(frozen=True)
class Calendar:
    url: str
    display_name: str
    writable: bool
    supports_vevent: bool


@dataclass(frozen=True)
class RemoteResource:
    url: str
    etag: str
    payload: bytes | None = None  # None means metadata-only listing


def _strong_etag(value: str | None) -> str:
    if value is None or not re.fullmatch(r'"[\x21\x23-\x7e\x80-\xff]*"', value):
        raise ProtocolError("A strong quoted ETag is required")
    return value


def _status(text: str | None) -> int:
    match = re.fullmatch(r"HTTP/\d(?:\.\d)? (\d{3})(?: .*)?", text or "")
    if not match:
        raise ProtocolError("Invalid DAV status")
    return int(match[1])


@dataclass(frozen=True)
class SyncChange:
    url: str
    etag: str | None  # None marks a deletion


@dataclass(frozen=True)
class SyncResult:
    token: str
    changes: tuple[SyncChange, ...]


def _xml(content: bytes) -> ET.Element:
    if b"\x00" in content or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", content, re.I):
        raise ProtocolError("DTD and entity declarations are forbidden")
    try:
        tree = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ProtocolError("Malformed DAV XML") from exc
    return tree


def _token(value: str | None) -> str:
    if not value or any(char.isspace() or ord(char) < 32 for char in value):
        raise ProtocolError("Sync tokens cannot be empty or contain whitespace")
    return value


def _report_multistatus(content: bytes) -> tuple[ET.Element, str]:
    tree = _xml(content)
    if tree.tag != f"{{{DAV}}}multistatus":
        raise ProtocolError("Expected DAV multistatus root")
    if any(element.tag in {f"{{{DAV}}}error", f"{{{DAV}}}number-of-matches-within-limits"}
           for element in tree.iter()):
        raise ProtocolError("DAV response contains an error or partial-result indicator")
    tokens = []
    for child in tree:
        if child.tag == f"{{{DAV}}}sync-token":
            if len(child):
                raise ProtocolError("DAV sync token must be scalar")
            tokens.append(_token(child.text))
            continue
        if child.tag == f"{{{DAV}}}responsedescription":
            continue
        if child.tag != f"{{{DAV}}}response":
            raise ProtocolError("Unexpected DAV multistatus child")
    if len(tokens) != 1:
        raise ProtocolError("Expected exactly one DAV sync token")
    return tree, tokens[0]


class CalDAVAdapter:
    def __init__(self, base_url: str, client: httpx.AsyncClient):
        self.client = client
        self.base_url = base_url
        self._url(base_url)

    def _url(self, href: str, relative_to: str | None = None) -> str:
        url = urljoin(relative_to or self.base_url, href)
        base, target = urlsplit(self.base_url), urlsplit(url)
        def origin(parts):
            return (parts.scheme.lower(), parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
        if (target.scheme not in ("http", "https") or not target.hostname
                or target.username is not None or target.password is not None
                or target.fragment or origin(base) != origin(target)):
            raise ProtocolError("CalDAV URLs must be same-origin HTTP(S) URLs without credentials or fragments")
        return url

    async def _request(self, method: str, url: str, *, sync_report: bool = False, **kwargs) -> httpx.Response:
        target_url = self._url(url)
        try:
            async with self.client.stream(method, target_url, follow_redirects=False, **kwargs) as stream:
                chunks: list[bytes] = []
                total = 0
                async for chunk in stream.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_CALDAV_RESPONSE_BYTES:
                        raise ProtocolError("CalDAV response exceeded maximum size limit")
                    chunks.append(chunk)
                headers = httpx.Headers(
                    (k, v)
                    for k, v in stream.headers.multi_items()
                    if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
                )
                response = httpx.Response(
                    status_code=stream.status_code,
                    headers=headers,
                    content=b"".join(chunks),
                    request=stream.request,
                )
        except httpx.TransportError as exc:
            raise CalDAVError("CalDAV transport failure; write outcome may be uncertain") from exc
        if response.status_code in (401, 403):
            if response.status_code == 403 and sync_report:
                try:
                    error = _xml(response.content)
                except ProtocolError:
                    error = ET.Element("invalid")
                conditions = list(error)
                if (error.tag == f"{{{DAV}}}error" and len(conditions) == 1
                        and conditions[0].tag == f"{{{DAV}}}valid-sync-token"
                        and not len(conditions[0]) and not (conditions[0].text or "").strip()):
                    raise SyncTokenInvalid("The server no longer accepts the stored sync token")
            raise AuthenticationError("CalDAV authentication or permission denied")
        if sync_report and response.status_code in (405, 501):
            raise UnsupportedSyncCollection("The server does not support sync-collection REPORT")
        if response.status_code == 404:
            raise NotFoundError("CalDAV resource not found")
        if response.status_code == 412:
            raise ConflictError("CalDAV precondition failed")
        if response.status_code in (400, 405, 415, 422):
            raise ProtocolError(f"Unexpected CalDAV status {response.status_code}")
        return response

    async def _properties(self, url: str, depth: int, names: list[tuple[str, str]]):
        url = self._url(url)
        root = ET.Element(f"{{{DAV}}}propfind")
        prop = ET.SubElement(root, f"{{{DAV}}}prop")
        for namespace, name in names:
            ET.SubElement(prop, f"{{{namespace}}}{name}")
        response = await self._request("PROPFIND", url, content=ET.tostring(root), headers={"Depth": str(depth), "Content-Type": "application/xml; charset=utf-8"})
        if response.status_code != 207:
            raise ProtocolError(f"Expected DAV multistatus, received {response.status_code}")
        tree = _xml(response.content)
        if tree.tag != f"{{{DAV}}}multistatus":
            raise ProtocolError("Expected DAV multistatus root")
        if any(element.tag in {f"{{{DAV}}}error", f"{{{DAV}}}number-of-matches-within-limits"} for element in tree.iter()):
            raise ProtocolError("DAV listing contains an error or partial-result indicator")
        results = []
        seen_urls = set()
        for item in tree:
            if item.tag == f"{{{DAV}}}responsedescription":
                continue
            if item.tag != f"{{{DAV}}}response":
                raise ProtocolError("Unexpected DAV multistatus child")
            if any(child.tag not in {f"{{{DAV}}}{name}" for name in ("href", "propstat", "status", "responsedescription")} for child in item):
                raise ProtocolError("Unexpected DAV response child")
            hrefs = item.findall(f"{{{DAV}}}href")
            if len(hrefs) != 1 or not hrefs[0].text:
                raise ProtocolError("DAV response requires one href")
            resource_url = self._url(hrefs[0].text, url)
            if resource_url in seen_urls:
                raise ProtocolError("Duplicate DAV resource URL")
            seen_urls.add(resource_url)
            status = item.find(f"{{{DAV}}}status")
            if status is not None:
                raise ProtocolError(f"DAV resource status {_status(status.text)}")
            props = {}
            propstats = item.findall(f"{{{DAV}}}propstat")
            if not propstats:
                raise ProtocolError("Missing DAV propstat")
            seen_properties = set()
            for part in propstats:
                if (len(part.findall(f"{{{DAV}}}status")) != 1
                        or len(part.findall(f"{{{DAV}}}prop")) != 1
                        or any(child.tag not in {f"{{{DAV}}}{name}" for name in ("prop", "status", "responsedescription")} for child in part)):
                    raise ProtocolError("Invalid DAV propstat children")
                code = _status(part.findtext(f"{{{DAV}}}status"))
                values = part.find(f"{{{DAV}}}prop")
                if values is None:
                    raise ProtocolError("Missing DAV prop")
                for value in values:
                    if value.tag in seen_properties:
                        raise ProtocolError("Duplicate or contradictory DAV property")
                    seen_properties.add(value.tag)
                if code == 404:
                    continue
                if code != 200:
                    raise ProtocolError(f"DAV property status {code}")
                for value in values:
                    if value.tag in props:
                        raise ProtocolError("Duplicate DAV property")
                    props[value.tag] = value
            results.append((resource_url, props))
        return results

    async def discover_calendars(self) -> list[Calendar]:
        async def href_property(url, namespace, name):
            rows = await self._properties(url, 0, [(namespace, name)])
            matches = [props[f"{{{namespace}}}{name}"] for resource, props in rows if resource == self._url(url) and f"{{{namespace}}}{name}" in props]
            if len(matches) != 1:
                raise ProtocolError(f"Missing or ambiguous {name}")
            href = matches[0].findtext(f"{{{DAV}}}href")
            if not href:
                raise ProtocolError(f"Missing {name} href")
            return self._url(href, url)
        principal = await href_property(self.base_url, DAV, "current-user-principal")
        home = await href_property(principal, CAL, "calendar-home-set")
        rows = await self._properties(home, 1, [(DAV, "resourcetype"), (DAV, "displayname"), (DAV, "current-user-privilege-set"), (CAL, "supported-calendar-component-set")])
        calendars = []
        for url, props in rows:
            kind = props.get(f"{{{DAV}}}resourcetype")
            if kind is None or kind.find(f"{{{CAL}}}calendar") is None:
                continue
            privileges = props.get(f"{{{DAV}}}current-user-privilege-set", ET.Element("empty"))
            granted = {child.tag for privilege in privileges.findall(f"{{{DAV}}}privilege") for child in privilege}
            writable = f"{{{DAV}}}all" in granted or f"{{{DAV}}}write" in granted or {f"{{{DAV}}}{p}" for p in ("write-content", "bind", "unbind")} <= granted
            components = props.get(f"{{{CAL}}}supported-calendar-component-set", ET.Element("empty"))
            supports = any(c.get("name") == "VEVENT" for c in components.findall(f"{{{CAL}}}comp"))
            name = props.get(f"{{{DAV}}}displayname")
            calendars.append(Calendar(url, name.text or "" if name is not None else "", writable, supports))
        return calendars

    async def list_resources(self, calendar_url: str) -> list[RemoteResource]:
        rows = await self._properties(calendar_url, 1, [(DAV, "resourcetype"), (DAV, "getetag")])
        collection_url = self._url(calendar_url)
        collection_rows = [props for url, props in rows if url == collection_url]
        if len(collection_rows) != 1:
            raise ProtocolError("Listing requires exactly one requested collection response")
        collection_kind = collection_rows[0].get(f"{{{DAV}}}resourcetype")
        if collection_kind is None or collection_kind.find(f"{{{DAV}}}collection") is None:
            raise ProtocolError("Requested resource is not a DAV collection")
        parent_path = unquote(urlsplit(collection_url).path).rstrip("/") + "/"
        resources = []
        for url, props in rows:
            if url == collection_url:
                continue
            target = urlsplit(url)
            path = unquote(target.path)
            member = path[len(parent_path):] if path.startswith(parent_path) else ""
            if target.query or not member.rstrip("/") or "/" in member.rstrip("/") or member.rstrip("/") in (".", ".."):
                raise ProtocolError("DAV response is not an immediate collection member")
            kind = props.get(f"{{{DAV}}}resourcetype")
            if kind is None:
                raise ProtocolError("Missing DAV resource type")
            if kind.find(f"{{{DAV}}}collection") is not None:
                continue
            etag = props.get(f"{{{DAV}}}getetag")
            resources.append(RemoteResource(url, _strong_etag(etag.text if etag is not None else None)))
        return resources

    async def supports_sync_collection(self, calendar_url: str) -> bool:
        rows = await self._properties(calendar_url, 0, [(DAV, "supported-report-set")])
        matches = [props for url, props in rows if url == self._url(calendar_url)]
        if len(matches) != 1:
            raise ProtocolError("Expected exactly one requested collection response")
        reports = matches[0].get(f"{{{DAV}}}supported-report-set")
        if reports is None:
            return False
        supported = False
        for report in reports:
            if (report.tag != f"{{{DAV}}}supported-report" or len(report) != 1
                    or (report.text or "").strip()):
                raise ProtocolError("Invalid supported-report-set shape")
            grammar = report[0]
            if (grammar.tag != f"{{{DAV}}}report" or len(grammar) != 1 or len(grammar[0])
                    or (grammar.text or "").strip() or (grammar[0].text or "").strip()):
                raise ProtocolError("Invalid supported report shape")
            supported |= grammar[0].tag == f"{{{DAV}}}sync-collection"
        return supported

    async def sync_collection(self, calendar_url: str, token: str | None = None) -> SyncResult:
        """RFC 6578 incremental collection report; token=None requests the initial set."""
        url = self._url(calendar_url)
        root = ET.Element(f"{{{DAV}}}sync-collection")
        sync = ET.SubElement(root, f"{{{DAV}}}sync-token")
        if token is not None:
            sync.text = _token(token)
        ET.SubElement(root, f"{{{DAV}}}sync-level").text = "1"
        prop = ET.SubElement(root, f"{{{DAV}}}prop")
        ET.SubElement(prop, f"{{{DAV}}}getetag")
        response = await self._request("REPORT", url, sync_report=True, content=ET.tostring(root), headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"})
        if response.status_code != 207:
            raise ProtocolError(f"Expected DAV multistatus, received {response.status_code}")
        tree, new_token = _report_multistatus(response.content)
        collection = urlsplit(url)
        parent_path = unquote(collection.path).rstrip("/") + "/"
        changes = []
        seen = set()
        for item in tree:
            if item.tag != f"{{{DAV}}}response":
                continue
            if any(child.tag not in {f"{{{DAV}}}{name}" for name in ("href", "propstat", "status", "responsedescription")}
                   for child in item):
                raise ProtocolError("Unexpected DAV response child")
            hrefs = item.findall(f"{{{DAV}}}href")
            if len(hrefs) != 1 or not hrefs[0].text:
                raise ProtocolError("DAV response requires one href")
            href = hrefs[0]
            if (len(href) or any(char.isspace() or ord(char) < 32 for char in href.text)
                    or "?" in href.text or "#" in href.text
                    or any(part in (".", "..") for part in unquote(urlsplit(href.text).path).split("/"))):
                raise ProtocolError("Invalid DAV member href")
            resource_url = self._url(href.text, url)
            target = urlsplit(resource_url)
            path = unquote(target.path)
            member = path[len(parent_path):] if path.startswith(parent_path) else ""
            if target.query or not member or "/" in member or "\\" in member:
                raise ProtocolError("DAV response is not an immediate collection member")
            if path in seen:
                raise ProtocolError("Duplicate DAV resource URL")
            seen.add(path)
            statuses = item.findall(f"{{{DAV}}}status")
            propstats = item.findall(f"{{{DAV}}}propstat")
            if statuses:
                if len(statuses) != 1 or propstats or len(statuses[0]):
                    raise ProtocolError("Invalid DAV resource status shape")
                code = _status(statuses[0].text)
                if code != 404:
                    raise ProtocolError(f"Unexpected DAV resource status {code}")
                changes.append(SyncChange(resource_url, None))
                continue
            if not propstats:
                raise ProtocolError("Missing DAV propstat")
            properties = set()
            etag = None
            for part in propstats:
                statuses = part.findall(f"{{{DAV}}}status")
                values = part.findall(f"{{{DAV}}}prop")
                if (len(statuses) != 1 or len(values) != 1 or len(statuses[0])
                        or any(child.tag not in {f"{{{DAV}}}{name}" for name in ("status", "prop", "responsedescription")} for child in part)):
                    raise ProtocolError("Invalid DAV propstat children")
                code = _status(statuses[0].text)
                if code not in (200, 404):
                    raise ProtocolError(f"Unexpected DAV property status {code}")
                for value in values[0]:
                    if value.tag in properties:
                        raise ProtocolError("Duplicate or contradictory DAV property")
                    properties.add(value.tag)
                    if value.tag == f"{{{DAV}}}getetag":
                        if code != 200 or len(value):
                            raise ProtocolError("Sync changes require a scalar successful ETag")
                        etag = _strong_etag(value.text)
            if etag is None:
                raise ProtocolError("Sync-collection changes require one ETag")
            changes.append(SyncChange(resource_url, etag))
        return SyncResult(new_token, tuple(changes))

    async def get_resource(self, url: str) -> RemoteResource:
        response = await self._request("GET", url)
        if response.status_code != 200:
            raise ProtocolError(f"Unexpected GET status {response.status_code}")
        return RemoteResource(str(response.request.url), _strong_etag(response.headers.get("etag")), response.content)

    async def put_resource(self, url: str, payload: bytes, *, etag: str | None = None) -> RemoteResource:
        """Create if etag is None; otherwise update only the supplied strong version."""
        if not isinstance(payload, bytes):
            raise TypeError("Calendar payload must be bytes")
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        headers.update({"If-None-Match": "*"} if etag is None else {"If-Match": _strong_etag(etag)})
        response = await self._request("PUT", url, content=payload, headers=headers)
        if response.status_code not in (200, 201, 204):
            raise ProtocolError(f"Unexpected PUT status {response.status_code}; outcome may be uncertain")
        return RemoteResource(str(response.request.url), _strong_etag(response.headers.get("etag")), payload)

    async def delete_resource(self, url: str, *, etag: str) -> None:
        response = await self._request("DELETE", url, headers={"If-Match": _strong_etag(etag)})
        if response.status_code not in (200, 204):
            raise ProtocolError(f"Unexpected DELETE status {response.status_code}; outcome may be uncertain")
