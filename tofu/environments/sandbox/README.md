# sandbox.brainkb.org

The same setup as test (`../test/`) as of infra #29, #31 and #32, as an environment of its own: the app
server, the graph server (Oxigraph), the monitoring server (`status.sandbox.brainkb.org`) and MCP
(`mcp.sandbox.brainkb.org`). It replaced the old hand-built sandbox, whose `sandbox.*` DNS names it took
over (`dns_allow_overwrite = true`).

Same module and settings as test, apart from the hostnames and the QLever server test's monitoring
watches (`qlever_instance_id`; watching one also needs an Elastic IP, and the account was at its limit). In AWS its names are `brainkb-sandbox2-*`; its state is `brainkb/sandbox2/tofu.tfstate`; its
secrets are under `/brainkb/sandbox2/` in SSM. "sandbox" in those is still test's.

    cd tofu/environments/sandbox
    tofu init -backend-config=backend.hcl
    tofu plan -var-file=sandbox.tfvars

Deploy with `BRAINKB_ENV=sandbox` (`../../pyinfra/README.md`).
