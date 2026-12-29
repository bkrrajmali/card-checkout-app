# card-checkout-app

The card checkout app of a fictional bank: five small Python services. The infrastructure is in [card-checkout-infra](https://github.com/bkrrajmali/card-checkout-infra).

| Service | Does | Database |
|---|---|---|
| `gateway` | serves the web page and `/checkout`; calls orders | none |
| `orders` | loads an order, issues the card, takes payment; calls the three below | `orders` schema |
| `customers` | looks up the account holder | `customers` schema, read only |
| `catalog` | looks up the card product and its fee | `catalog` schema, read only |
| `inventory` | checks and reserves card stock | `inventory` schema |

## Layout

```
app/
  Dockerfile               one Dockerfile; APP_SERVICE picks which service runs
  requirements.txt         Python packages
  bankapp/services/        one file per service
  bankapp/common.py        shared: logging, calls between services, database, /healthz
  bankapp/server.py        starts the chosen service
  bankapp/static/          the web page
  tests/                   unit tests, no database needed
db/                        SQL files 01 to 05, run in that order
.github/workflows/
  pr.yml                   checks every pull request
  gateway.yml ...          one per service: decides when it is released
  _release-service.yml     how a service is released
.github/actions/           shared test, build and scan steps
```

## Test and build

```bash
cd app
pip install -r requirements.txt pytest
python -m pytest
docker build --platform linux/amd64 -t card-checkout:local .
docker run --rm -p 8085:8080 -e APP_SERVICE=gateway card-checkout:local     # http://localhost:8085
```

Gateway alone shows the page without orders, because it needs the other services.

## Pipelines

- **Pull request:** lint, unit tests, image build and Trivy scan. Nothing is pushed.
- **Merge to `main`:** only the services whose files changed are built, scanned and pushed to ECR. The new version is then written to `releases/dev/` in [card-checkout-gitops](https://github.com/bkrrajmali/card-checkout-gitops). A change to shared code releases all five.
- **Staging and prod:** promoted from `card-checkout-gitops`, with approvals.

The release workflows need these repository variables: `AWS_REGION`, `ECR_REGISTRY`, `AWS_PUSH_ROLE_ARN`, `GITOPS_REPO` and `GITOPS_APP_CLIENT_ID`, and the secret `GITOPS_APP_PRIVATE_KEY`. They are skipped until `AWS_PUSH_ROLE_ARN` is set.

## Settings (environment variables)

| Variable | Used by | Meaning |
|---|---|---|
| `APP_SERVICE` | all | which service to run |
| `DB_HOST`, `DB_PORT`, `DB_NAME` | all except gateway | where PostgreSQL is |
| `DB_USER`, `DB_PASSWORD` | all except gateway | the service's own login, such as `svc_orders` |
| `DB_SSLMODE` | all except gateway | `verify-full` by default |
| `ORDERS_URL`, `CUSTOMERS_URL`, `CATALOG_URL`, `INVENTORY_URL` | gateway, orders | addresses of the other services; `http://<name>` by default |
| `THREADS` | all | 16 by default. Each thread can hold one database connection, and each login allows 30 |

## Database

`db/01-schemas-and-users.sql` needs the four service passwords as `psql` variables; its header shows the command. `02` to `05` create the tables, permissions and fictional data. All five are safe to run again.
