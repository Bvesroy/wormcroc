# GitLab Mirror Setup Guide

`wormcroc` supports automatic failover from GitHub to a GitLab mirror in `install.sh`, `install.ps1`, and `wormcroc update`. Two GitHub Actions workflows handle syncing automatically once configured:

- [`.github/workflows/mirror-gitlab.yml`](../.github/workflows/mirror-gitlab.yml) — mirrors `main` and `v*` tags to GitLab on every push/tag.
- [`.github/workflows/release.yml`](../.github/workflows/release.yml) — optionally syncs release assets (`wormcroc-*`, `wormcroc.py`, `install.sh`, `install.ps1`, `SHA256SUMS`) to GitLab Releases when a `v*` tag is published.

If the GitLab secrets are not configured (for example, on a fork), both workflows skip the GitLab step cleanly without failing CI.

---

## Step 1: Create the GitLab mirror repository

1. Sign in to [GitLab](https://gitlab.com) and create a new **Blank project** (e.g. `Bvesroy/wormcroc`).
2. Set visibility to **Public** so `install.sh`, `install.ps1`, and `wormcroc update` can fetch raw files and `SHA256SUMS` without authentication.
3. Uncheck **Initialize repository with a README** so the history matches GitHub cleanly.
4. Copy the repository HTTPS URL (for example: `https://gitlab.com/Bvesroy/wormcroc.git`).

---

## Step 2: Create a GitLab Access Token

1. In your GitLab project, go to **Settings → Access Tokens** (or use a Personal Access Token under **User Settings → Access Tokens**).
2. Name the token `github-mirror`.
3. Grant the following scopes:
   - `write_repository` (required for pushing `main` and `v*` tags)
   - `api` (required for syncing GitLab Releases and uploading release assets in `release.yml`)
4. Set an expiration date (or project maintainer role) and copy the generated token immediately.

---

## Step 3: Add GitHub Actions Secrets

In your GitHub repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Example Value | Used By |
|---|---|---|
| `GITLAB_MIRROR_URL` | `https://gitlab.com/Bvesroy/wormcroc.git` | `mirror-gitlab.yml`, `release.yml` |
| `GITLAB_USERNAME` | `Bvesroy` (or `oauth2` / token name) | `mirror-gitlab.yml` |
| `GITLAB_TOKEN` | `glpat-xxxxxxxxxxxxxxxxxxxx` | `mirror-gitlab.yml`, `release.yml` |

> [!NOTE]
> `GITLAB_MIRROR_URL` should be the HTTPS `.git` URL without embedded credentials. The workflow injects `GITLAB_USERNAME` and `GITLAB_TOKEN` securely at runtime without logging them.

---

## Step 4: Verify the Mirror

1. In GitHub, go to **Actions → Mirror to GitLab → Run workflow** (`workflow_dispatch`).
2. Confirm the job succeeds and check your GitLab project to verify `main` and tags appear.
3. Test fetching `SHA256SUMS` from the raw mirror URL:
   ```sh
   curl -fsSL https://gitlab.com/Bvesroy/wormcroc/-/raw/main/SHA256SUMS
   ```
4. Test `wormcroc update` or `install.sh` against the mirror directly:
   ```sh
   WORMCROC_MIRROR_URL="https://gitlab.com/Bvesroy/wormcroc/-/raw/main" wormcroc update --force
   ```
