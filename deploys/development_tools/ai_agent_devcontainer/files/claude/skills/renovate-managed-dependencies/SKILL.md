---
name: renovate-managed-dependencies
description: Check whether a version, image tag, docker digest, or checksum is Renovate-managed before changing it. Load when updating a dependency, version, image tag, docker digest, or checksum, or when working on Renovate config, Renovate pull requests, or dependency branches.
---

# Renovate-managed dependencies

Renovate owns the versions and docker digests in this repository. Leave them alone unless Renovate cannot update them.

## What Renovate manages

A value is Renovate-managed when a `# renovate: datasource=... depName=...` comment sits directly above it, or directly above the `FROM`, `ENV`, or task block that holds it. The regex managers in `renovate.json` cover these shapes:

- python and shell variables, for example `syft_version = "1.57.2"`
- docker `FROM` lines in Dockerfiles
- `ENV NAME=value` lines in `.devcontainer` Dockerfiles
- task values in `roles/**/tasks/main.yml` and `playbook.yml`
- `// renovate:` comments above `@vX` in `.jsonc` files

The docker digest in this line belongs to Renovate, so never edit it:

```dockerfile
# renovate: datasource=docker depName=mcr.microsoft.com/devcontainers/universal
FROM --platform=amd64 mcr.microsoft.com/devcontainers/universal:6.1.12-noble@sha256:7d644a3e...
```

If you see the comment, do not change the value below it, not even inside a Renovate pull request.

## Check the history before you touch a value

`git blame` alone misleads: a later reformat or unrelated edit on the same line moves the blame to a human. Ask the value's own history:

```bash
git log -S'7d644a3e...' --oneline -- <path>
git log -G'@sha256' --oneline -- <path>
git log --author='renovate\[bot\]' --oneline -- <path>
```

Renovate commits are authored by `renovate[bot]` with subjects such as `chore(deps): update ... docker digest to ...`. If the value arrived in such a commit, Renovate keeps updating it: do nothing.

## Checksums are the exception

Renovate updates the version below a `# renovate:` comment, but not the `*_checksum` next to it. After a version bump, update only the checksum, verified against the downloaded artifact; the version stays as Renovate set it.

## When a dependency bump needs your hands

- New dependency: add the version with its `# renovate:` comment so Renovate takes over.
- Renovate can no longer extract the value: fix the value's shape or `renovate.json`, then run `./scripts/update-renovate-snapshot.sh --update` and commit the snapshot.
- A Renovate pull request fails CI: investigate and report the upstream problem. Do not re-pin the digest or bump the version yourself.
