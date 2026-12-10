"""Browser pass over every page of the app: screenshot, source pill, console / page errors.

    uv run --no-project --python 3.12 --with playwright python scripts/capture_screenshots.py \
        [--url <app url>] [--profile DEFAULT] [--out docs/screenshots] [--only trace,recall] [--mask-user]

Without --url the app URL comes from `databricks apps get medtech-device-traceability`. The bearer token from
`databricks auth token` is sent only to the app host. Uses the installed Chrome (no Playwright browser download).
Exits 1 when a page shows an error boundary, logs a console error, or never shows a data source. --mask-user replaces
every real email address on the page (navbar user, admins, audit actors) with demo@example.com before each shot.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
APP = "medtech-device-traceability"
# CONTRACT §11 sidebar order; deep links open each story page on its planted scenario
PAGES = [
    ("how-it-works", "/how-it-works"),
    ("command-center", "/command-center"),
    ("trace", "/trace?serial=IP426005577"),
    ("genealogy", "/genealogy?lot=CL-24117&direction=down"),
    ("signals", "/signals"),
    ("predictive", "/predictive"),
    ("telemetry", "/telemetry"),
    ("recall", "/recall?recall=RCL-2026-007"),
    ("pipeline", "/pipeline"),
    ("governance", "/governance"),
    ("data-model", "/data-model"),
    ("admin", "/admin"),
]


# text nodes + title / aria-label / value attributes: any email outside example.com/.org becomes demo@example.com
MASK_JS = r"""() => {
  const re = /[A-Za-z0-9._%+-]+@(?!example\.(?:com|org)\b)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/g;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, "demo@example.com");
  for (const el of document.querySelectorAll("[title],[aria-label],input,option"))
    for (const a of ["title", "aria-label", "value"]) { const v = el.getAttribute(a); if (v && re.test(v)) el.setAttribute(a, v.replace(re, "demo@example.com")); }
}"""


def cli_json(*args: str, profile: str) -> dict:
    out = subprocess.run(["databricks", *args, "-p", profile, "-o", "json"], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url")
    ap.add_argument("--profile", default="DEFAULT")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--only", default="", help="comma-separated page slugs")
    ap.add_argument("--settle-ms", type=int, default=2500, help="extra wait after network idle (charts, motion)")
    ap.add_argument("--mask-user", action="store_true", help="replace real email addresses with demo@example.com")
    args = ap.parse_args(argv)

    base = (args.url or cli_json("apps", "get", APP, profile=args.profile)["url"]).rstrip("/")
    local = urlparse(base).hostname in ("localhost", "127.0.0.1")
    token = None if local else cli_json("auth", "token", profile=args.profile)["access_token"]
    host = urlparse(base).hostname
    only = {s for s in args.only.split(",") if s}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.25)
        if token:
            def add_auth(route, request):  # the token goes to the app host only
                headers = dict(request.headers)
                if urlparse(request.url).hostname == host:
                    headers["authorization"] = f"Bearer {token}"
                route.continue_(headers=headers)
            ctx.route("**/*", add_auth)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        for n, (slug, path) in enumerate(PAGES, start=1):
            if only and slug not in only:
                continue
            errors.clear()
            page.goto(base + path, wait_until="networkidle", timeout=90_000)
            page.wait_for_timeout(args.settle_ms)
            pill = page.locator('[data-testid="source-pill"]').first
            source = pill.get_attribute("data-source") if pill.count() else None
            boundary = page.get_by_text("Something went wrong").count()
            if args.mask_user:
                page.evaluate(MASK_JS)
            file = out / f"{n:02d}-{slug}.png"
            page.screenshot(path=str(file), full_page=True)
            bad = [*(["error boundary"] if boundary else []), *(["no data source"] if not source else []), *errors[:3]]
            shown = file.relative_to(ROOT) if file.is_relative_to(ROOT) else file
            print(f"{'ok ' if not bad else 'BAD'} {shown}  source={source}"
                  + (f"  problems: {bad}" if bad else ""))
            problems += [f"{slug}: {b}" for b in bad]
        browser.close()
    if problems:
        print("\n" + "\n".join(problems))
        return 1
    print(f"\n{len(only) or len(PAGES)} page(s) clean · {host}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
