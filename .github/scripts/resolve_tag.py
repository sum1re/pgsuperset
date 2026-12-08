#!/usr/bin/env python3
"""Resolve which upstream apache/superset tag should be built and pushed to GHCR."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

TAG_PATTERN = re.compile(
    r"^(?P<major>[0-9]+)\.(?P<minor>[0-9]+)\.(?P<patch>[0-9]+)(?:rc(?P<rc>[0-9]+))?$"
)
LINK_NEXT_PATTERN = re.compile(r'<([^>]+)>;\s*rel="next"')


@dataclass(frozen=True, order=True)
class SemVer:
    """Sortable semantic version supporting Superset release candidates."""

    major: int
    minor: int
    patch: int
    is_stable: int  # 0 for rc, 1 for final release
    rc_num: int

    @property
    def is_rc(self) -> bool:
        return self.is_stable == 0


@dataclass(frozen=True)
class TagResolution:
    """Outcome of tag resolution."""

    should_build: bool
    tag: str
    is_latest: bool
    reason: str


def parse_semver_tag(tag: str, min_major: int = 7) -> SemVer | None:
    """Parse Superset SemVer/RC tag; return None for non-matching or calendar tags."""
    match = TAG_PATTERN.match(tag.strip())
    if not match:
        return None
    major = int(match.group("major"))
    # Exclude legacy calendar-versioned tags such as 2020.51.1.
    if major < min_major or major >= 1000:
        return None
    minor = int(match.group("minor"))
    patch = int(match.group("patch"))
    rc_raw = match.group("rc")
    if rc_raw is None:
        return SemVer(major=major, minor=minor, patch=patch, is_stable=1, rc_num=0)
    return SemVer(major=major, minor=minor, patch=patch, is_stable=0, rc_num=int(rc_raw))


def fetch_upstream_tags(repo_url: str) -> list[str]:
    """List tag names from an upstream git repository via git ls-remote."""
    result = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", repo_url],
        check=True,
        capture_output=True,
        text=True,
    )
    tags: list[str] = []
    for line in result.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        ref = parts[1].strip()
        prefix = "refs/tags/"
        if ref.startswith(prefix):
            tags.append(ref[len(prefix) :])
    return tags


def _fetch_ghcr_bearer_token(image_repo: str, github_token: str | None) -> str:
    """Obtain an OCI registry pull token from ghcr.io."""
    token_url = (
        "https://ghcr.io/token?"
        + urllib.parse.urlencode({"scope": f"repository:{image_repo}:pull"})
    )
    headers: dict[str, str] = {"Accept": "application/json"}
    if github_token:
        creds = base64.b64encode(f"x-access-token:{github_token}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {creds}"
    req = urllib.request.Request(token_url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return str(payload["token"])


def fetch_ghcr_tags(image_repo: str, github_token: str | None = None) -> set[str]:
    """Return all tags currently published in ghcr.io/<image_repo>."""
    repo_lower = image_repo.lower()
    bearer = _fetch_ghcr_bearer_token(repo_lower, github_token)
    next_url: str | None = f"https://ghcr.io/v2/{repo_lower}/tags/list?n=1000"
    tags: set[str] = set()

    while next_url:
        req = urllib.request.Request(
            next_url,
            headers={
                "Authorization": f"Bearer {bearer}",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for tag in data.get("tags") or []:
                    tags.add(str(tag))
                link_header = resp.headers.get("Link", "")
                link_match = LINK_NEXT_PATTERN.search(link_header)
                next_url = (
                    urllib.parse.urljoin("https://ghcr.io", link_match.group(1))
                    if link_match
                    else None
                )
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return set()
            raise
    return tags


def select_target_tag(
    upstream_tags: list[str],
    ghcr_tags: set[str],
    *,
    input_tag: str = "",
    force: bool = False,
    min_major: int = 7,
) -> TagResolution:
    """Determine which upstream tag to build and whether it should update :latest."""
    parsed_desc: list[tuple[SemVer, str]] = []
    for raw_tag in upstream_tags:
        sv = parse_semver_tag(raw_tag, min_major=min_major)
        if sv is not None:
            parsed_desc.append((sv, raw_tag))
    parsed_desc.sort(key=lambda item: item[0], reverse=True)

    highest_stable: SemVer | None = next(
        (sv for sv, _ in parsed_desc if not sv.is_rc),
        None,
    )

    requested = input_tag.strip()
    if requested:
        if requested not in set(upstream_tags):
            raise ValueError(f"Requested tag '{requested}' was not found in upstream tags.")
        sv_req = parse_semver_tag(requested, min_major=0)
        is_latest = bool(
            sv_req is not None
            and not sv_req.is_rc
            and (highest_stable is None or sv_req >= highest_stable)
        )
        return TagResolution(
            should_build=True,
            tag=requested,
            is_latest=is_latest,
            reason=f"Manual build requested for tag {requested}.",
        )

    if not parsed_desc:
        return TagResolution(
            should_build=False,
            tag="",
            is_latest=False,
            reason=f"No upstream tags found matching major >= {min_major}.",
        )

    if force:
        top_sv, top_tag = parsed_desc[0]
        is_latest = not top_sv.is_rc and highest_stable == top_sv
        return TagResolution(
            should_build=True,
            tag=top_tag,
            is_latest=is_latest,
            reason=f"Force build selected latest upstream tag {top_tag}.",
        )

    for sv, tag in parsed_desc:
        if tag not in ghcr_tags:
            is_latest = not sv.is_rc and highest_stable == sv
            return TagResolution(
                should_build=True,
                tag=tag,
                is_latest=is_latest,
                reason=f"Detected unbuilt upstream tag {tag}.",
            )

    return TagResolution(
        should_build=False,
        tag="",
        is_latest=False,
        reason="All matching upstream tags are already present in GHCR.",
    )


def _write_github_outputs(outputs: dict[str, str]) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as fh:
        for key, value in outputs.items():
            fh.write(f"{key}={value}\n")


def main() -> int:
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repo:
        print("GITHUB_REPOSITORY environment variable is required.", file=sys.stderr)
        return 1

    upstream_url = os.environ.get("UPSTREAM_REPO", "https://github.com/apache/superset.git")
    github_token = os.environ.get("GITHUB_TOKEN") or None
    input_tag = os.environ.get("INPUT_TAG", "")
    force = os.environ.get("FORCE_BUILD", "false").lower() == "true"
    min_major = int(os.environ.get("MIN_MAJOR", "7"))

    upstream_tags = fetch_upstream_tags(upstream_url)
    ghcr_tags = fetch_ghcr_tags(repo, github_token=github_token)

    try:
        resolution = select_target_tag(
            upstream_tags,
            ghcr_tags,
            input_tag=input_tag,
            force=force,
            min_major=min_major,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    image_name = f"ghcr.io/{repo.lower()}"
    outputs = {
        "should_build": "true" if resolution.should_build else "false",
        "tag": resolution.tag,
        "is_latest": "true" if resolution.is_latest else "false",
        "image_name": image_name,
    }
    _write_github_outputs(outputs)
    print(f"{resolution.reason} outputs={json.dumps(outputs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
