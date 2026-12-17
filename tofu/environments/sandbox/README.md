# sandbox.brainkb.org

A stable copy of test (`../test/`) as of infra #29, #31 and #32: the app server, the graph server
(Oxigraph), the monitoring server (`status.sandbox.brainkb.org`) and MCP (`mcp.sandbox.brainkb.org`). It's
for building ingestion on a setup known to work, while test moves on (QLever). It replaced the old
hand-built sandbox, whose `sandbox.*` DNS names it took over (`dns_allow_overwrite = true`).

Same module and settings as test, apart from the hostnames and what's only test's (the QLever server it
watches). In AWS its names are `brainkb-sandbox2-*`; its state is `brainkb/sandbox2/tofu.tfstate`; its
secrets are under `/brainkb/sandbox2/` in SSM. "sandbox" in those is still test's.

    cd tofu/environments/sandbox
    tofu init -backend-config=backend.hcl
    tofu plan -var-file=sandbox.tfvars

Deploy with `BRAINKB_ENV=sandbox` (`../../pyinfra/README.md`).
