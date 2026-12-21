---
name: update-ecamp3-dev-data
description: Update ecamp3 dev seed data by adding a new dev-data migration and regenerating its SQL dump from a clean local database.
---

# Updating ecamp3 development seed data

Follow the ecamp3 dev-data README: https://github.com/ecamp/ecamp3/blob/devel/api/migrations/dev-data/README.md
Run all commands from the ecamp3 repo root.

The change must be a new migration in `api/migrations/dev-data/` so the dev deployment, PR deployments and other developers pick it up automatically after merge. Do not rely on manually deleting a database elsewhere.

## Start the stack

Make sure the development stack is running before making changes:

```bash
docker compose up -d
```

## Reset the local database to a clean seed state

Warning: this deletes all data in your local development environment. It leaves only the current seed data before you edit it.

```bash
docker compose stop php \
&& docker compose stop database \
&& docker compose rm -f database \
&& docker volume rm $(basename $(pwd))_db-data-postgres \
&& docker compose up -d
```

## Make the data changes

Perform the changes you want using the frontend at http://localhost:3000.

## Generate the migration dump

Run the dump script from `api/migrations/dev-data/`:

```bash
(cd api/migrations/dev-data && ./create-data-migration-dump.sh)
```

## Adjust the SQL directly (optional)

If needed, edit `api/migrations/dev-data/data.sql` directly before committing.

## Stage and commit

Stage all changes under `api/migrations/dev-data/` and commit them:

```bash
git add api/migrations/dev-data/
git commit -m "Update ecamp3 dev seed data"
```

## When to use

This skill loads when changing or regenerating ecamp3 development seed data / dev-data migrations.
