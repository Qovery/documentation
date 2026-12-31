# Qovery Documentation — Agent & Contributor Guide

Qovery is an Agentic DevOps platform: a Kubernetes control plane for developers, DevOps teams and AI agents. It abstracts cluster management, deployments, environments, and cost optimization, and runs in the customer's own cloud account (AWS, GCP, Azure, Scaleway) or on their own Kubernetes cluster, including on-premise.

**Primary audience for this documentation:** backend and fullstack developers deploying applications, DevOps and platform engineers managing clusters and configuration, CTOs evaluating the platform, and AI agents interacting via MCP.

This documentation is built with [Mintlify](https://mintlify.com).

## Project Structure

```
docs/
  docs.json              # Mintlify config: navigation, theme, colors
  getting-started/       # Getting Started tab
  configuration/         # Configuration tab
  copilot/               # AI tab (Copilot, MCP server). Its agent skills page is getting-started/quickstart/agent-skills.mdx
  cli/                   # CLI tab
  terraform-provider/    # Terraform Provider tab
  api-reference/         # API Reference tab (auto-generated, do not edit)
  snippets/              # Reusable MDX components
  images/                # Visual assets
  custom.css             # CSS overrides (modify sparingly)
cloudflare-worker/       # Cloudflare Worker for redirects — not documentation, do not modify
```

## Navigation Map

| Tab | Folder | Main sections |
|-----|--------|---------------|
| Getting Started | `getting-started/` | Get Started, Platform Capabilities, How-to Guides, Tutorials, Troubleshooting |
| Configuration | `configuration/` | Account & Organization, Clusters & Cloud, Services, Deployment & CI/CD, Networking & Advanced |
| AI | `copilot/` | Overview, Getting Started, Capabilities, Examples |
| Terraform Provider | `terraform-provider/` | Getting Started, Examples |
| CLI | `cli/` | Getting Started, Commands |
| API Reference | `api-reference/` | Auto-generated from OpenAPI spec — do not edit |

Use this table to decide where to place a new page. If no existing tab fits, ask a Product Manager before creating a new one.

## Local Preview

```bash
cd docs
mintlify dev
```

Always check the local render before opening a PR.

## Editing Content

### Existing pages

Files are `.mdx` in the `docs/` folder. Each page starts with frontmatter:

```mdx
---
title: "Page title"
description: "Short description shown below the title."
---
```

### Creating a new page

1. Create the `.mdx` file in the appropriate folder.
2. Add its path to `docs/docs.json` in the correct group under `navigation.tabs`.
3. Run `python3 scripts/llms/generate.py` to update `docs/llms.txt` and `docs/llms-full.txt`. The pull request check fails if you forget. `docs/llms-full.txt` holds every page's content, so run it after editing any page or snippet too.
4. Commit, then run `python3 scripts/sitemap/generate.py` to update `docs/sitemap.xml` and commit it too. It dates each page from git history, so run it after committing the page change (uncommitted pages get today's date). Same pull request check, same rule: run it after editing any page or snippet, and when the check fails because `openapi.yaml` was updated on `main`.

### Navigation (`docs.json`)

Navigation is hierarchical: `tabs` > `groups` > `pages`. A page not referenced in `docs.json` will not appear in the menu. Always keep them in sync.

### Using snippets

Snippets are reusable MDX components stored in `docs/snippets/`. Use them for content that appears in multiple pages (e.g. credential setup instructions).

To use a snippet in a page:

```mdx
import InstallCli from "/snippets/install-qovery-cli.mdx";

<InstallCli />
```

Check `docs/snippets/` before writing repeated content — it may already exist as a snippet.

## Available Mintlify Components

| Component | Usage |
|-----------|-------|
| `<Card>`, `<CardGroup cols={2\|3}>` | Link grids or feature overviews |
| `<Tabs>`, `<Tab>` | Alternate content (e.g. OS, cloud providers) |
| `<Steps>` | Step-by-step procedures |
| `<AccordionGroup>`, `<Accordion>` | Collapsible content (FAQ, options) |
| `<Info>`, `<Warning>`, `<Tip>` | Informational callouts |

## Brand Colors

| Usage | Value |
|-------|-------|
| Primary | `#642DFF` |
| Light background | `#D8CBFF` |
| Dark background | `#151B2B` |

For Mermaid diagrams, use the Qovery purple palette: `#642DFF`, `#7C3FFF`, `#965FFF`, `#B080FF`.

## Sources of Truth

Before writing or updating any content, verify the information against these sources:

| Topic | Source |
|-------|--------|
| API endpoints and parameters | `docs/api-reference/openapi.yaml` (automatically pushed on every API update — do not edit manually) |
| CLI commands and flags | [github.com/Qovery/qovery-cli](https://github.com/Qovery/qovery-cli) |
| All other product behavior | Existing documentation pages in this repo |

If the information cannot be found in one of these sources, do not write it. Ask a human contributor to verify first.

## Files for AI agents

| File | What it is |
|------|------------|
| `docs/llms.txt` | Index served at `/docs/llms.txt`. Generated by `scripts/llms/generate.py` from `docs/docs.json`, page frontmatter, `scripts/llms/header.md` (the "Start here" block) and `scripts/llms/api-indexes.md` (the API reference indexes). Do not edit by hand. |
| `docs/llms-full.txt` | Full text of every page, served at `/docs/llms-full.txt`. Product overview first, then the tabs in the order set by `FULL_TAB_ORDER` in `scripts/llms/generate.py`, then the API reference (hand-written pages plus one entry per OpenAPI operation). Replaces the file Mintlify would generate. Generated, do not edit by hand. |
| `docs/sitemap.xml` | Sitemap served at `/docs/sitemap.xml`. Replaces the one Mintlify would generate, which stamps most pages with the build date. Generated by `scripts/sitemap/generate.py`: same URL set as the navigation plus one page per OpenAPI operation, `lastmod` from the last commit that changed the page or a snippet it imports, and for API pages the last `openapi.yaml` commit that changed the operation or a schema it references. Needs a full clone (`git fetch --unshallow`). Do not edit by hand. |
| `docs/skill.md` | Agent skill served at `/docs/.well-known/agent-skills/`. It replaces the file Mintlify would generate. Keep its commands in sync with the CLI. |
| `docs/configuration/blueprints/*.mdx` | One page per catalog Blueprint, plus the catalog tables on `configuration/blueprints.mdx`. Generated by `scripts/blueprints/generate.py` from `Qovery/service-catalog` (`catalog.json`, each `qbm.yml` and README at its latest tag). Do not edit by hand: fix the Blueprint's README in the catalog, regenerate, then run `scripts/llms/generate.py`. |
| `docs/configuration/service-advanced-settings.mdx`, `docs/configuration/cluster-advanced-settings.mdx` | The advanced settings reference, in the API's categories, topics and order. Once a page starts with the generator's header, `scripts/advanced-settings/generate.py` writes it from the committed snapshots of the API's definitions (`scripts/advanced-settings/definitions-*.json`) and keeps its human blocks. Edit only between `{/* human:<id> */}` and `{/* /human:<id> */}` markers (the generator's docstring lists the ids), then run `python3 scripts/advanced-settings/generate.py` and `python3 scripts/llms/generate.py`. CI runs it with `--check`. A person with a Qovery API token refreshes the snapshots with `--refresh`. |

## Frozen Files — Do Not Modify

| File | Reason |
|------|--------|
| `getting-started/introduction.mdx` | Entry point of the documentation, frozen by design |
| `docs/api-reference/openapi.yaml` | Automatically pushed on every API update — manual edits will be overwritten on the next push |
| `docs/api-reference/` (all files) | Derived from the OpenAPI spec — do not edit manually |

## Editorial Rules — Strictly Required

### Never do

- **Do not invent features.** The documentation is the source of truth. Only document what exists and is available in the product. When in doubt, do not write it.
- **Do not use emojis.** The tone is technical and professional.
- **Do not modify frozen files** (see table above).
- **Do not create a new tab** (`tab` in `docs.json`) **or a new top-level section** (e.g. a group equivalent to "Integrations", "Configuration", "Copilot") **without prior approval from Product Managers.** Any major navigation restructuring requires explicit sign-off.

### Allowed without approval

- Updating content in existing pages (corrections, clarifications, adding examples).
- Creating new pages inside existing sections.
- Fixing typos, broken links, inconsistencies.
- Adding pages to an already existing group in `docs.json`.

### Tone and style

- Technical and direct. Written for developers and DevOps teams.
- No marketing language or superlatives.
- CLI commands and code snippets must be verified or tested.
- Screenshots follow the conventions in the README (13" MacBook, Arc browser, fullscreen).

## Contribution Workflow

1. Edit `.mdx` files and/or `docs.json`.
2. Check the render with `mintlify dev`.
3. Open a Pull Request targeting the `main` branch.

## Feature maturity wording

When writing or reviewing feature labels and availability notices, apply [.agents/skills/qovery-feature-wording/SKILL.md](.agents/skills/qovery-feature-wording/SKILL.md). Use **New** for new stable features and **Preview** for incomplete experiences, without customer-facing **Beta** labels.
