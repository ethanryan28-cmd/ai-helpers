# NEEDS-ETHAN (28 Nov 2026)

Do 1 to 3 in order.

1. Email privacy, before merging anything: https://github.com/settings/emails -> tick "Keep my email addresses private" and "Block command line pushes that expose my email".
2. Merge the privacy fix BEFORE touching DIGEST_TOKEN (main's digest would publish private task text): https://github.com/ethanryan28-cmd/ai-helpers/pull/18 -> Merge pull request -> Confirm.
3. DIGEST_TOKEN exists but the 28 Nov run found no private reports with it: https://github.com/settings/personal-access-tokens/new -> name ai-helpers-digest -> only select repositories -> hoko-collectables, omnirotate-research, omnirotate-backend, formfinder-landing, cardflow, clearsky-seo, Sideways, skincare-store -> Contents read/write + Pull requests read/write -> Generate -> then https://github.com/ethanryan28-cmd/ai-helpers/settings/secrets/actions -> edit DIGEST_TOKEN -> paste -> Update secret.
4. Merge the workflow hardening before using /ai (main prints task text and the reply token in public logs): https://github.com/ethanryan28-cmd/ai-helpers/pull/19 -> Merge pull request -> Confirm.
5. DISCORD_BOT_TOKEN is missing: https://discord.com/developers/applications/1576031302182903818/bot -> Reset Token -> Copy -> https://github.com/ethanryan28-cmd/ai-helpers/settings/secrets/actions/new -> name DISCORD_BOT_TOKEN -> paste -> Add secret -> https://github.com/ethanryan28-cmd/ai-helpers/actions/workflows/discord-register.yml -> Run workflow.
6. Discord worker deployment is not confirmed (a local deploy script stopped at step 1 on 28 Nov 17:39 AEDT: that checkout was on a branch without worker/). From a checkout of main, in worker/ run `wrangler login`, `wrangler deploy`, `wrangler secret put DISCORD_PUBLIC_KEY`, `wrangler secret put GH_TOKEN` (fine-grained, ai-helpers only, Actions read/write) -> https://discord.com/developers/applications/1576031302182903818/information -> Interactions Endpoint URL = the worker URL -> Save.

## Recommended

7. Lock down Actions: https://github.com/ethanryan28-cmd/ai-helpers/settings/actions -> Workflow permissions "Read repository contents and packages permissions" -> untick "Allow GitHub Actions to create and approve pull requests" (check open PR 15 first, it may rely on this) -> fork pull request approval "Require approval for all external contributors" -> Save.
8. Protect main: https://github.com/ethanryan28-cmd/ai-helpers/settings/branches -> Add branch ruleset -> target default branch -> require a pull request -> Create.
9. Decide on the central runner: https://github.com/ethanryan28-cmd/ai-helpers/pull/20 -> read "Open decisions".
10. Decide on history: a personal email address is in public commit metadata. Removing it needs a history rewrite and force-push. Not done.

## Optional

11. CEREBRAS_API_KEY: https://cloud.cerebras.ai -> API Keys -> create -> https://github.com/ethanryan28-cmd/ai-helpers/settings/secrets/actions/new -> name CEREBRAS_API_KEY -> Add secret.
