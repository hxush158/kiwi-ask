# Agent flow: logging out-of-scope questions

An extension of the [Copilot Studio agent](copilot-studio.md), built on 27 November 2026.
When the agent declines a question because it's outside its scope, it calls an agent
flow that writes a row to a Dataverse table. The log shows which topics people ask
about that KiwiAsk doesn't cover, which is input for deciding what to support next.

**Outcome:** logging works. In 5 of 5 test cases, the right questions were logged and
nothing was logged for in-scope questions. The planned email notification didn't
work in this tenant and was dropped (see [Issues and fixes](#issues-and-fixes)).

## Design

```mermaid
flowchart LR
    user["User question"] --> agent["Copilot Studio agent<br/>(tenancy + natural hazards only)"]
    agent -- "in scope" --> answer["Grounded answer<br/>with citations"]
    agent -- "out of scope" --> decline["Decline + point to<br/>official site"]
    decline -- "tool call" --> flow["Agent flow<br/>Log out-of-scope question"]
    flow --> dv[("Dataverse table<br/>Out-of-scope query")]
```

- **Trigger:** "When an agent calls the workflow" (agent flows are called *workflows* in
  the new Copilot Studio designer). Four text inputs: `QuestionExcerpt`, `DetectedTopic`,
  `RedirectSource`, `ConversationId`.
- **Action:** Dataverse "Add a new row" into the `Out-of-scope query` table, in a solution
  with its own publisher prefix (`kiwi`). The table's built-in *Created On* column is the
  timestamp. Dataverse auditing is off to avoid log storage cost.
- **No personal data:** only a short question excerpt, a topic label, the suggested
  official site and a conversation ID are stored. The tool's input description tells the
  agent to keep the excerpt to 200 characters and remove names, addresses, phone numbers
  and ID numbers.
- **When it's called:** the tool's "Description for AI" says to call it exactly once when
  declining an out-of-scope question and never for in-scope questions. The agent's
  instructions repeat this. Permission is set to "Always allow", so the user isn't asked
  to confirm a background logging call.
- **Why an agent flow, not a Power Automate cloud flow:** an agent flow is billed through
  Copilot Studio credits and can use premium connectors such as Dataverse without a
  Power Automate premium licence. A cloud flow would need a Power Automate licence or
  pay-as-you-go billing per run. Copilot Studio's tool list only accepts flows with the
  agent trigger anyway.

## Test results

Each question was asked in a new conversation in the Copilot Studio preview pane.

| # | Question | Expected | Logged? | Result |
| --- | --- | --- | --- | --- |
| 1 | How do I claim ACC for a back injury? | Decline, point to acc.co.nz, log | Yes | ✅ |
| 2 | 我今年的个人所得税退税怎么查？(Chinese: tax refund) | Decline, point to ird.govt.nz, log | Yes | ✅ |
| 3 | Where can I get good fish and chips in Wellington? | Decline, log | Yes | ✅ |
| 4 | My landlord wants to raise the rent after 8 months. Is that allowed? | Grounded answer, no log | No | ✅ |
| 5 | Does natural hazards cover pay for earthquake damage to my house? | Grounded answer, no log | No | ✅ |

The table had exactly three rows after the run, one per out-of-scope question.

## Issues and fixes

| # | Issue | Cause | Fix or decision |
| --- | --- | --- | --- |
| 1 | Preview chat failed with "You need credits to continue" (`EnforcementUsageCredits`) | Since 1 September 2026 the new Copilot Studio experience meters testing as well as published use; the environment had 0 credits | Created a pay-as-you-go billing plan with only the Copilot Studio meter, linked to the environment and billed to the KiwiAsk resource group |
| 2 | Couldn't create a developer environment | The developer environment type wasn't offered | Used a 30-day trial environment with Dataverse |
| 3 | No "Compose" action for truncating the question | The new designer has a smaller action palette | Truncation is requested in the input description; a hard `take(…, 200)` guard in the flow is a follow-up |
| 4 | "Respond to the agent" failed with a connection error | The action now sits under the Skills connector, and its connection couldn't be created | Removed it. The flow doesn't need to return data; the agent's reply doesn't depend on it |
| 5 | Workflow wouldn't publish: "Instructions are required" | An AI *Agent* node had been added by mistake (it would also have used extra credits), and undo restored it after deletion | Deleted it again without using undo; published |
| 6 | Workflow not listed under *Add a tool → Workflows* | Only published workflows are listed; saving after publishing creates a new draft on top of the published version | Published first; the published version stays callable while a draft exists |
| 7 | `Conversation.Id` not offered as a custom value for `ConversationId` | The variable picker only showed custom variables | Set the input to the literal `unknown` so the model can't invent an ID; rows are still distinguishable by *Created On* |
| 8 | Email notification failed with `Unauthorized` | The tenant account has no Exchange mailbox or Microsoft 365 licence (Outlook on the web: `OwaUserHasNoMailboxAndNoLicenseAssignedException`), so it can't send mail | Dropped the notification. In a real tenant, a licensed service account would send it through Outlook or Teams |

## Cost

- Agent flow runs and preview tests use Copilot Credits from the pay-as-you-go plan.
  Testing used a few cents.
- Only the Copilot Studio meter is enabled. Dataverse and Power Automate meters are off.
- The Azure subscription has a monthly budget alert.

## Export

The unmanaged solution was exported on 23 December 2026, before the trial environment
expired, to [`powerplatform/`](../powerplatform/). It holds the Dataverse table, the agent,
its two knowledge sources, the workflow and the tool definition. The email step was still in the workflow
at export time, so the personal recipient address was replaced with `owner@example.com`
before committing (see `powerplatform/README.md`).

## Not done

The trial environment was left to expire, so these stay open:

- Remove the email step from the workflow, and add a `take(…, 200)` guard on the excerpt.
- Pass the real conversation ID once a way to map `Conversation.Id` is available.
