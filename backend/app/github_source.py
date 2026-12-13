"""Read one GitHub revision over the fixed GitHub API origin."""

import base64
import json
import re
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, SecretStr

from .source_index import FileInput, allowed_path


class GitHubImport(BaseModel):
    project_id: str
    repository: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}/[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")
    branch: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._/-]*$")
    token: SecretStr | None = None


def fetch_snapshot(body: GitHubImport, client=None):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if body.token:
        headers["Authorization"] = "Bearer " + body.token.get_secret_value()
    owned_client = client is None
    client = client or httpx.Client(timeout=8, follow_redirects=False, trust_env=False)
    root = "https://api.github.com/repos/" + body.repository

    def get(suffix):
        with client.stream("GET", root + suffix, headers=headers) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > 1_500_000:
                    raise HTTPException(413, "Repository metadata exceeds the sync budget.")
            return json.loads(data)

    try:
        revision = get("/commits/" + quote(body.branch, safe=""))
        commit, tree_id = revision["sha"], revision["commit"]["tree"]["sha"]
        if not all(re.fullmatch(r"[a-f0-9]{40,64}", sha) for sha in (commit, tree_id)):
            raise ValueError("Invalid revision")
        listing = get("/git/trees/" + tree_id + "?recursive=1")
        if listing.get("truncated"):
            raise HTTPException(413, "GitHub truncated this repository tree. Upload a smaller source selection.")
        files = []
        used = 0
        omitted = 0
        for item in sorted(listing["tree"], key=lambda row: row["path"]):
            path = item["path"]
            if item.get("mode") not in ("100644", "100755") or not allowed_path(path):
                continue
            size = int(item.get("size", 0))
            if len(files) >= 24 or size > 64_000 or used + size > 400_000:
                omitted += 1
                continue
            sha = item["sha"]
            if not re.fullmatch(r"[a-f0-9]{40,64}", sha):
                raise ValueError("Invalid blob")
            blob = get("/git/blobs/" + sha)
            if blob["encoding"] != "base64":
                omitted += 1
                continue
            raw = base64.b64decode(blob["content"])
            if len(raw) > 64_000 or len(raw) != size:
                raise ValueError("Invalid blob size")
            try:
                files.append(FileInput(path=path, content=raw.decode("utf-8")))
            except UnicodeDecodeError:
                omitted += 1
                continue
            used += size
        return commit, files, omitted
    except (ValueError, KeyError, httpx.HTTPError, TypeError):
        raise HTTPException(502, "GitHub could not supply this revision. Check repository access, branch and rate limits.") from None
    finally:
        if owned_client:
            client.close()
