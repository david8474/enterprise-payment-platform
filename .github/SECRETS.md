# CI/CD Secrets Reference

All secrets are configured in **GitHub → Settings → Secrets and variables → Actions**.
Never commit real values to the repository.

---

## Required Secrets

| Secret | Used By | Description | How to Generate |
|--------|---------|-------------|-----------------|
| `STAGING_KUBECONFIG` | `ci-cd.yaml` deploy-staging | Base64-encoded kubeconfig for staging cluster | `base64 -w0 ~/.kube/staging.yaml` |
| `PROD_KUBECONFIG` | `ci-cd.yaml` deploy-production | Base64-encoded kubeconfig for production cluster | `base64 -w0 ~/.kube/prod.yaml` |
| `CODECOV_TOKEN` | `ci-cd.yaml` coverage upload | Codecov project token | https://app.codecov.io → project settings |
| `SLACK_WEBHOOK_URL` | `ci-cd.yaml`, `release.yaml` | Incoming Webhook URL for deploy/release notifications | https://api.slack.com/messaging/webhooks |
| `RELEASE_TOKEN` | `release.yaml` | GitHub PAT with `contents:write`, `packages:write`. Needed because `GITHUB_TOKEN` pushes do not re-trigger other workflows. | https://github.com/settings/tokens → Fine-grained PAT |
| `STAGING_API_TOKEN` | `ci-cd.yaml` k6 integration test | Bearer token for authenticated k6 test requests against staging | Create via `POST /auth/v1/register` in staging |
| `PROMETHEUS_READ_TOKEN` | `ci-cd.yaml` deploy-production verify | Read-only Prometheus API token (post-deploy metric verification) | Prometheus → API keys |

## Optional Secrets

| Secret | Used By | Description |
|--------|---------|-------------|
| `K6_SMOKE_PASSWORD` | `tests/load/smoke.js` setup | Password for the `smoke-test@example.com` test account. Defaults to `SmokeTestPass1!` if unset. |

---

## GitHub Environments

The pipeline requires two **GitHub Environments** to be configured:

### `staging`
- **URL**: `https://staging.payments.example.com`
- **No required reviewers** — deploys automatically on `develop` push.
- **Deployment branches**: `develop` only.

### `production`
- **URL**: `https://payments.example.com`
- **Required reviewers**: At least 1 approved reviewer must click "Approve" before the deploy job starts.
- **Deployment branches**: `main` and `v*` tags only.
- **Wait timer**: 5 minutes (cooling-off period before production changes).

---

## GITHUB_TOKEN Permissions

The repository-level token is configured with:

```
Settings → Actions → General → Workflow permissions
  → Read repository contents and packages
```

Individual jobs elevate as needed:
- `packages: write` — image push to GHCR
- `security-events: write` — SARIF upload
- `id-token: write` — OIDC for cosign keyless signing
- `checks: write` — test reporter
- `contents: write` — semantic-release tag creation

---

## Rotating Secrets

| Secret | Rotation Frequency | Procedure |
|--------|-------------------|-----------|
| `STAGING_KUBECONFIG` | On cluster credential rotation | Re-generate SA token, base64-encode, update secret |
| `PROD_KUBECONFIG` | On cluster credential rotation | Same as staging |
| `RELEASE_TOKEN` | Annually or on personnel change | Revoke old PAT, generate new, update secret |
| `SLACK_WEBHOOK_URL` | On workspace access change | Slack → App settings → Regenerate URL |
| `STAGING_API_TOKEN` | Monthly | Call `/auth/v1/logout` on old token, `/auth/v1/login` for new |
