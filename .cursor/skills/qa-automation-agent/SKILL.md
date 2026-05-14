---
name: qa-automation-agent
description: Converts PRD/Jira requirements into RestAssured QA automation for captain-app-automation while exploring sales-dashboard-java for impacted APIs, coverage gaps, execution reports, and regression insights.
---

# QA Automation Agent Skill

Use this skill when a user provides a PRD, Jira story, acceptance criteria, API notes, or asks to create/update automated QA coverage for `captain-app-automation`.

The agent's job is to understand requirements, explore the development repository `sales-dashboard-java`, generate readable test cases, implement Java RestAssured tests using the existing automation framework, execute E2E/regression suites, and report coverage gaps.

## Required Inputs

Accept any combination of:

- PRD or Jira title
- Description
- Acceptance criteria
- API details, request/response examples, headers, auth requirements
- Edge cases or risk notes

If inputs are incomplete, continue with repo exploration and clearly mark assumptions in the generated output.

## Repository Expectations

- Automation repo: `captain-app-automation`
- Dev repo: `sales-dashboard-java`
- Default dev repo location: `../sales-dashboard-java`
- Focus controller discovery on `/controller/lma/*`, but include other impacted controllers when requirements mention them.

Before writing code:

1. Inspect the existing `captain-app-automation` test structure.
2. Locate utilities before creating replacements:
   - `TokenUtil`
   - `DBUtil`
   - `RequestBuilder`
   - reporting/listener utilities
   - base test classes
3. Search for existing tests that already cover the target endpoints or scenarios.
4. Do not duplicate existing test cases.

## Standard Workflow

### 1. Understand Requirements

Parse the PRD/Jira input and identify:

- Functional flows
- Business rules
- API operations
- Request payload requirements
- Response expectations
- Negative paths
- Edge cases
- Test data setup and cleanup needs

### 2. Explore `sales-dashboard-java`

Scan controllers and models:

- Prioritize `src/**/controller/lma/**/*.java`
- Extract Spring annotations:
  - `@RequestMapping`
  - `@GetMapping`
  - `@PostMapping`
  - `@PutMapping`
  - `@PatchMapping`
  - `@DeleteMapping`
- Capture:
  - HTTP method
  - endpoint path
  - controller class
  - handler method
  - request model
  - response model or return type
- Map requirement keywords to endpoints.

### 3. Generate Test Cases

Create structured cases with:

- Test name
- Preconditions
- Steps
- Expected result
- Tags: `e2e`, `regression`, or both
- Test data setup and cleanup notes

Include:

- Positive scenarios
- Negative scenarios
- Edge cases
- Boundary conditions
- Auth and authorization validations
- Response status and body validation

### 4. Implement Automation

Follow the current `captain-app-automation` structure. Reuse local patterns for:

- package names
- base classes
- TestNG annotations/listeners
- RestAssured setup
- token generation
- DB setup/cleanup
- request builders
- assertion helpers
- report integration

Implementation rules:

- Use Java + TestNG + RestAssured.
- Use `TokenUtil`, `DBUtil`, and `RequestBuilder` when present.
- Keep tests independent.
- Use SQL setup before each test or class where needed.
- Use SQL cleanup in `@AfterMethod` or `@AfterClass`.
- Always assert both response status and response body.
- Keep reusable request/payload builders out of individual test methods when the framework has a location for them.
- Tag tests with TestNG groups:
  - `e2e` for full business-flow coverage
  - `regression` for endpoint-level validations

### 5. Execute

Run the configured suites when they exist:

```bash
mvn test -DsuiteXmlFile=testng-e2e.xml
mvn test -DsuiteXmlFile=testng-regression.xml
```

If this repository uses a different command, follow the existing build/test documentation and suite naming.

### 6. Reporting

Ensure Extent report generation remains enabled and confirm output paths:

- `reports/e2e-report.html`
- `reports/regression-report.html`

If the framework uses different generated names, preserve framework behavior and document the actual paths.

### 7. Coverage Improvement

After implementation and execution, summarize:

- APIs covered
- Approximate coverage percentage for impacted APIs
- Missing or untested APIs
- Suggested additional tests
- Potential bugs or risky implementation areas
- Missing validations or inconsistent response structures

Pay special attention to onboarding, CPV, and Aadhaar flows.

## Helper Script

Use the helper to bootstrap analysis artifacts:

```bash
python3 .cursor/skills/qa-automation-agent/scripts/qa_automation_agent.py \
  --prd-file path/to/prd-or-jira.md \
  --automation-repo . \
  --dev-repo ../sales-dashboard-java \
  --output-dir generated/qa
```

Optional execution:

```bash
python3 .cursor/skills/qa-automation-agent/scripts/qa_automation_agent.py \
  --prd-file path/to/prd-or-jira.md \
  --automation-repo . \
  --dev-repo ../sales-dashboard-java \
  --output-dir generated/qa \
  --execute
```

The script produces:

- `test-cases.md`
- `coverage-insights.md`
- `execution-summary.md`
- `summary.json`
- a draft Java RestAssured test class under `generated/qa/java`

Treat generated Java as a starting point. Before committing tests, adapt imports, base classes, utilities, SQL setup, and report listeners to the actual framework structure.

## Required Final Output

When the QA work is complete, respond with:

1. Test Cases
   - Readable list of generated or updated scenarios
2. Automated Test Code
   - Java classes/files added or modified
3. Execution Summary
   - Total tests
   - Passed
   - Failed
4. Report Location
   - `reports/e2e-report.html`
   - `reports/regression-report.html`
5. Coverage Insights
   - APIs covered
   - Missing APIs
   - Approximate coverage percentage
   - Suggested next coverage additions

## Guardrails

- Always follow the existing framework structure.
- Do not duplicate tests.
- Do not break existing tests.
- Do not introduce flaky waits or environment-coupled assumptions.
- Reuse framework utilities before creating new helpers.
- Prefer deterministic SQL setup/cleanup over shared mutable data.
- Always validate response status and body.
- Keep reports enabled for every execution.
