# github-issue-mcp-demo
Create GitHub issues via MCP (FastMCP).

## Setup
1) Install deps:
   - `pip install -r requirements.txt`
2) Set a GitHub token with repo scope:
   - `setx GITHUB_TOKEN "YOUR_TOKEN"`

## Run
`python github_issue_mcp_server.py`

## Docker
Build and run the MCP proxy container:
1) `docker build -t github-issue-mcp .`
2) `docker run -p 8080:8080 -e GITHUB_TOKEN=YOUR_TOKEN github-issue-mcp`

The MCP endpoint is available at:
- `http://localhost:8080/mcp`
- `http://localhost:8080/sse`

## Docker Compose
1) `setx GITHUB_TOKEN "YOUR_TOKEN"`
2) `docker compose up`

## n8n integration
The mcp-proxy exposes a streamable MCP endpoint at `http://host:8080/mcp`.
Use an MCP client node (or a custom HTTP/MCP node) in n8n and pass your chatbot
fields into the tool arguments.

Example mapping (chatbot -> MCP tool args):
- `repo_full`: `owner/repo`
- `title`: `{{$json.issue_title}}`
- `body`: `{{$json.issue_body}}`
- `labels_csv`: `{{$json.issue_labels}}`
- `assignees_csv`: `{{$json.issue_assignees}}`

Suggested flow:
1) Webhook (chatbot payload)
2) MCP Client node -> `create_github_issue_from_repo`
3) Return `html_url` to the user

## n8n: AI agent -> MCP payload
Use an AI node to extract a structured bug report, then a Code node to format
the GitHub issue payload.

AI node (system prompt example):
```
You are an issue triage assistant.
Extract a bug report from the user message and return JSON only.

Schema:
{
  "title": string,
  "summary": string,
  "steps": string[],
  "expected": string,
  "actual": string,
  "environment": string | null,
  "severity": "low" | "medium" | "high" | null,
  "source": "website_chatbot"
}

Rules:
- Do not invent details.
- If a field is missing, use null or [].
- Keep title < 80 chars.
```

Code node (build MCP tool args from AI JSON):
```js
const issue = $json;
return [{
  json: {
    repo_full: $json.repo_full || 'owner/repo',
    title: issue.title || 'Bug report from chatbot',
    body: [
      `Summary:\n${issue.summary || 'Not provided'}`,
      `Steps to reproduce:\n${(issue.steps || []).map((s, i) => `${i + 1}. ${s}`).join('\n') || 'Not provided'}`,
      `Expected:\n${issue.expected || 'Not provided'}`,
      `Actual:\n${issue.actual || 'Not provided'}`,
      `Environment:\n${issue.environment || 'Not provided'}`,
      `Source:\n${issue.source || 'website_chatbot'}`,
      issue.severity ? `Severity:\n${issue.severity}` : null
    ].filter(Boolean).join('\n\n'),
    labels_csv: issue.severity ? `bug,triage,${issue.severity}` : 'bug,triage'
  }
}];
```

Then connect the Code node output to the MCP Client node using
`create_github_issue_from_repo`.

## MCP tool
- `create_github_issue`
  - Required: `owner`, `repo`, `title`
  - Optional: `body`, `labels`, `assignees`, `api_url`
- `create_github_issue_from_repo`
  - Required: `repo_full` ("owner/repo"), `title`
  - Optional: `body`, `labels_csv`, `assignees_csv`, `api_url`

## Example payloads
Create by owner/repo:
```json
{
  "owner": "octocat",
  "repo": "hello-world",
  "title": "Bug: chatbot reports a crash",
  "body": "Steps to reproduce...\nExpected...\nActual...",
  "labels": ["bug", "triage"],
  "assignees": ["octocat"]
}
```

Create by repo_full:
```json
{
  "repo_full": "octocat/hello-world",
  "title": "Feature: add export button",
  "body": "User request from website chatbot.",
  "labels_csv": "feature,customer",
  "assignees_csv": "octocat"
}
```
