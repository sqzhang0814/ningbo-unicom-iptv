#!/usr/bin/env python3
"""Sync and reorder the Ningbo Unicom (Zhejiang Unicom) unicast HLS playlist.

Runs on GitHub-hosted Actions (structure / filter / sort only).  It cannot
perform reliable playability probes from a Zhejiang Unicom source IP; those
results belong to the future home-NAS validator and are fed in via config
overrides (exclude_ids / exclude_names / extra_channels).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "config.json"
OUT_DIR = ROOT / "out"

EXTINF_RE = re.compile(r"^#EXTINF", re.IGNORECASE)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')
ID_RE = re.compile(r"/010/2/(\d+)")
CCTV_RE = re.compile(r"^CCTV(\d+)(\+)?$")

# "Everything else" (block 6) internal ordering. Satellite channels are handled
# separately: those without 4K come before this block, and the ordinary
# versions of 4K-capable satellites are the final fallback block.
REST_GROUP_ORDER = [
    "浙江省级",
    "浙江地方",
    "央视频道",
    "数字频道",
    "国际频道",
    "广播频道",
]


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def fetch(url: str, timeout: int = 30, attempts: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "ningbo-unicom-iptv-sync/1.0 (+GitHub Actions)",
                "Accept": "text/plain, application/vnd.apple.mpegurl, */*",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - retry any transport error
            last_err = exc
            if attempt < attempts:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"failed to fetch {url}: {last_err}")


def parse_m3u(text: str) -> tuple[str | None, list[dict]]:
    lines = [line.rstrip("\r") for line in text.split("\n")]
    header: str | None = None
    entries: list[dict] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped:
            i += 1
            continue
        if stripped.upper().startswith("#EXTM3U") and header is None:
            header = stripped
            i += 1
            continue
        if EXTINF_RE.match(stripped):
            j = i + 1
            while j < len(lines):
                candidate = lines[j].strip()
                if candidate and not candidate.startswith("#"):
                    break
                j += 1
            if j < len(lines):
                url = lines[j].strip()
                name = stripped.rsplit(",", 1)[1].strip() if "," in stripped else ""
                attrs = dict(ATTR_RE.findall(stripped))
                entries.append(
                    {
                        "name": name,
                        "attrs": attrs,
                        "extinf": stripped,
                        "url": url,
                        "order": len(entries),
                    }
                )
                i = j + 1
                continue
        i += 1
    return header, entries


def normalize_url(url: str, cfg: dict) -> tuple[str | None, str | None]:
    """Allow only configured netlocs and keep only whitelisted query keys."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None, "invalid-url"
    if parts.scheme != "http":
        return None, "scheme"
    if parts.netloc not in cfg["allowed_netlocs"]:
        return None, "host"
    allowed_keys = set(cfg.get("allowed_query_keys", ["virtualDomain"]))
    kept = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True) if k in allowed_keys]
    if not any(k == "virtualDomain" for k, _ in kept):
        kept.append(("virtualDomain", "010.live_hls.zte.com"))
    query = urllib.parse.urlencode(kept)
    return urllib.parse.urlunsplit(("http", parts.netloc, parts.path, query, "")), None


def make_extinf(name: str, tvg_name: str, group: str, logo: str = "") -> str:
    bits = ["#EXTINF:-1", f'tvg-name="{tvg_name}"']
    if logo:
        bits.append(f'tvg-logo="{logo}"')
    if group:
        bits.append(f'group-title="{group}"')
    return " ".join(bits) + "," + name


def cctv_sort_key(name: str):
    m = CCTV_RE.match(name)
    if not m:
        return None
    return (int(m.group(1)), 1 if m.group(2) else 0)


def main() -> int:
    cfg = load_config()
    raw = fetch(cfg["source_url"])
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        print(f"ERROR: source is not UTF-8: {exc}", file=sys.stderr)
        return 1
    header, entries = parse_m3u(text)
    if not entries:
        print("ERROR: upstream playlist parsed 0 entries", file=sys.stderr)
        return 1

    exclude_ids = set(cfg.get("exclude_ids", []))
    exclude_names = set(cfg.get("exclude_names", []))

    channels: list[dict] = []
    seen_ids: set[str] = set()
    excluded: list[dict] = []
    extra_added: list[str] = []
    duplicates_dropped = 0
    dropped_bad = 0
    dropped_invalid = 0

    for entry in entries:
        name = entry["name"]
        if name in exclude_names:
            excluded.append({"name": name, "reason": "exclude_names"})
            continue
        normalized, reason = normalize_url(entry["url"], cfg)
        if normalized is None:
            if reason in ("scheme", "host"):
                dropped_bad += 1
            else:
                dropped_invalid += 1
            continue
        match = ID_RE.search(urllib.parse.urlsplit(normalized).path)
        if not match:
            dropped_invalid += 1
            continue
        channel_id = match.group(1)
        if channel_id in exclude_ids:
            excluded.append({"name": name, "id": channel_id, "reason": "exclude_ids"})
            continue
        if channel_id in seen_ids:
            duplicates_dropped += 1
            continue
        seen_ids.add(channel_id)
        channels.append(
            {
                "id": channel_id,
                "name": name,
                "group": entry["attrs"].get("group-title", ""),
                "tvg_name": entry["attrs"].get("tvg-name", ""),
                "logo": entry["attrs"].get("tvg-logo", ""),
                "url": normalized,
                "extinf": entry["extinf"],
                "order": entry["order"],
            }
        )

    for idx, extra in enumerate(cfg.get("extra_channels", [])):
        name = extra.get("name", "").strip()
        if not name:
            continue
        if name in exclude_names:
            excluded.append({"name": name, "reason": "exclude_names(extra)"})
            continue
        normalized, reason = normalize_url(extra.get("url", ""), cfg)
        if normalized is None:
            dropped_bad += 1
            continue
        match = ID_RE.search(urllib.parse.urlsplit(normalized).path)
        if not match:
            dropped_invalid += 1
            continue
        channel_id = match.group(1)
        if channel_id in exclude_ids:
            excluded.append({"name": name, "id": channel_id, "reason": "exclude_ids(extra)"})
            continue
        if channel_id in seen_ids:
            duplicates_dropped += 1
            continue
        seen_ids.add(channel_id)
        group = extra.get("group", "")
        tvg_name = extra.get("tvg_name", name)
        logo = extra.get("logo", "")
        channels.append(
            {
                "id": channel_id,
                "name": name,
                "group": group,
                "tvg_name": tvg_name,
                "logo": logo,
                "url": normalized,
                "extinf": make_extinf(name, tvg_name, group, logo),
                "order": len(entries) + idx,
            }
        )
        extra_added.append(name)

    # ---------------- ordering ----------------
    # Final order requested by the user (2026-12-29):
    #   1. Ningbo four
    #   2. CCTV non-4K (CCTV1..CCTV17, CCTV5+)
    #   3. CCTV 4K (CCTV4K, CCTV16-4K)
    #   4. Satellite channels that HAVE a 4K version (the 4K versions)
    #   5. Satellite channels that do NOT have a 4K version
    #   6. Everything else
    #   7. Normal-definition versions of the satellite channels already listed
    #      in 4K (fallback when 4K is unavailable) -- at the very end
    remaining = list(channels)

    # 1) The four Ningbo channels, fixed order.
    ningbo_block: list[dict] = []
    for wanted in cfg["ningbo_order"]:
        found = next((c for c in remaining if c["name"] == wanted), None)
        if found is None:
            raise RuntimeError(f"required Ningbo channel missing: {wanted}")
        ningbo_block.append(found)
        remaining.remove(found)

    # 2) CCTV non-4K (CCTV1..CCTV17, CCTV5+), numeric order.
    cctv_non4k = [c for c in remaining if cctv_sort_key(c["name"]) is not None and "4K" not in c["name"].upper()]
    cctv_non4k.sort(key=lambda c: cctv_sort_key(c["name"]))
    for c in cctv_non4k:
        remaining.remove(c)

    # Identify all 4K channels, then split CCTV 4K vs satellite 4K.
    uhd_all = [c for c in remaining if c["group"] == "4K频道" or "4K" in c["name"].upper()]
    uhd_all.sort(key=lambda c: c["order"])
    for c in uhd_all:
        remaining.remove(c)
    cctv_uhd = [c for c in uhd_all if c["name"].upper().startswith("CCTV")]
    sat_uhd = [c for c in uhd_all if not c["name"].upper().startswith("CCTV")]

    # Bases of satellite channels that have a 4K version (e.g. 北京卫视).
    uhd_bases = set()
    for c in sat_uhd:
        base = c["name"][:-2] if c["name"].endswith("4K") else c["name"]
        uhd_bases.add(base.strip())

    # 5) Satellites WITHOUT a 4K version (ordinary versions).
    sat_no4k = [c for c in remaining if c["group"] == "卫视频道" and c["name"] not in uhd_bases]
    sat_no4k.sort(key=lambda c: c["order"])
    for c in sat_no4k:
        remaining.remove(c)

    # 7) Ordinary versions of the satellites that already appeared in 4K:
    #    the fallback tail.
    sat_normal_fallback = [c for c in remaining if c["group"] == "卫视频道"]
    sat_normal_fallback.sort(key=lambda c: c["order"])
    for c in sat_normal_fallback:
        remaining.remove(c)

    # 6) Everything else: 浙江省级/地方/央视频道(CETV)/数字/国际/广播.
    rank = {name: i for i, name in enumerate(REST_GROUP_ORDER)}
    remaining.sort(key=lambda c: (rank.get(c["group"], len(REST_GROUP_ORDER) + 1), c["order"]))
    other_block = remaining

    blocks = [ningbo_block, cctv_non4k, cctv_uhd, sat_uhd, sat_no4k, other_block, sat_normal_fallback]
    ordered = [c for block in blocks for c in block]
    if len(ordered) != len(channels) or len({c["id"] for c in ordered}) != len(ordered):
        raise RuntimeError("ordering lost or duplicated channels")

    min_channels = int(cfg.get("min_channels", 1))
    max_channels = int(cfg.get("max_channels", 10_000))
    if not (min_channels <= len(ordered) <= max_channels):
        raise RuntimeError(f"unexpected channel count {len(ordered)} outside [{min_channels}, {max_channels}]")
    if [c["name"] for c in ordered[:4]] != cfg["ningbo_order"]:
        raise RuntimeError("first four channels are not the configured Ningbo order")
    for c in ordered:
        netloc = urllib.parse.urlsplit(c["url"]).netloc
        if netloc not in cfg["allowed_netlocs"]:
            raise RuntimeError(f"non-allowed host slipped into output: {c['name']} {c['url']}")

    # ---------------- output ----------------
    out_header = header if header else "#EXTM3U"
    out_lines = [out_header]
    for c in ordered:
        out_lines.append(c["extinf"])
        out_lines.append(c["url"])
    out_text = "\n".join(out_lines) + "\n"
    out_bytes = out_text.encode("utf-8")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "ningbo_unicom.m3u8").write_bytes(out_bytes)

    counts = {
        "ningbo": len(ningbo_block),
        "cctv_non4k": len(cctv_non4k),
        "cctv_4k": len(cctv_uhd),
        "satellite_with_4k_versions": len(sat_uhd),
        "satellite_without_4k": len(sat_no4k),
        "other": len(other_block),
        "satellite_normal_fallback": len(sat_normal_fallback),
    }
    status = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_name": cfg.get("source_name", ""),
        "source_url": cfg["source_url"],
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_channel_count": len(entries),
        "output_channel_count": len(ordered),
        "output_sha256": hashlib.sha256(out_bytes).hexdigest(),
        "order_blocks": counts,
        "first_12_names": [c["name"] for c in ordered[:12]],
        "last_8_names": [c["name"] for c in ordered[-8:]],
        "excluded": excluded,
        "extra_added": extra_added,
        "duplicates_dropped": duplicates_dropped,
        "dropped_host_or_scheme": dropped_bad,
        "dropped_invalid": dropped_invalid,
        "note": "Structure/filter/sort only. Playability is verified from home Zhejiang Unicom broadband and fed back via config exclude/extra rules.",
    }
    (OUT_DIR / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK channels={len(ordered)} source_entries={len(entries)} "
        f"blocks={counts} extra={extra_added} excluded={[e['name'] for e in excluded]}"
    )
    print("first 12: " + " | ".join(status["first_12_names"]))
    print("sha256: " + status["output_sha256"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - let Actions fail visibly, keep last commit
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
