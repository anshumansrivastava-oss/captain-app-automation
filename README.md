# captain-app-automation

## QA Automation Agent Skill

This repository includes a reusable Cursor skill for turning PRD/Jira requirements into QA automation artifacts for `captain-app-automation`.

Skill location:

```text
.cursor/skills/qa-automation-agent/
```

The skill guides an AI agent to:

- parse PRD/Jira requirements and acceptance criteria
- explore the `sales-dashboard-java` dev repository, especially `/controller/lma/*`
- map requirements to impacted APIs
- generate positive, negative, edge, and boundary test cases
- draft Java RestAssured/TestNG automation using existing framework utilities
- run E2E and regression suites when configured
- summarize Extent report locations and coverage gaps

Bootstrap artifacts with:

```bash
python3 .cursor/skills/qa-automation-agent/scripts/qa_automation_agent.py \
  --prd-file .cursor/skills/qa-automation-agent/examples/sample-jira-input.md \
  --automation-repo . \
  --dev-repo ../sales-dashboard-java \
  --output-dir generated/qa
```

Generated artifacts include readable test cases, a Java RestAssured skeleton, coverage insights, an execution summary, and machine-readable `summary.json`.
