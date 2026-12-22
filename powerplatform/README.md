# Power Platform export

`KiwiAskAgentFlows_1_0_0_1.zip` is the unmanaged solution exported from the Copilot
Studio trial environment on 23 December 2026, before the environment expired. See
[docs/agent-flow.md](../docs/agent-flow.md) for the design and test results.

Contents: the Dataverse table `Out-of-scope query` (`kiwi_Outofscopequery`), the
`KiwiAsk Assistant` agent with its two knowledge sources (tenancy.govt.nz,
naturalhazards.govt.nz), the `Log out-of-scope question` workflow (agent flow) and the
tool definition that connects them. Publisher prefix `kiwi`.

**Redaction:** the workflow still had the email step when it was exported. Its recipient,
a personal address, was replaced with `owner@example.com` in the workflow JSON. Nothing
else was changed. Before importing, set a real recipient or remove the step (it failed
with `Unauthorized` in a tenant without a mailbox anyway).

**Not included:** connections (Dataverse, Mail) are not exported with credentials; an
import creates new connection references that need to be connected.
