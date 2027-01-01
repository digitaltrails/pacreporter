#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Contributors to pacreporter <https://github.com/digitaltrails/pacreporter>
# SPDX-License-Identifier: GPL-2.0-or-later
"""
Pacman and AUR update reporter
Generates HTML report + desktop notification (inlined notifier)
Includes change notes from Arch GitLab / AUR cgi (best-effort)

Mostly vibe-coded using DeepSeek.
"""

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

import notify2
from gi.repository import GLib

# Will match for all Arch based OS's.
ARCH_OS_ID = "arch"

PACREPORTER_VERSION="1.0.0"

AUTOSTART_DIR = Path.home() / ".config" / "autostart"
AUTOSTART_FILE = AUTOSTART_DIR / "pacreporter.desktop"

LOG_PATH = Path.home() / ".cache" / "pacreporter.log"

REPORT_KEEP = 10

NET_TIMEOUT = 3  # seconds per request

NOTIFICATION_TIMEOUT = 5 * 60 * 1000

@dataclass
class NewsFeed:
    key: str
    os_id: str
    feed_url: str
    site_link: str
    title: str = ""
    max_items: int = 10
    max_days: int = 21
    universal: bool = False

NEWS_FEEDS = [
    NewsFeed(key=ARCH_OS_ID,
             os_id=ARCH_OS_ID,
             feed_url="https://archlinux.org/feeds/news/",
             site_link="https://archlinux.org/news/",
             title="Arch",
             universal=True),
    NewsFeed(key="endeavouros-important-notifications",
             os_id="endeavouros",
             feed_url="https://forum.endeavouros.com/c/important-notifications/125.rss",
             site_link="https://forum.endeavouros.com/c/important-notifications/125",
             title="EndeavourOS - Important Notifications"),
    NewsFeed(key="endeavouros-announcements",
             os_id="endeavouros",
             feed_url="https://forum.endeavouros.com/c/announcements.rss",
             site_link="https://forum.endeavouros.com/c/announcements",
             title="EndeavourOS - Announcements"),
]

@dataclass
class NewsItem:
    title: str
    link: str
    date: datetime

# Search engine used for release-notes lookups.
# {query} is replaced with the URL-encoded search term.
SEARCH_ENGINES = {
    "google":     "https://www.google.com/search?q={query}",
    "duckduckgo": "https://duckduckgo.com/?q={query}",
    "brave":      "https://search.brave.com/search?q={query}",
}
DEFAULT_SEARCH_ENGINE = "google"

SEARCH_URL = SEARCH_ENGINES[DEFAULT_SEARCH_ENGINE]

CSS = '''
    body { font-family: system-ui, sans-serif; max-width: 1100px;
         margin: 2rem auto; padding: 0 1rem;
         background: #1a1b26; color: #c0caf5; }
    h1 { color: #7aa2f7; border-bottom: 2px solid #3b4261; padding-bottom: .5rem; }
    h2.official { color: #9ece6a; }
    h2.aur { color: #e0af68; }
    table { width: 100%; border-collapse: collapse; margin: 1rem 0; }
    th, td { padding: .5rem .75rem; text-align: left;
              border-bottom: 1px solid #3b4261; vertical-align: top; }
    th { background: #24283b; color: #7aa2f7; }
    tr:hover { background: #292e42; }
    a { color: #7dcfff; text-decoration: none; }
    a:hover { text-decoration: underline; }
    .note { color: #a9b1d6; font-size: .9rem; max-width: 360px;
            word-break: break-word; }
    .note .desc {
        color: #c0caf5;
        font-size: .9rem;
        font-weight: 500;
    }
    .note .changenote {
         color: #6671a2;
        font-size: .85rem;
        margin-top: 2px;
    }
    .empty { color: #565f89; font-style: italic; }
    .timestamp { color: #565f89; font-size: .9rem; margin-top: 2rem; }
    .news { background: #24283b; border-left: 3px solid #e0af68;
            padding: .75rem 1rem; margin: 1rem 0; border-radius: 4px; }
    .news h3 { color: #e0af68; margin: 0 0 .5rem 0; font-size: 1rem; }
    .news ul { margin: 0; padding-left: 1.2rem; }
    .news li { margin: .25rem 0; }
    .news a { color: #7dcfff; }
    .news.warn { color: #565f89; font-style: italic; }
    .news .news-date { color: #565f89; font-size: .8rem; margin-left: .4rem; }
    .banner { margin: 1rem 0; display: flex; flex-wrap: wrap; gap: .5rem; }
    .badge { display: inline-block; padding: .3rem .6rem; border-radius: 4px;
            font-size: .85rem; font-weight: 500; }
    .badge.reboot { background: #3b2a1a; color: #e0af68; border: 1px solid #e0af68; }
    .badge.pacnew { background: #2a3b2a; color: #9ece6a; border: 1px solid #9ece6a; }
    .badge.disk   { background: #3b1f1f; color: #f7768e; border: 1px solid #f7768e; }
    .badge.orphan { background: #24283b; color: #7aa2f7; border: 1px solid #3b4261; }
    .badge.cache  { background: #24283b; color: #c0caf5; border: 1px solid #c0caf5; }
    .badge.ignored { background: #24283b; color: #c0caf5; border: 1px solid #c0caf5; }
    .badge.upstream { background: #24283b; color: #9ece6a;
                  font-size: .75rem; font-weight: 500;
                  padding: 0 .3rem; border-radius: 3px;
                  margin-left: .3rem; vertical-align: middle; }
    h2.ignored { color: #565f89; }
    .hint { color: #565f89; font-size: .85rem; font-style: italic;
            margin: .25rem 0 1rem; }
    table.dim { opacity: .75; }
    table.dim th { background: #1f2335; color: #565f89; }
'''


DEFAULT_REPORT_DIR = Path.home() / ".cache"

CONFIG_DIR = Path.home() / ".config" / "pacreporter"
CONFIG_FILE = CONFIG_DIR / "config.toml"

def read_os_release():
    """Parse /etc/os-release into a dict. Returns {} if unreadable."""
    data = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                value = value.strip().strip('"').strip("'")
                data[key] = value
    except OSError:
        pass
    return data


OS_RELEASE = read_os_release()
OS_PRETTY_NAME = OS_RELEASE.get("PRETTY_NAME", "Arch Linux")
OS_ID = OS_RELEASE.get("ID", ARCH_OS_ID)

DISK_WARN_GB = 2  # warn below this much free space


# ---------------------------------------------------------------------------
# Update/info gathering
# ---------------------------------------------------------------------------

def run_cmd(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=30, check=False)
        return r.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return ""


def parse_updates(output):
    updates = []
    for line in output.splitlines():
        line = line.strip()
        if not line or "->" not in line:
            continue
        parts = line.split()
        try:
            i = parts.index("->")
        except ValueError:
            continue
        if i < 1 or i + 1 >= len(parts):
            continue
        new_raw = parts[i + 1]
        ignored = "[ignored]" in new_raw
        new_ver = new_raw.replace("[ignored]", "").strip()
        updates.append({
            "package": parts[0],
            "old": parts[i - 1],
            "new": new_ver,
            "ignored": ignored,
            "change_note": None,
            "description": None,
            "upstream_url": None,
        })
    return updates


def official_meta(package):
    """Return (description, url) from local pacman DB."""
    out = run_cmd(["pacman", "-Si", package])
    desc = url = None
    for line in out.splitlines():
        if line.startswith("Description") and ":" in line:
            desc = line.split(":", 1)[1].strip()
        elif line.startswith("URL") and ":" in line:
            url = line.split(":", 1)[1].strip()
    return desc, url


def aur_meta(package):
    """Return (description, url) from AUR RPC info (one call)."""
    url = f"https://aur.archlinux.org/rpc/v5/info?arg[]={urllib.parse.quote(package)}"
    data = fetch_url(url)
    if not data:
        return None, None
    try:
        results = json.loads(data).get("results", [])
        if results:
            r = results[0]
            return r.get("Description") or None, r.get("URL") or None
    except Exception:
        pass
    return None, None


def enrich_official(updates):
    for u in updates:
        u["description"], u["upstream_url"] = official_meta(u["package"])


def get_official_updates():
    """
    Normal updates via checkupdates (safe temp DB).
    Ignored updates via pacman -Qu (real DB, includes IgnorePkg).
    """
    normal = parse_updates(run_cmd(["checkupdates"]))
    all_updates = parse_updates(run_cmd(["pacman", "-Qu"]))

    normal_pkgs = {u["package"] for u in normal}
    ignored = [u for u in all_updates if u["package"] not in normal_pkgs]
    for u in ignored:
        u["ignored"] = True

    return normal + ignored


def get_aur_updates():
    for helper in ("paru", "yay"):
        out = run_cmd([helper, "-Qua"])
        if out:
            updates = parse_updates(out)
            for u in updates:
                u["source"] = "aur"
                u["description"], u["upstream_url"] = aur_meta(u["package"])
            return updates
    return []


def pacnew_count():
    """Count pending .pacnew and .pacsave files under /etc."""
    etc = Path("/etc")
    if not etc.is_dir():
        return 0
    count = 0
    for pattern in ("*.pacnew", "*.pacsave"):
        try:
            count += sum(1 for _ in etc.rglob(pattern))
        except OSError:
            pass
    return count


def reboot_needed(official_updates):
    """
    True if the running kernel is no longer the newest installed one,
    or if a kernel package is about to be updated.
    """
    # Signal 1: a kernel update is pending
    kernel_pkgs = {"linux", "linux-lts", "linux-zen", "linux-hardened"}
    reboot_due_to = [u for u in official_updates if u["package"] in kernel_pkgs]
    if reboot_due_to:
        print(f'Reboot needed: a kernel update is pending: {reboot_due_to}')
        return True

    # Signal 2: running kernel not among installed module trees (installed but not yet booted)
    running = os.uname().release
    modules_dir = Path("/usr/lib/modules")
    if modules_dir.is_dir():
        installed = [p.name for p in modules_dir.iterdir() if p.is_dir()]
        if installed and running not in installed:
            print(f'Reboot  needed: installed kernel module not yet booted: {installed}')
            return True

    return False


def is_new_upstream_version(u) -> bool:
    return upstream_version(u["old"]) != upstream_version(u["new"])


def disk_space_warnings():
    """
    Return a list of (mount, free_gb) for filesystems with less than
    DISK_WARN_GB free. Empty list if all is well.
    """
    warnings = []
    threshold = DISK_WARN_GB * 1024 ** 3
    for mount in ("/", "/var"):
        try:
            usage = shutil.disk_usage(mount)
            if usage.free < threshold:
                warnings.append((mount, usage.free / 1024 ** 3))
        except OSError:
            pass
    return warnings


def orphan_packages():
    """Return list of orphaned package names."""
    out = run_cmd(["pacman", "-Qdtq"])
    return [line.strip() for line in out.splitlines() if line.strip()]


def pacman_cache_size():
    """Return total size of /var/cache/pacman/pkg in bytes, or None."""
    pkg_dir = Path("/var/cache/pacman/pkg")
    if not pkg_dir.is_dir():
        return None
    total = 0
    try:
        for entry in pkg_dir.iterdir():
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        return None
    return total


# ---------------------------------------------------------------------------
# Change-note fetching (best-effort, short timeout)
# ---------------------------------------------------------------------------

def fetch_url(url, timeout=NET_TIMEOUT):
    """GET url, return bytes or None on any failure."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "update-summary/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def official_change_note(package):
    """Latest commit title from Arch packaging GitLab repo."""
    # pkgbase: strip any split-package suffix is tricky; use package name as-is
    # (for split packages the GitLab repo is named after pkgbase, which usually
    # equals the package name or a prefix; best-effort).
    if is_new_upstream_version(package):
        return None  # upstream bump — commit almost certainly upgpkg:, skip
    package_name = package['package']
    encoded = urllib.parse.quote(f"archlinux/packaging/packages/{package_name}", safe="")
    url = (f"https://gitlab.archlinux.org/api/v4/projects/{encoded}"
           f"/repository/commits?per_page=1")
    print(f"Fetching pacman reason: {package_name}")
    data = fetch_url(url)
    if not data:
        print(f"package {package_name} - update reason unavailable: failed to fetch")
        return None
    try:
        commits = json.loads(data)
        if commits and isinstance(commits, list):
            reason = commits[0].get("title", "unavailable (no title)")
            if re.match("^upgpkg: [0-9.-]+$", reason):
                return None
            else:
                return reason
        print(f"package {package_name} - update reason unavailable: reason unavailable (no commits)")
        return None
    except (json.JSONDecodeError, KeyError, IndexError):
        return "reason unavailable (parse error)"


def aur_change_note(package):
    """Latest commit title from AUR cgit Atom feed."""
    package_name = package['package']
    url = f"https://aur.archlinux.org/cgit/aur.git/atom/?h={urllib.parse.quote(package_name)}"
    print(f"Fetching AUR reason: {package_name}")
    data = fetch_url(url)
    if not data:
        print(f"AUR package {package_name} - update reason unavailable: failed to fetch")
        return None
    try:
        text = data.decode("utf-8", errors="replace")
        # Atom <title> inside <entry> — first occurrence after <entry>
        m = re.search(r"<entry>.*?<title[^>]*>(.*?)</title>", text, re.S)
        if m:
            return html.unescape(m.group(1).strip())
        print(f"AUR package {package_name} - update reason unavailable: reason unavailable (no entry)")
        return None
    except Exception:
        return "reason unavailable (parse error)"


def fill_change_notes(updates, fetcher, max_workers=8):
    """Fetch change note for each update; failures become readable strings."""
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(fetcher, updates))
    for u, note in zip(updates, results):
        u["change_note"] = note


def _parse_rss_date(text):
    """Parse RFC 2822 pubDate to a timezone-aware datetime, or None."""
    try:
        return parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None

def resolve_news_feeds(config):

    print(f"News-feeds: os_id list=[{ARCH_OS_ID}, {OS_ID}]")

    for feed in NEWS_FEEDS:
        print(f"News-feeds: default key={feed.key} os_id={feed.os_id} universal={feed.universal}")

    feeds = {feed.key:feed for feed in NEWS_FEEDS}  # copy so we don't mutate the default

    for f in config.get("news_feeds", []):
        if not isinstance(f, dict) or not f.get("key"):
            continue
        key = str(f["key"])

        if f.get("enabled", True) is False:
            feeds.pop(key, None)
            continue

        if not f.get("feed_url"):
            print(f"News-feeds: Config file feed definition {f["key"]} lacks a feed_url - skipping it.")
            continue
        try:
            feed = NewsFeed(
                key=key,
                os_id=str(f.get("os_id") or key),
                title=str(f.get("title") or key),
                feed_url=str(f["feed_url"]),
                site_link=str(f.get("site_link") or f["feed_url"]),
                max_items=int(f.get("max_items", 10)),
                max_days=(f.get("max_days", 21)),
                universal=bool(f.get("universal", False)),
            )
            print(f"News-feeds: config feed: key={feed.key} os_id={feed.os_id} universal={feed.universal}"
                  f"{(' [Overrides default]' if key in feeds else '')}")
            feeds[key] = feed
        except (TypeError, ValueError):
            continue
    return list(feeds.values())


def get_news_feed(news_feed: NewsFeed):
    """
    Fetch recent news from the RSS feed.
    Returns:
      - list of {"title", "link", "date"} dicts (possibly empty)
      - None on network/parse failure
    """
    truncated = False
    data = fetch_url(news_feed.feed_url)
    if not data:
        return None
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None

    cutoff = datetime.now(UTC) - timedelta(days=news_feed.max_days)

    news = []
    for item in root.findall("./channel/item"):
        title_el = item.find("title")
        link_el = item.find("link")
        date_el = item.find("pubDate")

        title = (title_el.text or "").strip() if title_el is not None else ""
        link = (link_el.text or "").strip() if link_el is not None else ""
        dt = _parse_rss_date(date_el.text if date_el is not None else "")

        if not title:
            continue
        # If date is missing/unparseable, keep the item (better than dropping)
        if dt is not None and dt < cutoff:
            continue

        news.append(NewsItem(title, link, dt))

        if len(news) >= news_feed.max_items:
            truncated = True
            break

    return news, truncated


# ---------------------------------------------------------------------------
# HTML report
# ---------------------------------------------------------------------------

def render_banner(official, ignored_official):
    bits = []
    if reboot_needed(official):
        bits.append('<span class="badge reboot">Reboot required after update</span>')
    pn = pacnew_count()
    if pn:
        bits.append(f'<span class="badge pacnew">{pn} .pacnew/.pacsave file(s) pending — run pacdiff</span>')

    for mount, free_gb in disk_space_warnings():
        bits.append(f'<span class="badge disk">Low disk space: {mount} has '
                    f'{free_gb:.1f} GB free</span>')

    if ignored_official:
        bits.append(f'<span class="badge ignored">{len(ignored_official)} package(s) ignored</span>')

    orphans = orphan_packages()
    if orphans:
        bits.append(f'<span class="badge orphan">{len(orphans)} orphaned '
                    f'package(s) — pacman -Qdtq</span>')

    cache = pacman_cache_size()
    if cache is not None and cache > 1 * 1024 ** 3:
        bits.append(f'<span class="badge cache">Pacman cache: '
                    f'{cache / 1024 ** 3:.1f} GB — paccache -r</span>')

    if not bits:
        return ""
    return f'<div class="banner">{"".join(bits)}</div>'

def render_news(news: list[NewsItem] | None, truncated, news_feed: NewsFeed):
    if news is None:
        return f'<div class="news warn">{news_feed.key} news unavailable (network/parse error)</div>'
    if not news:
        return ''  # nothing recent; omit the section entirely

    items_text = "".join(
        f'<li><a href="{n.link}" '
        f'target="_blank" rel="noopener">{html.escape(n.title)}</a>'
        + (f' <span class="news-date">{n.date.strftime("%Y-%m-%d")}</span>'
           if n.date else '')
        + '</li>'
        for n in news if n is not None
    )

    more = ""
    if truncated:
        more = ('<li class="news-more">'
                f'<a href="{news_feed.site_link}" target="_blank" '
                f'rel="noopener">More {news_feed.title if news_feed.title else news_feed.key} News →</a></li>')


    return (f'<div class="news"><h3>{news_feed.title if news_feed.title else news_feed.key} News (last {news_feed.max_days} days)</h3>'
            f'<ul>{items_text}{more}</ul></div>')


def search_url(package, version):
    clean_ver = upstream_version(version)
    query = f"linux {package} {clean_ver} release notes"
    return SEARCH_URL.format(query=html.escape(query))


def render_ignored_table(updates):
    if not updates:
        return ""
    rows = []
    for u in updates:
        url = search_url(u["package"], u["new"])
        note = html.escape(u["change_note"] or "")
        desc = html.escape(u.get("description") or "")
        rows.append(
            f'<tr><td>{package_name_cell(u)}</td>'
            f'<td>{html.escape(u["old"])}</td>'
            f'<td><a href="{url}" target="_blank" rel="noopener">'
            f'{html.escape(u["new"])}</a></td>'
            f'<td class="note"><div class="desc">{desc}</div>'
            f'<div class="changenote">{note}</div></td></tr>'
        )
    return (
        f'<h2 class="ignored">Ignored Pacman Updates ({len(updates)})</h2>'
        f'<p class="hint">Held back by IgnorePkg in pacman.conf — '
        f'will not be installed by pacman -Syu.</p>'
        f'<table class="dim"><thead><tr><th>Package</th><th>Old</th>'
        f'<th>New</th><th>Details</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table>'
    )


def upstream_version(version: str) -> str:
    v = re.sub(r"^\d+:", "", version)
    v = v.rsplit("-", 1)[0] if "-" in v else v
    return v


def package_name_cell(u):
    name = html.escape(u["package"])
    url = u.get("upstream_url")
    if url:
        desc = u.get("description") or ""
        safe_url = html.escape(url, quote=True)
        tip = f'title="{html.escape(desc, quote=True)}"' if desc else ""
        return (f'<a href="{safe_url}" target="_blank" rel="noopener" '
                f'{tip}>{name}</a>')
    return name


def version_cell(u):
    url = search_url(u["package"], u["new"])
    ver = html.escape(u["new"])
    link = f'<a href="{url}" target="_blank" rel="noopener">{ver}</a>'
    if is_new_upstream_version(u):
        link += ' <span class="badge upstream" title="New upstream version">▲</span>'
    return link


def note_cell(u):
    desc = html.escape(u.get("description") or "")
    note = html.escape(u.get("change_note") or "")
    return (
        f'<div class="desc">{desc}</div>'
        f'<div class="changenote">{note}</div>'
    )


def generate_html(official, aur, ignored_official, feeds):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    hostname = os.uname().nodename

    def table(updates, title, cls):
        if not updates:
            return f'<h2 class="{cls}">{title}</h2><p class="empty">No updates.</p>'
        rows = []
        for u in updates:
            name = html.escape(u["package"])
            if u.get("upstream_url"):
                name = package_name_cell(u)
            rows.append(
                f'<tr><td>{name}</td>'
                f'<td>{html.escape(u["old"])}</td>'
                f'<td>{version_cell(u)}</td>'
                f'<td class="note">{note_cell(u)}</td></tr>'
            )
        return (f'<h2 class="{cls}">{title} ({len(updates)})</h2>\n'
                f'<table><thead><tr><th>Package</th><th>Old</th>\n'
                f'<th>New</th><th>Description</th></tr></thead>\n'
                f'<tbody>{"\n".join(rows)}\n</tbody>\n</table>\n')

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<title>{OS_PRETTY_NAME} Update Report - {hostname} - {now}</title>
<style>
  {CSS}
</style></head><body>
<h1>{OS_PRETTY_NAME} Update Report - {hostname} - {now}</h1>
{render_banner(official, ignored_official)}
{''.join([render_news(*get_news_feed(news_feed), news_feed=news_feed) for news_feed in feeds if news_feed.universal or news_feed.os_id == OS_ID])}
{table(official, "Pacman Updates", "official")}
{table(aur, "AUR Updates", "aur")}
{render_ignored_table(ignored_official)}
<p class="timestamp">Generated at {now}<br/>
<a href="https://github.com/digitaltrails/pacreporter" target="_blank" rel="noopener noreferrer">pacreporter {PACREPORTER_VERSION}<a>
</p>
</body></html>"""


# ---------------------------------------------------------------------------
# Notifications
# Minimal notifier (inlined from notify_send_local.py)
# ---------------------------------------------------------------------------

class Notifier:
    _URGENCY = {
        "low": notify2.URGENCY_LOW,
        "normal": notify2.URGENCY_NORMAL,
        "critical": notify2.URGENCY_CRITICAL,
    }

    def __init__(self, app_name: str):
        notify2.init(app_name, mainloop="glib")
        self.loop = GLib.MainLoop()
        self._ctx = GLib.MainContext.default()
        self._id = 0
        self._active_notification = None

    def _drain_events(self):
        while self._ctx.pending():
            self._ctx.iteration(False)

    def notify(
        self,
        summary: str,
        body: str = "",
        *,
        icon: str = "",
        urgency: str = "normal",
        timeout: int = 10000,
        on_click=None,
    ) -> int:
        self._drain_events()  # In case user closed previous notification.

        n = notify2.Notification(summary, message=body, icon=icon)
        if self._id:
            n.id = self._id

        n.set_urgency(self._URGENCY.get(urgency, notify2.URGENCY_NORMAL))
        n.set_timeout(int(timeout))

        clicked = False

        def finish():
            if self.loop.is_running():
                self.loop.quit()

        def handle_closed(_n):
            self._id = 0
            self._active_notification = None
            finish()

        def handle_action(_n, _action):
            nonlocal clicked
            if not clicked:
                clicked = True
                if on_click:
                    on_click()
            finish()

        if on_click is not None:
            n.add_action("default", "Open Report", handle_action)

        n.connect("closed", handle_closed)
        self._active_notification = n

        n.show()
        self._id = n.id

        if on_click is not None:
            self.loop.run()

        return self._id


# ---------------------------------------------------------------------------
# XDG Autostart install/remove
# ---------------------------------------------------------------------------

def install_autostart():
    AUTOSTART_DIR.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).resolve()
    interpreter = sys.executable

    if __package__:
        exec_line = f"{interpreter} -m {__package__}"
    else:
        exec_line = f"{interpreter} {script}"

    desktop = f"""[Desktop Entry]
Type=Application
Name=Local Pacman+AUR Update Summary
Comment=Summarize Pacman and AUR updates at login
Exec={exec_line}
Icon=system-software-update
Terminal=false
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
"""
    AUTOSTART_FILE.write_text(desktop, encoding="utf-8")
    print(f"Autostart entry written: {AUTOSTART_FILE}")
    print(f"  Exec: {exec_line}")

def remove_autostart():
    """Remove the autostart entry if present."""
    if AUTOSTART_FILE.exists():
        AUTOSTART_FILE.unlink()
        print(f"Autostart entry removed: {AUTOSTART_FILE}")
    else:
        print(f"No autostart entry found at {AUTOSTART_FILE}")



# ---------------------------------------------------------------------------
# XDG desktop install/remove
# ---------------------------------------------------------------------------

DESKTOP_DIR = Path.home() / ".local" / "share" / "applications"
DESKTOP_FILE = DESKTOP_DIR / "pacreporter.desktop"

def install_desktop():
    """Write an XDG application entry so pacreporter appears in the menu."""
    DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).resolve()
    interpreter = sys.executable

    if __package__:
        exec_line = f"{interpreter} -m {__package__}"
    else:
        exec_line = f"{interpreter} {script}"

    desktop = f"""[Desktop Entry]
Type=Application
Name=Pacreporter
Comment=Generate an update report for pacman and AUR
Exec={exec_line}
Icon=system-software-update
Terminal=false
Categories=System;Utility;
Keywords=update;pacman;aur;report;
StartupNotify=false
"""
    DESKTOP_FILE.write_text(desktop, encoding="utf-8")
    print(f"Desktop entry written: {DESKTOP_FILE}")
    print(f"  Exec: {exec_line}")


def remove_desktop():
    if DESKTOP_FILE.exists():
        DESKTOP_FILE.unlink()
        print(f"Desktop entry removed: {DESKTOP_FILE}")
    else:
        print(f"No desktop entry found at {DESKTOP_FILE}")

# ---------------------------------------------------------------------------
# Config related
# ---------------------------------------------------------------------------

def create_config(config):
    """Write the effective configuration (defaults + current overrides) to config.toml."""
    if CONFIG_FILE.exists():
        print(f"Config file already exists: {CONFIG_FILE}")
        print("Remove it first, or edit it in place.")
        return False

    effective = {
        "report_dir": config.get("report_dir", str(DEFAULT_REPORT_DIR)),
        "search": config.get("search", DEFAULT_SEARCH_ENGINE),
    }
    feeds = resolve_news_feeds(config)

    content = format_config(effective, feeds)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".toml.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(CONFIG_FILE)

    print(f"Config file created: {CONFIG_FILE}")
    print(f"  {len(feeds)} news feed(s), report_dir, search")
    return True

def _toml_value(v):
    """Render a Python value as a TOML literal."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v)   # JSON string escaping is TOML-compatible
    raise TypeError(f"unsupported TOML value: {v!r}")


def format_config(config: dict, feeds: list[NewsFeed]) -> str:
    """Render the full config.toml as text."""
    lines = [
        "# pacreporter configuration",
        "#",
        "# Generated by `pacreporter --create-config`.",
        "# Edit values in place; delete the file to reset to built-in defaults.",
        "",
    ]

    # Flat settings first
    if "report_dir" in config:
        lines.append(f"report_dir = {_toml_value(config['report_dir'])}")
    if "search" in config:
        lines.append(f"search = {_toml_value(config['search'])}")
    if "report_dir" in config or "search" in config:
        lines.append("")

    # News feeds as [[news_feeds]] array of tables
    lines.append("# News feeds. One [[news_feeds]] block per feed.")
    lines.append("# A block whose key matches a built-in feed replaces it;")
    lines.append("# a new key adds a feed. Set enabled = false to remove a built-in.")
    lines.append("")
    for feed in feeds:
        lines.append("[[news_feeds]]")
        lines.append(f"key = {_toml_value(feed.key)}")
        lines.append(f"os_id = {_toml_value(feed.os_id)}")
        lines.append(f"title = {_toml_value(feed.title)}")
        lines.append(f"feed_url = {_toml_value(feed.feed_url)}")
        lines.append(f"site_link = {_toml_value(feed.site_link)}")
        lines.append(f"max_items = {_toml_value(feed.max_items)}")
        lines.append(f"max_days = {_toml_value(feed.max_days)}")
        lines.append(f"universal = {_toml_value(feed.universal)}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def load_config():
    """Read config.toml if present. Returns {} on missing/unreadable/invalid."""
    try:
        with open(CONFIG_FILE, "rb") as f:
            print(f"Reading config file: {CONFIG_FILE}")
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def save_config(**values):
    """Merge values into config.toml (atomic write)."""
    existing = load_config()
    existing.update({k: v for k, v in values.items() if v is not None})

    lines = ["# pacreporter configuration", ""]
    for key, value in existing.items():
        if isinstance(value, str):
            lines.append(f'{key} = "{value}"')
        elif isinstance(value, bool):
            lines.append(f"{key} = {'true' if value else 'false'}")
        else:
            lines.append(f"{key} = {value}")
    content = "\n".join(lines) + "\n"

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".toml.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(CONFIG_FILE)  # atomic on same filesystem


def resolve_report_dir(config):
    cfg = config.get("report_dir")
    if cfg:
        return Path(cfg).expanduser().resolve()
    return DEFAULT_REPORT_DIR


def resolve_search_engine(config):
    cfg = config.get("search")
    if cfg in SEARCH_ENGINES:
        return cfg
    return DEFAULT_SEARCH_ENGINE


def make_report_path(report_dir: Path) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return report_dir / f"pacreporter_{stamp}.html"


def prune_old_reports(report_dir: Path, keep: int):
    if keep <= 0:
        return
    reports = sorted(
        report_dir.glob("pacreporter_*.html"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in reports[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Pacman+AUR update summary: HTML report + desktop notification"
    )
    parser.add_argument(
        "--install-autostart", action="store_true",
        help="Write a XDG autostart/login entry for this script and exit."
    )
    parser.add_argument(
        "--remove-autostart", action="store_true",
        help="Remove the autostart entry and exit."
    )

    parser.add_argument(
        "--install-desktop", action="store_true",
        help="Write an XDG application entry so pacreporter appears in the menu, then exit."
    )

    parser.add_argument(
        "--remove-desktop", action="store_true",
        help="Remove the application entry and exit."
    )

    parser.add_argument(
        "--create-config", action="store_true",
        help="Write the current configuration to config.toml and exit."
    )

    parser.add_argument(
        "--no-notifications", action="store_true",
        help="Do not issue any desktop notifications."
    )

    parser.add_argument(
        "--browse", action="store_true",
        help="Open the report in the default web browser (optionally combine with --no-notifications)."
    )

    parser.add_argument(
        "--report-dir", metavar="DIR", type=Path,
        help="Directory to write reports into (default: ~/.cache) (value persists for subsequent runs)."
    )

    parser.add_argument(
        "--search", metavar="ENGINE",
        choices=sorted(SEARCH_ENGINES),
        default=None,
        help=("Search engine for release-notes links "
              f"({', '.join(sorted(SEARCH_ENGINES))}; default: {DEFAULT_SEARCH_ENGINE}) (value persists for subsequent runs).")
    )

    args = parser.parse_args()

    config = load_config()

    if args.report_dir is not None:
        if not args.create_config:
            save_config(report_dir=str(args.report_dir.expanduser().resolve()))
        config["report_dir"] = str(args.report_dir.expanduser().resolve())

    print(f'report_dir={config.get("report_dir", str(DEFAULT_REPORT_DIR))}')

    if args.search is not None:
        if not args.create_config:
            save_config(report_dir=str(args.report_dir.expanduser().resolve()))
        config["search"] = args.search

    print(f'search={config.get("search", DEFAULT_SEARCH_ENGINE)}')

    if args.install_autostart:
        install_autostart()
        return
    if args.remove_autostart:
        remove_autostart()
        return

    if args.install_desktop:
        install_desktop()
        return

    if args.remove_desktop:
        remove_desktop()
        return

    if args.create_config:
        create_config(config)
        return


    if not args.no_notifications:
        notifier = Notifier(f"Pacreporter - {OS_PRETTY_NAME}")
        notifier.notify(
            summary=f"{OS_PRETTY_NAME} Update Report",
            body="Checking for updates…",
            icon="system-software-update",
            urgency="low",
            timeout=0,  # don't auto-dismiss while we're working
        )

    report_dir = resolve_report_dir(config)
    search_engine = resolve_search_engine(config)
    feeds = resolve_news_feeds(config)

    global SEARCH_URL
    SEARCH_URL = SEARCH_ENGINES[search_engine]

    official_all = get_official_updates()
    ignored_official = [u for u in official_all if u["ignored"]]
    official = [u for u in official_all if not u["ignored"]]

    enrich_official(official)
    enrich_official(ignored_official)

    aur = get_aur_updates()

    if not args.no_notifications:
        notifier.notify(
            summary=f"{OS_PRETTY_NAME} Update Report",
            body=f"Official: {len(official)} | AUR: {len(aur)}\nFetching details…",
            icon="system-software-update",
            urgency="low",
            timeout=0
        )

    fill_change_notes(official, official_change_note)
    fill_change_notes(ignored_official, official_change_note)
    fill_change_notes(aur, aur_change_note)

    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = make_report_path(report_dir)

    report_path.write_text(generate_html(official, aur, ignored_official, feeds), encoding="utf-8")
    prune_old_reports(report_dir, REPORT_KEEP)

    latest = report_dir / "pacreporter.html"
    try:
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(report_path)
    except OSError:
        pass

    print(f"Pacman: {len(official)} | AUR: {len(aur)}")
    print(f"Report: {report_path}")

    if not args.no_notifications:

        body = (f"Pacman: {len(official)} | AUR: {len(aur)}")
        flags = []
        if reboot_needed(official):
            flags.append("reboot needed")
        pn = pacnew_count()
        if pn:
            flags.append(f"{pn} pacnew")
        disk = disk_space_warnings()
        if disk:
            flags.append(f"disk low ({disk[0][0]})")
        if ignored_official:
            flags.append(f"{len(ignored_official)} ignored")
        if flags:
            body += "\n⚠️ " + " · ".join(flags)
        body += f"\n☛ Click to open report"

        notifier.notify(
            summary=f"{OS_PRETTY_NAME} Update Report",
            body=body,
            icon="system-software-update",
            urgency="critical" if (reboot_needed(official) or disk) else "normal",
            timeout=NOTIFICATION_TIMEOUT,
            on_click=lambda: subprocess.run(
                ["xdg-open", str(report_path)], check=False),
        )

    if args.browse:
        subprocess.run(
            ["xdg-open", str(report_path)], check=False)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        log = LOG_PATH
        log.write_text(traceback.format_exc(), encoding="utf-8")
        raise
