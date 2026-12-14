# Deploying

The server runs on Google Cloud Run in São Paulo (`southamerica-east1`), next to a Neon Postgres database in the same region. Cloud Run scales to zero, so an idle server costs nothing; at this project's volume the free allowance covers the rest.

## One-time setup

You need [uv](https://docs.astral.sh/uv/), Docker, the [gcloud CLI](https://cloud.google.com/sdk/docs/install) and the [GitHub CLI](https://cli.github.com/).

### 1. Database

Create a Neon database in São Paulo and save its **direct** (unpooled) connection string in `.env.production`, which git ignores:

```
ANAC_DATABASE_URL=postgresql://...
```

The server keeps its own small connection pool, so it does not need Neon's pooler.

Then load it from your machine. The schema is created by `indexing`, and the vectors come from the snapshot release, so no embedding API calls are made:

```bash
set -a && . ./.env.production && set +a
gh release download embeddings-2026-12-14 --pattern embeddings.jsonl.gz --dir data
uv run python -m anac_rbacs.indexing
uv run python -m anac_rbacs.snapshot import --strict
uv run python -m anac_rbacs.evals --offline --min-mrr 0.90   # checks the remote database
```

### 2. Google Cloud project

Create a project with billing enabled (Cloud Run requires it, even within the free allowance), and add a budget alert. An alert only notifies; the service's `--max-instances 1` is what caps the cost.

```bash
gcloud auth login
gcloud config set project anac-rbacs
gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
gcloud artifacts repositories create anac-rbacs --repository-format=docker --location=southamerica-east1
gcloud auth configure-docker southamerica-east1-docker.pkg.dev
```

### 3. Secrets

Three secrets, read by the service as environment variables. Generate the API token, add it to `.env.production` so you can configure clients with it, then store each value without echoing it:

```bash
echo "ANAC_API_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env.production
```

```bash
value() { grep "^$1=" "$2" | cut -d= -f2- | tr -d '\n'; }
create() { gcloud secrets create "$1" --data-file=- --replication-policy=user-managed --locations=southamerica-east1; }
value ANAC_DATABASE_URL .env.production | create anac-database-url
value VOYAGE_API_KEY .env | create voyage-api-key
value ANAC_API_TOKEN .env.production | create anac-api-token
```

Let the service's runtime account read them:

```bash
SA="$(gcloud projects describe anac-rbacs --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
for s in anac-database-url voyage-api-key anac-api-token; do
  gcloud secrets add-iam-policy-binding "$s" --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor
done
```

## Every deploy

```bash
scripts/deploy.sh
```

It builds the image for `linux/amd64`, tags it with the current commit, pushes it, deploys it and prints the MCP endpoint. See the script for what each Cloud Run setting is for.

## Connecting a client

The endpoint is the service URL followed by `/mcp`. Every request needs `Authorization: Bearer <ANAC_API_TOKEN>`.

- **Claude (claude.ai, Desktop):** Settings, Connectors, add a custom connector with the URL. Under authentication choose API key, paste the token, and send it as `Authorization: Bearer`.
- **Claude Code:** `claude mcp add --transport http anac-rbacs <url>/mcp --header "Authorization: Bearer <token>"`
- **Cursor:** in `mcp.json`, an entry with `url` and `headers: {"Authorization": "Bearer ${env:ANAC_API_TOKEN}"}`.

## Rotating the token

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))' | tr -d '\n' | gcloud secrets versions add anac-api-token --data-file=-
gcloud run services update anac-rbacs --region southamerica-east1   # new instances read the new version
```

Then update `.env.production` and every client.
