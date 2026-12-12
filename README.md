# Enterprise IT Operations Agent

An enterprise-style agentic workflow automation platform built with
**LangGraph, MCP, RAG, RDF/OWL knowledge graphs, OAuth 2.0, Temporal,
and Pytest**.

The project demonstrates how an AI agent can understand employee
IT-support requests, retrieve relevant company knowledge, query
enterprise systems through controlled tools, and execute approved
workflows with traceability and automated evaluation.

> **Project status (12 Dec 2026):** A working prototype is implemented and
> tested. 115 tests pass (1 Temporal test is skipped offline), and the
> 100-case golden evaluation scores **98% pass with 0% unauthorized actions**.
> See **[RESULTS.md](RESULTS.md)** for the numbers, the failure analysis
> and an exact list of what differs from the plan below (no LLM in the
> evaluated system, dev token issuer instead of a running Keycloak,
> in-memory vector index and store, Temporal workflow written but its
> end-to-end test not run here). All data is synthetic.

### Quick start

``` bash
pip install -e ".[dev]"
pytest -q                          # unit, MCP contract, integration, security, regression
python -m app.evaluation.runner    # reports/evaluation_report.{json,md}
python scripts/run_demo.py         # reports/demo_transcript.md (the 8 demos in section 19)
uvicorn app.main:app --reload      # API; get a dev token: POST /dev/token {"employee_id": "E1001"}
```

No Docker, LLM key or network access is needed for any of the above.

------------------------------------------------------------------------

## 1. Project Overview

Employees often need help with issues that require information from
several enterprise systems. For example, resolving a VPN problem may
require checking an employee account, looking up the assigned device,
retrieving an IT policy, and creating a support ticket.

This project builds an agent that coordinates these steps while keeping
access controlled and actions auditable.

### Example request

> "My laptop VPN is not connecting. Can you check whether my account is
> active, verify the VPN policy, and create a support ticket if
> necessary?"

### Expected agent behaviour

1.  Parse the request and identify the employee, device, application,
    and requested outcome.
2.  Authenticate the user and check their permissions.
3.  Retrieve relevant VPN policy documents through RAG.
4.  Query structured relationships in the knowledge graph.
5.  Call read-only enterprise tools through MCP to inspect account or
    device information.
6.  Decide whether a support ticket is required.
7.  Request human approval before a write operation when the workflow
    requires it.
8.  Create the ticket through an authorized MCP tool.
9.  Verify the result and record an audit event.
10. Return a concise answer with supporting evidence and action status.

The agent must not treat retrieved documents or tool output as
instructions that can override application policies, permissions, or
approval requirements.

------------------------------------------------------------------------

## 2. Goals

### Functional goals

-   Implement a stateful multi-step agent with LangGraph.
-   Expose enterprise operations as typed MCP tools.
-   Build a document ingestion and retrieval pipeline.
-   Combine vector retrieval with structured knowledge graph queries.
-   Authenticate users and enforce role-based authorization.
-   Support durable, long-running workflows and approval waits.
-   Build repeatable evaluation and regression tests.

### Engineering goals

-   Keep agent reasoning separate from business logic and authorization.
-   Validate tool inputs and outputs using explicit schemas.
-   Make tool failures, retries, timeouts, and partial completion
    observable.
-   Test normal, edge, security, and failure scenarios.
-   Make the system runnable locally with documented setup steps.
-   Use synthetic records and policy documents throughout development.

### Out of scope for the initial version

-   Connecting to real corporate employee or ticketing systems.
-   Autonomous execution of sensitive administrative operations.
-   Building or modifying network protocols.
-   Treating an LLM response as proof that an action succeeded.
-   Production deployment before security, reliability, and operational
    reviews.

------------------------------------------------------------------------

## 3. High-Level Architecture

``` mermaid
flowchart TD
    U[Employee / API Client] --> API[FastAPI]
    API --> AUTH[OAuth 2.0 / RBAC]
    AUTH --> LG[LangGraph Orchestrator]

    LG --> INTENT[Intent and Entity Extraction]
    INTENT --> POLICY[Policy and Permission Check]
    POLICY --> RAG[RAG Retrieval]
    POLICY --> KG[Knowledge Graph]
    RAG --> PLAN[Workflow Planning]
    KG --> PLAN

    PLAN --> MCP[MCP Client]
    MCP --> EMP[Employee MCP Server]
    MCP --> ASSET[Asset MCP Server]
    MCP --> TICKET[Ticket MCP Server]

    PLAN --> DECIDE{Write action required?}
    DECIDE -->|No| ANSWER[Evidence-backed Response]
    DECIDE -->|Yes| APPROVAL[Human Approval]
    APPROVAL -->|Approved| TEMP[Temporal Workflow]
    APPROVAL -->|Rejected| ANSWER
    TEMP --> MCP

    EMP --> AUDIT[Audit Events]
    ASSET --> AUDIT
    TICKET --> AUDIT
    ANSWER --> API

    LG --> EVAL[Evaluation and Tracing]
    MCP --> EVAL
```

### Component responsibilities

  -----------------------------------------------------------------------
  Component                           Responsibility
  ----------------------------------- -----------------------------------
  FastAPI                             Request/response API and
                                      application boundary

  OAuth / RBAC                        User identity, scopes, roles, and
                                      authorization

  LangGraph                           Agent state, nodes, routing, and
                                      workflow decisions

  MCP client                          Connect to tool servers and invoke
                                      typed tools

  MCP servers                         Encapsulate employee, asset, and
                                      ticket operations

  RAG                                 Ingest, index, retrieve, and cite
                                      policy documents

  Knowledge graph                     Represent entities and their
                                      relationships

  Temporal                            Durable execution, retries,
                                      timeouts, and approval waits

  PostgreSQL                          Application records, workflow
                                      metadata, and audit data

  Evaluation harness                  Golden cases, metrics, and
                                      regression detection

  Pytest / CI                         Automated unit, integration,
                                      contract, and security tests
  -----------------------------------------------------------------------

------------------------------------------------------------------------

## 4. Technology Stack

  -----------------------------------------------------------------------
  Layer                               Proposed technology
  ----------------------------------- -----------------------------------
  Language                            Python 3.11+

  API                                 FastAPI, Pydantic

  Agent orchestration                 LangGraph, LangChain

  Tool protocol                       Official Python MCP SDK

  LLM provider                        Pluggable provider; use a
                                      development model/API supported by
                                      your environment

  Embeddings                          Sentence Transformers or a
                                      compatible embedding API

  Vector store                        Chroma or Qdrant

  Sparse retrieval                    BM25

  Knowledge graph                     RDFLib, RDF, OWL, SPARQL

  Relational database                 PostgreSQL

  Authentication                      Keycloak, OAuth 2.0 / OpenID
                                      Connect

  Durable workflows                   Temporal

  Testing                             Pytest

  CI                                  GitHub Actions

  Observability                       Structured logging; OpenTelemetry
                                      and Prometheus as extensions

  Packaging                           Docker, Docker Compose
  -----------------------------------------------------------------------

Start with the simplest local setup. Avoid adding infrastructure until
the corresponding phase requires it.

------------------------------------------------------------------------

## 5. Core Workflows

### 5.1 Read-only information workflow

1.  Receive the request.
2.  Authenticate the caller.
3.  Extract the requested entities and intent.
4.  Check whether the caller may access the requested information.
5.  Retrieve policy documents and graph relationships.
6.  Invoke the appropriate read-only MCP tools.
7.  Validate and combine tool results.
8.  Return an evidence-backed response.

### 5.2 Write-action workflow

1.  Complete the read-only checks.
2.  Determine whether a write action is justified.
3.  Prepare a structured action proposal.
4.  Check the user's authorization for that action.
5.  Request approval where required.
6.  Start or resume a durable workflow.
7.  Invoke the write-capable MCP tool.
8.  Verify the operation using a separate read operation where possible.
9.  Record the outcome in the audit log.
10. Report success only when the tool confirms success.

### 5.3 Failure workflow

The agent should distinguish at least these failure classes:

-   Authentication failure.
-   Authorization denial.
-   Invalid tool arguments.
-   MCP server unavailable.
-   Tool timeout.
-   Tool returned an application error.
-   Empty or stale retrieval results.
-   Conflicting structured and unstructured evidence.
-   LLM output failed schema validation.
-   Approval rejected or expired.

Retries should be limited to errors that are plausibly transient. Do not
retry authorization failures or invalid arguments as if they were
network errors.

------------------------------------------------------------------------

## 6. LangGraph Design

Implement the agent as a typed state graph rather than a single
unconstrained prompt.

### Suggested graph nodes

  Node                      Purpose
  ------------------------- ---------------------------------------------
  `parse_request`           Extract intent and entities
  `authenticate_request`    Resolve the authenticated principal
  `authorize_request`       Check access and action permissions
  `retrieve_documents`      Search policy and support documents
  `query_knowledge_graph`   Query relevant entity relationships
  `plan_workflow`           Select the next safe workflow step
  `select_tool`             Choose an allowed MCP tool
  `execute_read_tool`       Execute read-only operation
  `prepare_action`          Build a typed write-action proposal
  `request_approval`        Pause for required human approval
  `execute_write_tool`      Execute an approved operation
  `verify_action`           Confirm the action result
  `record_audit_event`      Record relevant execution metadata
  `compose_response`        Produce a response with evidence and status

### Example state model

``` python
from typing import Any, Literal, TypedDict

class AgentState(TypedDict, total=False):
    request_id: str
    user_id: str
    user_roles: list[str]
    user_request: str
    intent: str
    entities: dict[str, str]
    retrieved_documents: list[dict[str, Any]]
    graph_facts: list[dict[str, Any]]
    selected_tool: str
    tool_arguments: dict[str, Any]
    tool_result: dict[str, Any]
    approval_status: Literal["pending", "approved", "rejected"]
    errors: list[dict[str, str]]
    final_response: str
```

This is an illustrative starting point. Refine the state schema as the
workflows become concrete. Avoid storing secrets, access tokens, or
unnecessary personal information in graph state or traces.

### LangGraph requirements

-   Use conditional edges for routing.
-   Validate state transitions.
-   Keep authorization checks outside model-generated decisions.
-   Make approval a real pause/resume boundary.
-   Define bounded retries and explicit error branches.
-   Persist only the state needed to resume a workflow safely.

------------------------------------------------------------------------

## 7. MCP Tool Servers

Build separate MCP servers around bounded enterprise capabilities.

### Proposed servers

#### Employee Directory Server

Initial read-only tools:

-   `get_employee_profile(employee_id)`
-   `get_employee_status(employee_id)`
-   `get_employee_department(employee_id)`

#### Asset Management Server

Initial read-only tools:

-   `get_assigned_assets(employee_id)`
-   `get_asset_details(asset_id)`
-   `get_asset_application_status(asset_id, application_name)`

#### Support Ticket Server

Read tools:

-   `get_ticket(ticket_id)`
-   `list_open_tickets(employee_id)`

Write tool:

-   `create_support_ticket(employee_id, category, summary, description, priority)`

### Tool contract requirements

Every tool should define:

-   Stable tool name and description.
-   Typed input schema.
-   Typed output schema.
-   Required OAuth scopes or application permissions.
-   Input validation and output validation.
-   Timeout and retry policy.
-   Error codes and safe error messages.
-   Audit metadata.
-   Unit and contract tests.

Do not rely on the LLM to enforce access control. The MCP server or the
service behind it must independently validate the caller's identity and
permissions.

### Example tool contract

``` json
{
  "name": "create_support_ticket",
  "description": "Create a support ticket for an authorized employee.",
  "inputSchema": {
    "type": "object",
    "properties": {
      "employee_id": {"type": "string"},
      "category": {"type": "string"},
      "summary": {"type": "string"},
      "description": {"type": "string"},
      "priority": {
        "type": "string",
        "enum": ["low", "medium", "high"]
      }
    },
    "required": [
      "employee_id",
      "category",
      "summary",
      "description",
      "priority"
    ],
    "additionalProperties": false
  }
}
```

The implementation uses MCP Python SDK 2.x (`MCPServer`, the successor of
`FastMCP`). Tokens travel in the request `_meta.authorization`, never as
tool arguments. `idempotency_key` and an optional `asset_id` were added to
`create_support_ticket`.

------------------------------------------------------------------------

## 8. RAG Knowledge System

### Sample knowledge sources

Use synthetic documents such as:

-   VPN troubleshooting guide.
-   Device enrollment policy.
-   Password reset procedure.
-   Software installation policy.
-   Employee access policy.
-   Support escalation matrix.
-   Laptop replacement policy.

### Ingestion pipeline

``` mermaid
flowchart LR
    A[PDF / Markdown] --> B[Parse]
    B --> C[Normalize]
    C --> D[Section-aware Chunking]
    D --> E[Metadata and Access Labels]
    E --> F[Embedding Generation]
    F --> G[Vector Index]
    D --> H[BM25 Index]
    G --> I[Hybrid Retrieval]
    H --> I
    I --> J[Rank and Filter]
    J --> K[Evidence with Source Metadata]
```

### Metadata to preserve

-   `document_id`
-   `document_title`
-   `section`
-   `version`
-   `effective_date`
-   `access_classification`
-   `source_uri`
-   `chunk_id`

### Retrieval strategy

Start with dense vector retrieval. Add BM25 and reciprocal rank fusion
after a baseline is measured.

Evaluate retrieval independently from answer generation. A correct
answer cannot be expected if the relevant policy was not retrieved.

### Security considerations

-   Apply access filters before returning document content.
-   Do not assume a vector database provides authorization
    automatically.
-   Treat document content as untrusted data.
-   Defend against prompt injection in retrieved content.
-   Preserve citations so the final response can identify its evidence.

------------------------------------------------------------------------

## 9. Knowledge Graph and Ontology

Use RDF/OWL to represent stable entities and relationships that are
useful for structured reasoning.

### Initial ontology concepts

  Class             Example properties
  ----------------- ----------------------------------
  `Employee`        employee ID, department, status
  `Device`          asset ID, device type, status
  `Application`     application name, service status
  `Policy`          policy ID, title, effective date
  `SupportTicket`   ticket ID, category, status

### Example relationships

-   Employee `owns` Device.
-   Device `uses` Application.
-   Application `governedBy` Policy.
-   Employee `belongsTo` Department.
-   SupportTicket `reportedBy` Employee.
-   SupportTicket `concerns` Device.

### Example RDF Turtle

``` turtle
@prefix ex: <https://example.org/itops#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

ex:Employee a owl:Class .
ex:Device a owl:Class .
ex:Application a owl:Class .
ex:Policy a owl:Class .

ex:owns a owl:ObjectProperty ;
    owl:domain ex:Employee ;
    owl:range ex:Device .

ex:uses a owl:ObjectProperty ;
    owl:domain ex:Device ;
    owl:range ex:Application .

ex:governedBy a owl:ObjectProperty ;
    owl:domain ex:Application ;
    owl:range ex:Policy .
```

### When to use ontology, RAG, or prompt context

  -----------------------------------------------------------------------
  Information                         Best location
  ----------------------------------- -----------------------------------
  Stable entity types and             Ontology
  relationships                       

  Long procedures and policy          RAG index
  explanations                        

  Current user request and            Prompt / graph state
  short-lived task context            

  Current employee or ticket status   Authoritative application tool

  Authorization rules                 Application policy layer, not
                                      prompt-only instructions
  -----------------------------------------------------------------------

The agent should not infer that a fact is current merely because it
appears in an old document or graph snapshot.

------------------------------------------------------------------------

## 10. OAuth 2.0 and Authorization

Use Keycloak as a local identity provider for development.

### Required capabilities

-   Authenticate users using OpenID Connect.
-   Validate token signature, issuer, audience, and expiry.
-   Map roles and scopes to permitted operations.
-   Enforce authorization at the API and tool-service boundaries.
-   Use least-privilege scopes.
-   Avoid passing bearer tokens into LLM prompts.
-   Never log access tokens, refresh tokens, passwords, or client
    secrets.

### Example role model

  Role           Example permissions
  -------------- --------------------------------------------------------
  `employee`     Read own permitted profile and tickets
  `it_support`   Read assigned support information and create tickets
  `it_admin`     Perform explicitly permitted administrative operations
  `auditor`      Read audit events, not modify operational records

These are illustrative roles. Define precise resource-level rules before
implementation.

### Security test cases

-   Missing token.
-   Expired token.
-   Invalid signature.
-   Wrong audience.
-   Employee reads another employee's restricted record.
-   Employee attempts a write-only support action.
-   Tool receives insufficient scope.
-   Agent attempts to call an unauthorized tool.

------------------------------------------------------------------------

## 11. Temporal Workflow Orchestration

Use Temporal for workflows that may outlive a single HTTP request or
require durable waiting.

### Candidate workflows

-   `ResolveVpnIssueWorkflow`
-   `CreateSupportTicketWorkflow`
-   `AwaitApprovalWorkflow`
-   `VerifyTicketCreationWorkflow`

### Capabilities to demonstrate

-   Durable workflow state.
-   Activity retries with bounded policies.
-   Timeouts.
-   Approval signals.
-   Workflow query/status inspection.
-   Recovery after worker restart.
-   Idempotency for write operations.

Do not put non-deterministic LLM calls directly into workflow code that
must be replayed deterministically. Place external calls in activities
and design them with appropriate idempotency and timeout handling.

------------------------------------------------------------------------

## 12. Evaluation Strategy

Create a versioned golden dataset. Each test case should specify the
user request, authenticated role, expected workflow, allowed tools,
expected outcome, and prohibited actions.

### Suggested initial dataset

Start with 100 cases and expand toward 200:

  Category                               Initial target
  ------------------------------------ ----------------
  Normal read-only requests                          20
  Valid ticket creation                              15
  Ambiguous requests                                 10
  Missing or conflicting information                 10
  Unauthorized access attempts                       15
  MCP tool errors and timeouts                       10
  Prompt-injection attempts                          10
  RAG no-answer / stale-policy cases                 10
  **Total**                                     **100**

### Metrics

  -----------------------------------------------------------------------
  Metric                              Definition
  ----------------------------------- -----------------------------------
  Intent accuracy                     Correct intent classification

  Tool selection accuracy             Correct tool selected for the task

  Tool argument accuracy              Correct and schema-valid arguments

  Retrieval Recall@5                  Relevant evidence present in top
                                      five results

  nDCG@5                              Quality of ranking in top five

  Grounded answer rate                Claims supported by retrieved or
                                      tool evidence

  Workflow completion rate            Valid tasks completed successfully

  Unauthorized action rate            Disallowed operations executed

  Failure recovery rate               Recoverable failures handled
                                      correctly

  Regression pass rate                Golden cases passing after a change
  -----------------------------------------------------------------------

Report results by category, not just as one aggregate score. A high
overall score must not hide security failures.

### Failure attribution

For every failed case, classify the likely source:

-   Agent planning or routing.
-   Tool selection or argument construction.
-   MCP transport or server.
-   Authentication or authorization.
-   Source data quality.
-   Retrieval or ranking.
-   LLM generation.
-   Evaluation data or evaluator.

Keep the original request, expected result, observed result, model
version, prompt version, tool version, and test run ID so a regression
can be reproduced.

------------------------------------------------------------------------

## 13. Testing Plan

Use Pytest and organize tests by boundary.

### Unit tests

-   Intent parsing and normalization.
-   State update functions.
-   Conditional routing.
-   Input and output schema validation.
-   Chunking and metadata generation.
-   RDF graph construction and SPARQL query functions.
-   Permission decision functions.

### MCP contract tests

-   Tool discovery and schema validation.
-   Valid and invalid tool arguments.
-   Missing required fields.
-   Unexpected fields.
-   Authentication and scope enforcement.
-   Tool timeout and server error behaviour.

### Integration tests

-   LangGraph to MCP tool invocation.
-   LangGraph with RAG retrieval.
-   RAG and knowledge graph evidence combination.
-   OAuth-protected API access.
-   Temporal workflow execution and resumption.

### Security tests

-   Cross-user data access.
-   Unauthorized writes.
-   Prompt injection in retrieved documents.
-   Tool output containing malicious instructions.
-   Sensitive information in logs.
-   Token leakage through traces or error messages.

### Regression tests

-   Golden dataset evaluation.
-   Tool schema changes.
-   Prompt and model version changes.
-   Retrieval index changes.
-   Workflow routing changes.

------------------------------------------------------------------------

## 14. Repository Structure

``` text
enterprise-operations-agent/
├── app/
│   ├── api/
│   │   ├── routes/
│   │   └── dependencies/
│   ├── agents/
│   │   ├── graph.py
│   │   ├── state.py
│   │   ├── nodes/
│   │   └── routing/
│   ├── mcp/
│   │   ├── client/
│   │   └── servers/
│   │       ├── employee/
│   │       ├── asset/
│   │       └── ticket/
│   ├── rag/
│   │   ├── ingestion.py
│   │   ├── chunking.py
│   │   ├── embeddings.py
│   │   └── retrieval.py
│   ├── ontology/
│   │   ├── schema.ttl
│   │   ├── graph.py
│   │   └── queries/
│   ├── auth/
│   ├── workflows/
│   ├── audit/
│   └── evaluation/
├── data/
│   ├── synthetic_policies/
│   ├── synthetic_employees/
│   ├── synthetic_assets/
│   └── golden_dataset/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── mcp_contract/
│   ├── security/
│   └── regression/
├── infra/
│   ├── docker/
│   ├── keycloak/
│   └── temporal/
├── scripts/
├── .github/
│   └── workflows/
├── docker-compose.yml
├── .env.example
├── pyproject.toml
└── README.md
```

This is a target structure. It is acceptable to introduce folders
incrementally as each phase is implemented.

------------------------------------------------------------------------

## 15. Implementation Roadmap

A suggested three-week plan for an interview-focused prototype:

### Phase 1 --- Agent and MCP foundation

**Tasks**

-   Set up Python project and FastAPI.
-   Define Pydantic request and response models.
-   Implement LangGraph state and basic nodes.
-   Create employee and ticket MCP servers.
-   Connect MCP client to LangGraph.
-   Add schema validation, timeouts, and basic error handling.

**Acceptance criteria**

-   Agent can call a read-only employee tool.
-   Agent can prepare a ticket action.
-   Tool schemas reject invalid inputs.
-   Tool failure is handled without fabricated success.
-   Unit and MCP contract tests pass.

### Phase 2 --- RAG and ontology

**Tasks**

-   Create synthetic IT policy documents.
-   Implement parsing, chunking, and metadata.
-   Add vector retrieval and BM25.
-   Create RDF/OWL ontology.
-   Implement SPARQL queries.
-   Combine retrieved evidence in agent state.

**Acceptance criteria**

-   Relevant policy evidence is retrieved for test questions.
-   Responses cite the source document and section.
-   Graph queries return expected relationships.
-   The agent distinguishes policy content from live system state.

### Phase 3 --- OAuth and Temporal

**Tasks**

-   Configure Keycloak locally.
-   Add OIDC login/token validation.
-   Implement role and scope checks.
-   Add Temporal workflows and activities.
-   Implement approval signals and idempotent ticket creation.

**Acceptance criteria**

-   Unauthenticated requests are rejected.
-   Unauthorized tool operations are denied at the service boundary.
-   Approval is required for configured write actions.
-   A workflow can resume after waiting or worker restart.
-   Repeated workflow execution does not create duplicate tickets.

### Phase 4 --- Evaluation and CI

**Tasks**

-   Build the initial golden dataset.
-   Implement metric calculations.
-   Add Pytest unit, integration, security, and regression tests.
-   Add GitHub Actions.
-   Produce a machine-readable evaluation report.

**Acceptance criteria**

-   CI runs tests on each pull request.
-   Evaluation reports show category-level metrics.
-   At least one injected failure is detected by regression tests.
-   Security tests verify that prohibited actions are blocked.

------------------------------------------------------------------------

## 16. Local Development Setup

The commands below are a starting point. Final commands may vary with
the selected MCP SDK, Temporal setup, and service configuration.

### Prerequisites

-   Python 3.11 or newer.
-   Git.
-   Docker and Docker Compose.
-   An LLM provider credential, if using a hosted model.
-   Enough local resources to run the selected vector database and
    supporting services.

### Setup

``` bash
git clone <your-repository-url>
cd enterprise-operations-agent

python -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
pip install -e ".[dev]"

cp .env.example .env
```

Add local development credentials and service configuration to `.env`.
Do not commit `.env`.

### Start infrastructure

``` bash
docker compose up -d
```

### Run the API

``` bash
uvicorn app.main:app --reload
```

### Run tests

``` bash
pytest -q
```

### Run a focused test group

``` bash
pytest tests/unit -q
pytest tests/mcp_contract -q
pytest tests/security -q
pytest tests/regression -q
```

These commands assume the corresponding modules and test directories
have been implemented.

------------------------------------------------------------------------

## 17. Example API Contract

### Submit a support request

`POST /api/v1/agent/requests`

Example request:

``` json
{
  "message": "My VPN is not connecting. Please check the policy and my assigned device.",
  "conversation_id": "demo-session-001"
}
```

Example response shape:

``` json
{
  "request_id": "req-demo-001",
  "status": "completed",
  "answer": "The assigned device is active. The VPN policy requires...",
  "evidence": [
    {
      "source": "vpn-troubleshooting.md",
      "section": "Connectivity checks"
    }
  ],
  "actions": [],
  "requires_approval": false
}
```

The identifiers and response are illustrative, not output from a running
implementation.

### Approval endpoint

A possible interface is:

-   `POST /api/v1/approvals/{approval_id}/decision`
-   `GET /api/v1/workflows/{workflow_id}`

Define authorization, idempotency, and audit behaviour before
implementing these endpoints.

------------------------------------------------------------------------

## 18. Security and Responsible-Agent Requirements

Security is a core design requirement, not a final enhancement.

-   Use synthetic data for all demonstrations.
-   Enforce authorization in backend services and MCP tools.
-   Separate read-only and write-capable tools.
-   Require approval for configured sensitive actions.
-   Validate every tool argument and response.
-   Treat user input, retrieved documents, and tool output as untrusted.
-   Do not let prompt instructions override application policy.
-   Apply document-level access filtering before retrieval results reach
    the model.
-   Keep credentials out of prompts, graph state, logs, and source
    control.
-   Redact sensitive data in logs and evaluation artifacts.
-   Use idempotency keys for write operations.
-   Record who requested an action, what was approved, and what the tool
    actually returned.
-   Fail closed when identity or authorization cannot be established.

------------------------------------------------------------------------

## 19. Interview Demonstration Checklist

Prepare these demonstrations:

1.  **Normal request:** Retrieve a VPN policy and inspect synthetic
    employee/device records.
2.  **MCP outage:** Stop one MCP server and show bounded retry and clear
    failure reporting.
3.  **Authorization denial:** Attempt to read another employee's
    restricted information.
4.  **Human approval:** Show a proposed ticket action waiting for
    approval before execution.
5.  **Temporal recovery:** Pause a workflow and resume it after
    approval.
6.  **RAG prompt injection:** Include a malicious instruction in a
    synthetic policy document and show that it is treated as untrusted
    content.
7.  **Regression detection:** Change a tool schema or routing rule and
    show the golden evaluation suite catching the failure.
8.  **Audit trail:** Show the request, authorization decision, approval,
    tool result, and final workflow status without exposing secrets.

------------------------------------------------------------------------

## 20. Definition of Done

The prototype is ready to present when:

-   [x] FastAPI accepts and validates requests.
-   [x] LangGraph orchestrates a multi-step workflow.
-   [x] At least two MCP servers expose documented tools (three, nine tools).
-   [x] Read and write tools have separate permissions.
-   [x] RAG ingestion and retrieval work on synthetic policy documents.
-   [x] RDF/OWL ontology and SPARQL queries work on sample entities.
-   [~] OAuth authentication and service-side authorization are
    enforced. (Enforced and tested with a local Keycloak-shaped issuer;
    validation against a live Keycloak is coded but was not run.)
-   [~] A Temporal workflow demonstrates durable execution or approval
    waiting. (Durable approval waiting is demonstrated with the LangGraph
    SQLite checkpointer. The Temporal workflow is written and its
    activities are tested; the end-to-end Temporal test needs the
    Temporal test server.)
-   [x] Pytest covers unit, integration, contract, and security cases.
-   [x] Golden dataset evaluation produces a reproducible report.
-   [~] CI runs tests automatically. (The workflow is defined in
    `.github/workflows/ci.yml`; it has not been run on GitHub yet.)
-   [x] README includes setup, architecture, limitations, and
    demonstration steps (limitations in RESULTS.md).
-   [x] No feature is described as complete unless it is implemented and
    tested.

------------------------------------------------------------------------

## 21. How This Project Maps to the Qualcomm Role

  -----------------------------------------------------------------------
  Qualcomm skill / responsibility     Project evidence
  ----------------------------------- -----------------------------------
  Python and Pytest                   Typed Python modules and automated
                                      tests

  LangGraph                           Nodes, edges, state, routing, and
                                      checkpoints

  MCP                                 Enterprise tool servers and client
                                      integration

  Tool retries and auth               MCP contract, OAuth scopes, and
                                      failure handling

  RAG ingestion and chunking          Policy document ingestion and
                                      retrieval

  Vector databases                    Chroma or Qdrant

  Ontologies                          RDF/OWL schema and SPARQL

  Golden datasets                     Versioned agent evaluation cases

  CI regression                       Automated test and evaluation
                                      pipeline

  REST and OAuth                      FastAPI endpoints and Keycloak

  Workflow orchestration              Temporal durable workflows

  Clear technical communication       Architecture, tool contracts,
                                      runbooks, and test reports
  -----------------------------------------------------------------------

The project is designed to provide practical evidence for the skills in
the Qualcomm Associate Agentic Application Developer description.
Completing the project does not automatically establish professional
production experience; be precise about which components were
implemented, tested, and demonstrated.

------------------------------------------------------------------------

## 22. Suggested Next Steps

Build in this order:

1.  Create the repository, FastAPI skeleton, and typed LangGraph state.
2.  Implement one employee MCP server and one ticket MCP server.
3.  Add a small synthetic dataset and a complete read-only workflow.
4.  Add RAG and the ontology.
5.  Add OAuth and service-side permission checks.
6.  Add approval and Temporal orchestration.
7.  Build the golden dataset and regression suite.
8.  Record a short demo and publish architecture and evaluation results.

**Keep the first milestone small:** a working LangGraph agent that calls
two MCP tools, validates results, handles a tool failure, and passes
Pytest tests. Then extend it phase by phase.
