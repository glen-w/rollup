"""Parse mbox messages into ParsedMessage records."""

from __future__ import annotations

import hashlib
import logging
import mailbox
import re
from collections.abc import Iterator
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from pathlib import Path

import html2text
from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from rollup.links import clean_href, is_http_href
from rollup.models import LinkItem, ParsedMessage
from rollup.reader_bodies import normalize_plaintext_layout
from rollup.source_identity import compute_source_key, normalize_list_id

logger = logging.getLogger(__name__)

BOILERPLATE_PREFIXES = (
    "unsubscribe",
    "view in browser",
    "manage preferences",
    "privacy policy",
)

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

# Block-ish tags that, when nested inside <a>, make html2text emit broken multi-line
# markdown links (opening "[" far from the closing "](url)").
_BLOCKISH_IN_ANCHOR = frozenset(
    {
        "table",
        "thead",
        "tbody",
        "tfoot",
        "tr",
        "td",
        "th",
        "div",
        "section",
        "article",
        "header",
        "footer",
        "ul",
        "ol",
        "li",
        "blockquote",
        "pre",
        "hr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "p",
    }
)
_LABEL_HOST_TAGS = ("p", "span", "h1", "h2", "h3", "h4", "h5", "h6")
_LABEL_MIN_LEN = 2
_LABEL_MAX_LEN = 160


def normalize_message_id(value: str) -> str:
    value = value.strip().strip("<>").lower()
    return " ".join(value.split())


def compute_message_key(
    message_id: str | None,
    folder_name: str,
    subject: str,
    sender: str,
    date_raw: str,
    body_text: str,
) -> tuple[str, tuple[str, ...]]:
    """Return (message_key, warnings)."""
    warnings: list[str] = []
    if message_id:
        mid = normalize_message_id(message_id)
        if mid:
            return f"mid:{mid}", tuple(warnings)
    warnings.append("no_message_id")
    chunk = body_text[:4096]
    payload = "\0".join([folder_name, subject, sender, date_raw, chunk])
    digest = hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()
    return f"fb:{digest}", tuple(warnings)


def normalize_body_for_hash(body: str) -> str:
    lines = [line.rstrip() for line in body.splitlines()]
    out: list[str] = []
    blank = False
    for line in lines:
        if not line.strip():
            if not blank:
                out.append("")
            blank = True
        else:
            out.append(line)
            blank = False
    return "\n".join(out).strip()


def compute_content_hash(body_text: str) -> str:
    """SHA-256 of whitespace-normalised body (uses post max-body-chars text)."""
    normalized = normalize_body_for_hash(body_text)
    return hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()


def _decode_header_value(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _parse_date(date_raw: str) -> tuple[datetime | None, str | None]:
    """Parse a Date header. Missing/invalid dates are not fatal parse errors.

    Returns (datetime|None, anomaly_code|None). Anomaly codes:
    - date_invalid: raw present but unparseable (message still usable as undated)
    - None: missing date or successfully parsed
    """
    if not date_raw.strip():
        return None, None
    try:
        dt = parsedate_to_datetime(date_raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return dt, None
    except Exception:
        return None, "date_invalid"


def _get_payload_text(part, max_bytes: int = 5_000_000) -> str:
    try:
        payload = part.get_payload(decode=True)
        if payload is None:
            raw = part.get_payload()
            return raw if isinstance(raw, str) else ""
        charset = part.get_content_charset() or "utf-8"
        return payload[:max_bytes].decode(charset, errors="replace")
    except Exception:
        return ""


def _simplify_complex_anchors(soup: BeautifulSoup) -> None:
    """Flatten block-level / nested anchors before html2text.

    Email HTML often wraps whole cards (tables, nested links, images) in one
    ``<a href>``. html2text then emits ``[`` at the start and ``](url)`` after
    later title text — sometimes on a different line and without a matching
    opener nearby — so reader markdown looks like ``Title ](url)``.
    """
    for a in list(reversed(soup.find_all("a", href=True))):
        if not isinstance(a, Tag):
            continue
        href = str(a.get("href") or "").strip()
        has_nested = a.find("a", href=True) is not None
        has_block = a.find(_BLOCKISH_IN_ANCHOR) is not None
        if not has_nested and not has_block:
            continue
        label_host: Tag | None = None
        for cand in reversed(a.find_all(_LABEL_HOST_TAGS)):
            if not isinstance(cand, Tag):
                continue
            if cand.find("a", href=True) is not None:
                continue
            text = " ".join(cand.get_text(" ", strip=True).split())
            if _LABEL_MIN_LEN <= len(text) <= _LABEL_MAX_LEN:
                label_host = cand
                break
        a.unwrap()
        if label_host is None or not href.startswith(("http://", "https://")):
            continue
        if label_host.find("a", href=True) is not None:
            continue
        text = " ".join(label_host.get_text(" ", strip=True).split())
        if not (_LABEL_MIN_LEN <= len(text) <= _LABEL_MAX_LEN):
            continue
        new_a = soup.new_tag("a", href=href)
        new_a.string = text
        label_host.clear()
        label_host.append(new_a)


def _pad_table_cells(soup: BeautifulSoup) -> None:
    """Separate adjacent table cells so ``ignore_tables`` does not glue words."""
    for cell in soup.find_all(["td", "th"]):
        if isinstance(cell, Tag):
            cell.append(NavigableString(" "))
    for tr in soup.find_all("tr"):
        if isinstance(tr, Tag):
            tr.append(soup.new_tag("br"))


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "object", "embed"]):
        tag.decompose()
    _simplify_complex_anchors(soup)
    # Newsletter HTML is almost always layout tables; default html2text emits
    # GFM pipe tables (``|`` / ``---``) that pollute reader plaintext.
    _pad_table_cells(soup)
    cleaned = str(soup)
    converter = html2text.HTML2Text()
    converter.ignore_links = False
    converter.ignore_images = True
    converter.ignore_tables = True
    converter.body_width = 0
    return normalize_plaintext_layout(converter.handle(cleaned))


def _extract_html_features(html: str) -> tuple[int, int, int]:
    soup = BeautifulSoup(html, "html.parser")
    headings = soup.find_all(re.compile(r"^h[1-6]$", re.I))
    links = soup.find_all("a", href=True)
    breaks = len(soup.find_all("hr"))
    return len(headings), len(links), breaks


def _context_snippet(text: str | None, max_len: int = 140) -> str | None:
    if text is None:
        return None
    collapsed = " ".join(text.split()).strip()
    if not collapsed:
        return None
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 1].rstrip() + "…"


def _link_context(tag: Tag, anchor_text: str | None) -> str | None:
    """Return surrounding text for a link, walking up ancestors when parent is anchor-only."""
    anchor_clean = " ".join((anchor_text or "").split()).strip()
    anchor_lc = anchor_clean.lower()
    parent = tag.parent
    parent_text = (
        " ".join(parent.get_text(" ", strip=True).split()).strip() if parent else ""
    )
    if (
        parent_text
        and anchor_lc
        and parent_text.lower() != anchor_lc
        and len(parent_text) > len(anchor_clean)
    ):
        return _context_snippet(parent_text)
    ancestor = parent
    for _ in range(3):
        if ancestor is None:
            break
        ancestor = ancestor.parent
        if ancestor is None or ancestor.name in {"body", "html", "[document]"}:
            break
        text = " ".join(ancestor.get_text(" ", strip=True).split()).strip()
        if text and anchor_lc and text.lower() != anchor_lc and len(text) > len(anchor_clean):
            return _context_snippet(text)
    return _context_snippet(parent_text) if parent_text else None


def _extract_links_from_html(html: str) -> list[LinkItem]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[LinkItem] = []
    for source_index, tag in enumerate(soup.find_all("a", href=True)):
        if not isinstance(tag, Tag):
            continue
        href_attr = tag.get("href")
        if not href_attr:
            continue
        href = clean_href(str(href_attr).strip())
        if is_http_href(href):
            anchor_text = _context_snippet(tag.get_text(" ", strip=True), max_len=80)
            links.append(
                LinkItem(
                    href=href,
                    text=anchor_text,
                    context=_link_context(tag, anchor_text),
                    source_index=source_index,
                )
            )
    return links


def _extract_raw_urls_from_html_text(html: str, start_index: int = 0) -> list[LinkItem]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[LinkItem] = []
    offset = 0
    for node in soup.find_all(string=True):
        if not isinstance(node, NavigableString):
            continue
        parent = node.parent
        if parent and parent.name in {"a", "script", "style"}:
            continue
        text = str(node)
        for match in URL_RE.finditer(text):
            href = clean_href(match.group(0))
            if not is_http_href(href):
                continue
            links.append(
                LinkItem(
                    href=href,
                    text=None,
                    context=_context_snippet(
                        text[max(0, match.start() - 80) : match.end() + 80]
                    ),
                    source_index=start_index + offset,
                )
            )
            offset += 1
    return links


def _extract_links_from_plain_text(text: str, start_index: int = 0) -> list[LinkItem]:
    links: list[LinkItem] = []
    offset = 0
    for match in URL_RE.finditer(text):
        href = clean_href(match.group(0))
        if not is_http_href(href):
            continue
        links.append(
            LinkItem(
                href=href,
                text=None,
                context=_context_snippet(
                    text[max(0, match.start() - 80) : match.end() + 80]
                ),
                source_index=start_index + offset,
            )
        )
        offset += 1
    return links


def _collect_link_items(plain: str, html: str | None) -> list[LinkItem]:
    urls: list[LinkItem] = []
    if html:
        urls.extend(_extract_links_from_html(html))
        urls.extend(_extract_raw_urls_from_html_text(html, start_index=len(urls)))
    urls.extend(_extract_links_from_plain_text(plain, start_index=len(urls)))
    return urls


_HTML_TAG_MARKERS = (
    "<div",
    "</div",
    "<table",
    "</table",
    "<td",
    "</td",
    "<tr",
    "<span",
    "<p ",
    "<p>",
    "</p>",
    "<br",
    "<style",
    "<meta",
    "<img",
    "<a ",
    "<a>",
    "</a>",
    "<h1",
    "<h2",
    "<h3",
    "<h4",
    "<h5",
    "<h6",
    "<ul",
    "<ol",
    "<li",
    "<font",
    "<center",
    "<tbody",
    "<thead",
    "<strong",
    "<em>",
    "<b>",
    "<i>",
    "<!--[if",
)


def _looks_like_html(text: str) -> bool:
    """True when text is clearly an HTML document, not readable plaintext.

    Some senders (notably HTML-only marketing mail) put a full HTML document in
    the text/plain part. Prefer converted HTML over that dump.
    """
    # Strip BOM and leading whitespace so prologue checks stay reliable.
    sample = text.lstrip("\ufeff \t\r\n")[:1200].lower()
    if not sample:
        return False
    if sample.startswith(
        ("<!doctype", "<html", "<head", "<body", "<!--[if")
    ):
        return True
    open_angles = sample.count("<")
    close_angles = sample.count(">")
    if open_angles < 3 or close_angles < 3:
        return False
    tag_hits = sum(1 for marker in _HTML_TAG_MARKERS if marker in sample)
    if tag_hits >= 2:
        return True
    # Dense markup without recognisable tag names (obfuscated / unusual tags).
    if open_angles >= 8 and (open_angles / max(len(sample), 1)) > 0.04:
        return True
    return False


def _ensure_plaintext_body(text: str) -> str:
    """Convert residual HTML document dumps to plaintext."""
    if text and _looks_like_html(text):
        return _html_to_text(text)
    return text


def _choose_body(plain: str, html_text: str) -> str:
    plain = plain.strip()
    html_text = html_text.strip()
    if plain and _looks_like_html(plain):
        if not html_text:
            # text/plain was an HTML dump with no text/html alternative.
            return _html_to_text(plain)
        # Bogus text/plain HTML dump — keep converted HTML only.
        plain = ""
    if not plain and not html_text:
        return ""
    if not plain:
        return html_text
    if not html_text:
        return _ensure_plaintext_body(plain)
    # Prefer longer substantive text when difference is significant
    if len(html_text) > len(plain) * 1.25:
        chosen = html_text
    elif len(plain) > len(html_text) * 1.25:
        chosen = plain
    else:
        # Tie-break: more structure (headings/links proxy via length of lines)
        plain_lines = sum(1 for line in plain.splitlines() if line.strip())
        html_lines = sum(1 for line in html_text.splitlines() if line.strip())
        chosen = html_text if html_lines > plain_lines else plain
    return _ensure_plaintext_body(chosen)


def _make_preview(body_text: str) -> str:
    if not body_text:
        return ""
    lines = body_text.splitlines()
    filtered: list[str] = []
    for i, line in enumerate(lines):
        if i < 5 and any(line.lower().startswith(p) for p in BOILERPLATE_PREFIXES):
            continue
        filtered.append(line)
    text = "\n".join(filtered).strip() or body_text.strip()
    if len(text) <= 500:
        return text
    snippet = text[:500]
    if " " in snippet:
        snippet = snippet.rsplit(" ", 1)[0]
    return snippet + "…"


def _read_time_minutes(body_text: str) -> int:
    words = len(body_text.split())
    return max(1, round(words / 200))


def _walk_parts(msg) -> tuple[str, str | None]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disposition = part.get_content_disposition()
            if disposition in ("attachment", "inline") and part.get_filename():
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                plain_parts.append(_get_payload_text(part))
            elif ctype == "text/html":
                html_parts.append(_get_payload_text(part))
    else:
        ctype = msg.get_content_type()
        if ctype == "text/plain":
            plain_parts.append(_get_payload_text(msg))
        elif ctype == "text/html":
            html_parts.append(_get_payload_text(msg))
    plain = "\n\n".join(p for p in plain_parts if p.strip())
    html_raw = "\n\n".join(p for p in html_parts if p.strip()) or None
    return plain, html_raw


def parse_message(
    msg,
    folder_name: str,
    relative_folder_path: str,
    max_body_chars: int,
    max_display_links: int,
) -> ParsedMessage:
    """Parse one email message.

    ``max_body_chars`` truncates extracted body text before content_hash,
    classification, and preview. LLM input may be truncated further via
    ``max_chars_for_llm`` at summarisation time.
    """
    subject = _decode_header_value(msg.get("Subject"))
    sender = _decode_header_value(msg.get("From"))
    date_raw = msg.get("Date", "") or ""
    date_parsed, date_anomaly = _parse_date(date_raw)
    message_id_header = msg.get("Message-ID")
    list_id_raw = None
    if hasattr(msg, "get_all"):
        list_vals = msg.get_all("List-ID") or msg.get_all("List-Id") or []
        for candidate in list_vals:
            if candidate is not None and str(candidate).strip():
                list_id_raw = str(candidate)
                break
    if list_id_raw is None:
        list_id_raw = msg.get("List-ID") or msg.get("List-Id")
    list_id = normalize_list_id(list_id_raw)
    source_key = compute_source_key(
        msg, list_id_header=list_id_raw, from_header=sender
    )

    plain, html_raw = _walk_parts(msg)
    # text/plain that is actually an HTML document: treat as HTML source when
    # there is no real text/html part (or discard in favour of text/html).
    if plain and _looks_like_html(plain) and not html_raw:
        html_raw = plain
        plain = ""
    html_text = _html_to_text(html_raw) if html_raw else ""
    body_text = _choose_body(plain, html_text)
    # Final guard: never keep a document-level HTML dump as body_text.
    body_text = _ensure_plaintext_body(body_text)
    # Drop residual html2text layout chrome (pipes, separators, HR-only lines).
    body_text = normalize_plaintext_layout(body_text)

    warnings: list[str] = []
    if date_anomaly:
        warnings.append(date_anomaly)

    if len(body_text) > max_body_chars:
        body_text = body_text[:max_body_chars]
        warnings.append("body_truncated")

    if not body_text.strip():
        # Empty body with useful subject is a valid short notification, not fatal.
        warnings.append("empty_body")

    if html_raw:
        html_heading_count, html_link_count, html_section_break_count = (
            _extract_html_features(html_raw)
        )
    else:
        html_heading_count = html_link_count = html_section_break_count = 0

    del max_display_links
    link_items = tuple(_collect_link_items(plain, html_raw))
    links = tuple(item.href for item in link_items)
    message_key, key_warnings = compute_message_key(
        message_id_header, folder_name, subject, sender, date_raw, body_text
    )
    warnings.extend(key_warnings)
    content_hash = compute_content_hash(body_text)
    preview = _make_preview(body_text)

    return ParsedMessage(
        message_key=message_key,
        content_hash=content_hash,
        folder_name=folder_name,
        relative_folder_path=relative_folder_path,
        subject=subject or "(no subject)",
        sender=sender or "(unknown)",
        date_raw=date_raw,
        date_parsed=date_parsed,
        body_text=body_text,
        body_html=html_raw,
        html_heading_count=html_heading_count,
        html_link_count=html_link_count,
        html_section_break_count=html_section_break_count,
        links=links,
        link_items=link_items,
        read_time_minutes=_read_time_minutes(body_text),
        preview=preview,
        parse_warnings=tuple(warnings),
        source_key=source_key,
        list_id=list_id,
    )


def _is_thunderbird_maildir(path: Path) -> bool:
    from rollup.discovery import _is_thunderbird_maildir

    return _is_thunderbird_maildir(path)


def _iter_parsed_maildir(
    maildir_root: Path,
    folder_name: str,
    relative_folder_path: str,
    max_body_chars: int,
    max_display_links: int,
) -> Iterator[tuple[ParsedMessage | None, str | None]]:
    from email import message_from_bytes

    cur = maildir_root / "cur"
    try:
        paths = sorted(
            (p for p in cur.iterdir() if p.is_file() and not p.name.startswith(".")),
            key=lambda p: p.name.lower(),
        )
    except OSError as exc:
        yield None, f"maildir open failed: {exc}"
        return
    for eml_path in paths:
        try:
            raw = eml_path.read_bytes()
            msg = message_from_bytes(raw)
            parsed = parse_message(
                msg,
                folder_name,
                relative_folder_path,
                max_body_chars,
                max_display_links,
            )
            yield parsed, None
        except Exception as exc:
            yield None, str(exc)


def iter_parsed_messages(
    mbox_path: Path,
    folder_name: str,
    relative_folder_path: str,
    max_body_chars: int,
    max_display_links: int,
) -> Iterator[tuple[ParsedMessage | None, str | None]]:
    """Yield (message, error) per mbox or Thunderbird maildir entry."""
    if _is_thunderbird_maildir(mbox_path):
        yield from _iter_parsed_maildir(
            mbox_path,
            folder_name,
            relative_folder_path,
            max_body_chars,
            max_display_links,
        )
        return
    try:
        mbox = mailbox.mbox(str(mbox_path), create=False)
    except Exception as exc:
        yield None, f"mbox open failed: {exc}"
        return
    try:
        for key in mbox.keys():
            try:
                msg = mbox[key]
                if msg is None:
                    continue
                parsed = parse_message(
                    msg,
                    folder_name,
                    relative_folder_path,
                    max_body_chars,
                    max_display_links,
                )
                yield parsed, None
            except Exception as exc:
                yield None, str(exc)
    finally:
        mbox.close()


def parse_mbox_folder(
    folder,
    max_body_chars: int,
    max_display_links: int,
) -> tuple[list[ParsedMessage], int, list[str]]:
    """Parse all messages in a folder. Returns (messages, error_count, folder_errors)."""
    messages: list[ParsedMessage] = []
    errors = 0
    folder_errors: list[str] = []
    for parsed, err in iter_parsed_messages(
        folder.mbox_path,
        folder.folder_name,
        folder.relative_path,
        max_body_chars,
        max_display_links,
    ):
        if err and parsed is None and err.startswith("mbox open failed:"):
            folder_errors.append(err)
            break
        if err:
            errors += 1
            logger.debug("Parse error in %s: %s", folder.mbox_path, err)
            continue
        if parsed:
            messages.append(parsed)
    return messages, errors, folder_errors
