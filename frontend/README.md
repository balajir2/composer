# Composer frontend

The Composer web application is a Next.js 15 App Router project (React 19, TypeScript 5.9, Tailwind 3.4, Vitest 5, ESLint 9 flat config). It provides the workflow Designer, end-user Runs experience, and administrator console.

The repository-level [README](../README.md) and [documentation index](../docs/README.md) are the primary product documentation. This file covers frontend development only.

## Prerequisites

- Node.js 22 (the version the frontend Dockerfile and CI use)
- npm (the committed `package-lock.json` is authoritative)
- A running Composer backend. `frontend/.env.example` points `NEXT_PUBLIC_COMPOSER_API_URL` at `http://localhost:8000`; `scripts/dev.ps1` starts the backend on 8001, so set the variable to match

## Local development

```bash
npm ci
npm run dev
```

Open <http://localhost:3000>. Configure backend and authentication values as described in [Getting Started](../docs/getting-started.md) and [Azure SSO](../docs/operations/azure-sso.md).

## Quality gates

```bash
npm run format:check
npm run type-check
npm test
npm run lint
npm run build
```

The GitHub Actions CI workflow runs `format:check`, `type-check`, `test` (Vitest, 304 tests in 46 files at the last count) and `build`, plus a Playwright smoke suite. `npm run lint` (`eslint .`) is available locally but is not a CI step. Full browser tests live in `e2e/`.

## API client

With the backend running locally, regenerate the OpenAPI types with:

```bash
npm run generate-client
```

Review the generated diff in `lib/api/generated/schema.ts`; do not edit that file manually.

## Production

The current production path builds `frontend/Dockerfile` and deploys the server application to GCP Cloud Run. Vercel remains an alternate deployment path; see [Production Deployment](../docs/operations/production-deployment.md).
