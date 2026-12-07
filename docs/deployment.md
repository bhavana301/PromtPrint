# Operating PromptPrint

PromptPrint is a self-hosted, single-operator inference gateway. The container runs as a non-root user and persists request metrics in a named volume. The default Compose binding is loopback only.

## Launch

```sh
export PROMPTPRINT_ACCESS_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export PROMPTPRINT_MOCK=1
docker compose up --build -d
```

Open http://localhost:8000 and authenticate as username `promptprint` with the token as password. API clients send the same token as a bearer credential. To use real models, set OPENAI_API_KEY, set PROMPTPRINT_MOCK=0, and recreate the service. Live inference incurs provider charges. The container refuses to silently substitute mock responses when credentials are absent.

```sh
curl -fsS http://localhost:8000/readyz -H "Authorization: Bearer $PROMPTPRINT_ACCESS_TOKEN"
curl -fsS http://localhost:8000/v1/chat/completions -H "Authorization: Bearer $PROMPTPRINT_ACCESS_TOKEN" -H 'Content-Type: application/json' -d '{"model":"promptprint-auto","messages":[{"role":"user","content":"18% of 2450"}]}'
```

## Operational boundaries

- Health checks verify the process and database, not provider availability or credentials.
- The API limits simultaneous interactive inference requests per process and returns 503 with Retry-After when saturated. Benchmark jobs have a separate execution path.
- SQLite uses WAL and a busy timeout. Run one server worker; cache state and admission control are process-local.
- The named volume holds request metrics and benchmark reports. Use a separate volume for mock and live experiments. Back up the database using SQLite's backup mechanism, not by copying an active WAL database alone.
- Every authenticated client has operator privileges, including reset. This is not a multi-tenant public service. Do not expose the HTTP port to the internet; remote deployment requires TLS and an appropriate access boundary.
- SSE returns a completed validated response in event-stream format; it is not incremental provider-token streaming.

```sh
docker compose logs --tail=100
docker compose down
```

The named volume persists after shutdown. Removing the volume deletes stored data.
