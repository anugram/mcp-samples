import os
from typing import Any, Dict, List, Optional, Union

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("github-issue-mcp")


def _get_token() -> str:
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_PAT")
    if not token:
        raise ValueError("Missing GITHUB_TOKEN (or GITHUB_PAT) environment variable.")
    return token.strip()


def _normalize_list(value: Optional[Union[str, List[str]]]) -> Optional[List[str]]:
    if value is None:
        return None
    if isinstance(value, list):
        items = [str(v).strip() for v in value if str(v).strip()]
        return items or None
    if isinstance(value, str):
        items = [v.strip() for v in value.split(",") if v.strip()]
        return items or None
    return None


def _safe_json(resp: httpx.Response) -> Dict[str, Any]:
    try:
        return resp.json()
    except ValueError:
        return {"text": resp.text}


async def _create_issue(
    owner: str,
    repo: str,
    title: str,
    body: Optional[str],
    labels: Optional[List[str]],
    assignees: Optional[List[str]],
    api_url: str,
) -> Dict[str, Any]:
    token = _get_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload: Dict[str, Any] = {"title": title}
    if body is not None:
        payload["body"] = body
    if labels:
        payload["labels"] = labels
    if assignees:
        payload["assignees"] = assignees

    url = f"{api_url.rstrip('/')}/repos/{owner}/{repo}/issues"
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(url, json=payload, headers=headers)
    if resp.status_code >= 400:
        detail = _safe_json(resp)
        raise ValueError(f"GitHub API error {resp.status_code}: {detail}")
    return _safe_json(resp)


@mcp.tool()
async def create_github_issue(
    owner: str,
    repo: str,
    title: str,
    body: Optional[str] = None,
    labels: Optional[Union[str, List[str]]] = None,
    assignees: Optional[Union[str, List[str]]] = None,
    api_url: str = "https://api.github.com",
) -> Dict[str, Any]:
    """Create a GitHub issue. labels/assignees accept list or comma string."""
    issue = await _create_issue(
        owner=owner,
        repo=repo,
        title=title,
        body=body,
        labels=_normalize_list(labels),
        assignees=_normalize_list(assignees),
        api_url=api_url,
    )
    return {
        "owner": owner,
        "repo": repo,
        "issue_number": issue.get("number"),
        "title": issue.get("title"),
        "state": issue.get("state"),
        "html_url": issue.get("html_url"),
        "api_url": issue.get("url"),
        "body": issue.get("body"),
    }


@mcp.tool()
async def create_github_issue_from_repo(
    repo_full: str,
    title: str,
    body: Optional[str] = None,
    labels_csv: Optional[str] = None,
    assignees_csv: Optional[str] = None,
    api_url: str = "https://api.github.com",
) -> Dict[str, Any]:
    """Create a GitHub issue using repo_full like 'owner/repo'."""
    if "/" not in repo_full:
        raise ValueError("repo_full must be in the format 'owner/repo'.")
    owner, repo = repo_full.split("/", 1)
    issue = await _create_issue(
        owner=owner,
        repo=repo,
        title=title,
        body=body,
        labels=_normalize_list(labels_csv),
        assignees=_normalize_list(assignees_csv),
        api_url=api_url,
    )
    return {
        "owner": owner,
        "repo": repo,
        "issue_number": issue.get("number"),
        "title": issue.get("title"),
        "state": issue.get("state"),
        "html_url": issue.get("html_url"),
        "api_url": issue.get("url"),
        "body": issue.get("body"),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
