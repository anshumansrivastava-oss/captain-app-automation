#!/usr/bin/env python3
"""Bootstrap QA automation artifacts from PRD/Jira input.

This helper is intentionally dependency-free so it can run in a fresh cloud
agent environment. It scans a Spring Java dev repo for controller endpoints,
maps those endpoints to requirement text, drafts structured test cases, and
emits a RestAssured/TestNG Java skeleton for adaptation to the local framework.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


HTTP_ANNOTATIONS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
}

STOPWORDS = {
    "a",
    "an",
    "and",
    "api",
    "are",
    "as",
    "be",
    "by",
    "case",
    "criteria",
    "description",
    "for",
    "from",
    "in",
    "is",
    "it",
    "jira",
    "of",
    "on",
    "or",
    "prd",
    "should",
    "that",
    "the",
    "this",
    "to",
    "user",
    "when",
    "with",
}


@dataclass
class Requirement:
    title: str
    description: str
    acceptance_criteria: list[str] = field(default_factory=list)
    api_details: list[str] = field(default_factory=list)
    edge_cases: list[str] = field(default_factory=list)
    raw_text: str = ""


@dataclass
class Endpoint:
    http_method: str
    path: str
    controller: str
    handler_method: str
    source_file: str
    request_model: str | None = None
    response_model: str | None = None
    is_lma: bool = False
    matched_score: int = 0
    matched_terms: list[str] = field(default_factory=list)


@dataclass
class UtilityCatalog:
    token_util_package: str | None = None
    token_method: str | None = None
    db_util_package: str | None = None
    request_builder_package: str | None = None


@dataclass
class ExecutionResult:
    suite: str
    command: str
    return_code: int
    report_path: str
    report_exists: bool
    output_tail: str


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def normalize_path(*parts: str) -> str:
    raw = "/".join(part.strip("/") for part in parts if part is not None and part != "")
    raw = re.sub(r"/+", "/", raw)
    if not raw.startswith("/"):
        raw = "/" + raw
    return raw.rstrip("/") or "/"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return slug or "generated-api"


def camel_case(value: str, upper_first: bool = True) -> str:
    words = re.findall(r"[a-zA-Z0-9]+", value)
    if not words:
        return "Generated" if upper_first else "generated"
    first = words[0].lower() if not upper_first else words[0].capitalize()
    rest = "".join(word.capitalize() for word in words[1:])
    return first + rest


def lower_first(value: str) -> str:
    if not value:
        return value
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "", value)
    if not cleaned:
        return "generatedTest"
    return cleaned[0].lower() + cleaned[1:]


def tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in re.findall(r"[a-zA-Z0-9]+", value)
        if len(token) > 2 and token.lower() not in STOPWORDS
    }


def parse_bullet_section(raw_text: str, headings: Iterable[str]) -> list[str]:
    heading_pattern = "|".join(re.escape(heading) for heading in headings)
    pattern = re.compile(
        rf"(?im)^\s*(?:#+\s*)?(?:{heading_pattern})\s*:?\s*$"
        r"(?P<body>.*?)(?=^\s*(?:#+\s*)?[A-Za-z][A-Za-z /_-]{2,}\s*:?\s*$|\Z)",
        re.S,
    )
    match = pattern.search(raw_text)
    if not match:
        return []
    body = match.group("body")
    items = []
    for line in body.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()
        if cleaned:
            items.append(cleaned)
    return items


def parse_requirement(prd_file: Path) -> Requirement:
    raw = read_text(prd_file)
    title = ""
    for pattern in (
        r"(?im)^\s*(?:prd|jira)?\s*title\s*:\s*(?P<title>.+)$",
        r"(?m)^\s*#\s+(?P<title>.+)$",
    ):
        match = re.search(pattern, raw)
        if match:
            title = match.group("title").strip()
            break
    if not title:
        first_nonempty = next((line.strip("# ").strip() for line in raw.splitlines() if line.strip()), "")
        title = first_nonempty[:100] or prd_file.stem

    acceptance = parse_bullet_section(raw, ["Acceptance Criteria", "AC", "Acceptance"])
    api_details = parse_bullet_section(raw, ["API Details", "APIs", "API", "Endpoints"])
    edge_cases = parse_bullet_section(raw, ["Edge Cases", "Edge cases", "Risks"])
    description_lines = []
    in_description = False
    for line in raw.splitlines():
        if re.match(r"(?i)^\s*(?:#+\s*)?description\s*:?\s*$", line):
            in_description = True
            continue
        if in_description and re.match(r"^\s*(?:#+\s*)?[A-Za-z][A-Za-z /_-]{2,}\s*:?\s*$", line):
            break
        if in_description:
            description_lines.append(line)
    description = "\n".join(description_lines).strip() or raw

    return Requirement(
        title=title,
        description=description,
        acceptance_criteria=acceptance,
        api_details=api_details,
        edge_cases=edge_cases,
        raw_text=raw,
    )


def extract_package(java_text: str) -> str | None:
    match = re.search(r"(?m)^\s*package\s+([a-zA-Z0-9_.]+)\s*;", java_text)
    return match.group(1) if match else None


def extract_class_name(java_text: str) -> str | None:
    match = re.search(r"\b(?:class|interface|record)\s+([A-Za-z0-9_]+)", java_text)
    return match.group(1) if match else None


def extract_mapping_paths(args: str | None) -> list[str]:
    if not args:
        return [""]
    quoted = re.findall(r'"([^"]*)"', args)
    path_like = [value for value in quoted if value.startswith("/") or "{" in value or value == ""]
    return path_like or quoted[:1] or [""]


def extract_request_method(annotation: str, args: str | None) -> str:
    if annotation in HTTP_ANNOTATIONS:
        return HTTP_ANNOTATIONS[annotation]
    if args:
        match = re.search(r"RequestMethod\.([A-Z]+)", args)
        if match:
            return match.group(1)
    return "REQUEST"


def extract_class_mapping(java_text: str) -> str:
    class_match = re.search(
        r"(?P<annotations>(?:\s*@(?:RequestMapping|RestController|Controller|Validated|CrossOrigin)[^\n]*(?:\n|$))*)"
        r"\s*(?:public\s+)?(?:abstract\s+)?class\s+[A-Za-z0-9_]+",
        java_text,
    )
    if not class_match:
        return ""
    annotations = class_match.group("annotations")
    mapping = re.search(r"@RequestMapping\s*(\([^)]*\))?", annotations, re.S)
    if not mapping:
        return ""
    return extract_mapping_paths(mapping.group(1))[0]


def extract_request_model(signature: str) -> str | None:
    match = re.search(r"@RequestBody\s+(?:@Valid\s+)?([A-Z][A-Za-z0-9_<>, ?]+)\s+\w+", signature)
    if match:
        return match.group(1).strip()
    return None


def extract_response_model(signature: str, method_name: str) -> str | None:
    normalized = re.sub(r"\s+", " ", signature)
    match = re.search(rf"\bpublic\s+(.+?)\s+{re.escape(method_name)}\s*\(", normalized)
    if not match:
        return None
    return match.group(1).strip()


def scan_dev_repo(dev_repo: Path) -> list[Endpoint]:
    if not dev_repo.exists():
        return []

    endpoints: list[Endpoint] = []
    method_pattern = re.compile(
        r"@(?P<annotation>GetMapping|PostMapping|PutMapping|PatchMapping|DeleteMapping|RequestMapping)"
        r"\s*(?P<args>\([^)]*\))?"
        r"(?P<decorators>(?:\s*@\w+(?:\([^)]*\))?)*)"
        r"\s*(?P<signature>public\s+[^{;]+?\s+(?P<method>[A-Za-z0-9_]+)\s*\([^)]*\))",
        re.S,
    )

    for java_file in dev_repo.rglob("*.java"):
        path_text = str(java_file).replace(os.sep, "/")
        try:
            text = read_text(java_file)
        except OSError:
            continue
        if "Controller" not in path_text and "@RestController" not in text and "@Controller" not in text:
            continue

        controller = extract_class_name(text) or java_file.stem
        base_path = extract_class_mapping(text)
        is_lma = "/controller/lma/" in path_text or ".controller.lma." in text or "/lma/" in base_path

        for match in method_pattern.finditer(text):
            annotation = match.group("annotation")
            args = match.group("args")
            http_method = extract_request_method(annotation, args)
            handler_method = match.group("method")
            signature = match.group("signature")
            for method_path in extract_mapping_paths(args):
                endpoint_path = normalize_path(base_path, method_path)
                endpoints.append(
                    Endpoint(
                        http_method=http_method,
                        path=endpoint_path,
                        controller=controller,
                        handler_method=handler_method,
                        source_file=str(java_file.relative_to(dev_repo)),
                        request_model=extract_request_model(signature),
                        response_model=extract_response_model(signature, handler_method),
                        is_lma=is_lma,
                    )
                )

    return sorted(endpoints, key=lambda endpoint: (not endpoint.is_lma, endpoint.path, endpoint.http_method))


def endpoints_from_requirement(requirement: Requirement) -> list[Endpoint]:
    endpoints: list[Endpoint] = []
    seen: set[tuple[str, str]] = set()
    patterns = [
        re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_{}./-]+)", re.I),
        re.compile(r"(?<!\w)(/[A-Za-z0-9_{}./-]+)"),
    ]
    for text in [*requirement.api_details, requirement.raw_text]:
        for pattern in patterns:
            for match in pattern.finditer(text):
                if len(match.groups()) == 2:
                    explicit_method = True
                    method = match.group(1).upper()
                    path = match.group(2)
                else:
                    explicit_method = False
                    method = "GET"
                    path = match.group(1)
                key = (method, path)
                if key in seen or (not explicit_method and any(existing_path == path for _, existing_path in seen)):
                    continue
                seen.add(key)
                endpoints.append(
                    Endpoint(
                        http_method=method,
                        path=normalize_path(path),
                        controller="InputSpecification",
                        handler_method=camel_case(path, upper_first=False),
                        source_file="PRD/Jira input",
                        is_lma="/lma/" in normalize_path(path),
                        matched_score=10,
                        matched_terms=[path],
                    )
                )
    return endpoints


def scan_utility_catalog(automation_repo: Path) -> UtilityCatalog:
    catalog = UtilityCatalog()
    for java_file in automation_repo.rglob("*.java"):
        try:
            text = read_text(java_file)
        except OSError:
            continue
        class_name = extract_class_name(text)
        package = extract_package(text)
        fqcn = f"{package}.{class_name}" if package and class_name else class_name
        if class_name == "TokenUtil":
            catalog.token_util_package = fqcn
            method_match = re.search(
                r"(?m)^\s*public\s+static\s+(?:String|Object)\s+([A-Za-z0-9_]*token[A-Za-z0-9_]*)\s*\(\s*\)",
                text,
                re.I,
            )
            if method_match:
                catalog.token_method = method_match.group(1)
        elif class_name == "DBUtil":
            catalog.db_util_package = fqcn
        elif class_name == "RequestBuilder":
            catalog.request_builder_package = fqcn
    return catalog


def scan_existing_coverage(automation_repo: Path) -> tuple[set[str], set[str]]:
    covered_endpoints: set[str] = set()
    test_names: set[str] = set()
    for java_file in automation_repo.rglob("*.java"):
        file_name = java_file.name
        if not (file_name.endswith("Test.java") or "/test/" in str(java_file).replace(os.sep, "/")):
            continue
        try:
            text = read_text(java_file)
        except OSError:
            continue
        covered_endpoints.update(re.findall(r'"(/[^"\s]+)"', text))
        test_names.update(re.findall(r"\bvoid\s+([A-Za-z0-9_]+)\s*\(", text))
    return covered_endpoints, test_names


def rank_endpoints(requirement: Requirement, endpoints: list[Endpoint]) -> list[Endpoint]:
    requirement_tokens = tokens(requirement.raw_text)
    explicit_paths = set(re.findall(r"/[A-Za-z0-9_{}./-]+", requirement.raw_text))
    ranked: list[Endpoint] = []

    for endpoint in endpoints:
        endpoint_terms = tokens(" ".join([endpoint.path, endpoint.controller, endpoint.handler_method]))
        matched_terms = sorted(requirement_tokens & endpoint_terms)
        score = len(matched_terms)
        if endpoint.path in explicit_paths or any(path in endpoint.path or endpoint.path in path for path in explicit_paths):
            score += 10
            matched_terms.append(endpoint.path)
        if endpoint.is_lma:
            score += 1
        if score > 0:
            endpoint.matched_score = score
            endpoint.matched_terms = sorted(set(matched_terms))
            ranked.append(endpoint)

    return sorted(ranked, key=lambda endpoint: (-endpoint.matched_score, not endpoint.is_lma, endpoint.path))


def endpoint_test_base_name(endpoint: Endpoint) -> str:
    path_name = camel_case(endpoint.path.replace("{", "by-").replace("}", ""), upper_first=True)
    method_name = endpoint.http_method.lower().capitalize()
    return f"{method_name}{path_name}"


def build_test_cases(requirement: Requirement, endpoints: list[Endpoint], covered_endpoints: set[str]) -> list[dict[str, object]]:
    cases: list[dict[str, object]] = []
    if not endpoints:
        cases.append(
            {
                "name": f"{camel_case(requirement.title)}RequirementReview",
                "tags": ["regression"],
                "preconditions": ["PRD/Jira input is available", "Impacted APIs are confirmed with dev repository exploration"],
                "steps": [
                    "Review business rules and acceptance criteria",
                    "Map each rule to API behavior or UI/API flow",
                    "Identify test data setup and cleanup requirements",
                ],
                "expected": "All acceptance criteria have mapped API or E2E coverage candidates.",
                "endpoint": "TBD",
                "duplicate_risk": "none",
            }
        )
        return cases

    for endpoint in endpoints:
        duplicate_risk = "existing endpoint reference found" if endpoint.path in covered_endpoints else "none"
        success_tags = ["regression"]
        if any(term in requirement.raw_text.lower() for term in ("flow", "onboarding", "cpv", "aadhaar", "end to end", "e2e")):
            success_tags.insert(0, "e2e")
        cases.append(
            {
                "name": f"{endpoint_test_base_name(endpoint)}Success",
                "tags": success_tags,
                "preconditions": [
                    "Valid authenticated user token is available",
                    "Required database state is prepared with DBUtil/SQL setup",
                ],
                "steps": [
                    f"Call {endpoint.http_method} {endpoint.path} with a valid request",
                    "Validate HTTP status code",
                    "Validate response body fields required by acceptance criteria",
                    "Validate related database side effects when applicable",
                ],
                "expected": "API returns a successful response with the expected business data and schema.",
                "endpoint": f"{endpoint.http_method} {endpoint.path}",
                "duplicate_risk": duplicate_risk,
            }
        )
        cases.append(
            {
                "name": f"{endpoint_test_base_name(endpoint)}Unauthorized",
                "tags": ["regression"],
                "preconditions": ["No auth token or an expired token is used"],
                "steps": [
                    f"Call {endpoint.http_method} {endpoint.path} without a valid authorization token",
                    "Validate HTTP status code",
                    "Validate error response body",
                ],
                "expected": "API rejects the request with 401 or 403 and a consistent error body.",
                "endpoint": f"{endpoint.http_method} {endpoint.path}",
                "duplicate_risk": duplicate_risk,
            }
        )
        if endpoint.http_method in {"POST", "PUT", "PATCH"}:
            cases.append(
                {
                    "name": f"{endpoint_test_base_name(endpoint)}InvalidPayload",
                    "tags": ["regression"],
                    "preconditions": ["Authenticated user token is available"],
                    "steps": [
                        f"Call {endpoint.http_method} {endpoint.path} with missing or invalid required fields",
                        "Validate HTTP status code",
                        "Validate validation error details",
                    ],
                    "expected": "API returns 400/422 with field-level validation details and does not persist invalid data.",
                    "endpoint": f"{endpoint.http_method} {endpoint.path}",
                    "duplicate_risk": duplicate_risk,
                }
            )
        cases.append(
            {
                "name": f"{endpoint_test_base_name(endpoint)}Boundary",
                "tags": ["regression"],
                "preconditions": ["Boundary test data is prepared using SQL setup"],
                "steps": [
                    f"Call {endpoint.http_method} {endpoint.path} with boundary values from the PRD/Jira",
                    "Validate status and response body",
                    "Clean up inserted or mutated records",
                ],
                "expected": "API handles minimum, maximum, empty, null, and duplicate values according to business rules.",
                "endpoint": f"{endpoint.http_method} {endpoint.path}",
                "duplicate_risk": duplicate_risk,
            }
        )
    return cases


def markdown_list(items: list[str]) -> str:
    if not items:
        return "- Not specified"
    return "\n".join(f"- {item}" for item in items)


def write_test_cases(output_dir: Path, requirement: Requirement, cases: list[dict[str, object]]) -> None:
    lines = [
        f"# QA Test Cases: {requirement.title}",
        "",
        "## Acceptance Criteria",
        markdown_list(requirement.acceptance_criteria),
        "",
        "## API Details from Input",
        markdown_list(requirement.api_details),
        "",
        "## Edge Cases from Input",
        markdown_list(requirement.edge_cases),
        "",
        "## Generated Test Cases",
        "",
    ]
    for index, case in enumerate(cases, start=1):
        lines.extend(
            [
                f"### {index}. {case['name']}",
                f"- Tags: {', '.join(case['tags'])}",
                f"- Endpoint: {case['endpoint']}",
                f"- Duplicate risk: {case['duplicate_risk']}",
                "- Preconditions:",
                markdown_list(case["preconditions"]),  # type: ignore[arg-type]
                "- Steps:",
                markdown_list(case["steps"]),  # type: ignore[arg-type]
                f"- Expected result: {case['expected']}",
                "",
            ]
        )
    (output_dir / "test-cases.md").write_text("\n".join(lines), encoding="utf-8")


def java_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def request_invocation(endpoint: Endpoint, include_auth: bool) -> list[str]:
    target = "authorizedRequest()" if include_auth else "given().baseUri(baseUri()).contentType(ContentType.JSON)"
    lines = [f"        Response response = {target}"]
    for path_param in re.findall(r"\{([^}/]+)}", endpoint.path):
        lines.append(f"                .pathParam(\"{java_string(path_param)}\", testPathValue(\"{java_string(path_param)}\"))")
    if endpoint.http_method in {"POST", "PUT", "PATCH"}:
        lines.append(f"                .body(validPayload(\"{java_string(endpoint.handler_method)}\"))")
    lines.extend(
        [
            "                .when()",
            f"                .{endpoint.http_method.lower()}(\"{java_string(endpoint.path)}\");",
        ]
    )
    return lines


def build_java_test(requirement: Requirement, endpoints: list[Endpoint], utilities: UtilityCatalog, package_name: str) -> str:
    class_name = camel_case(requirement.title, upper_first=True) + "ApiTest"
    imports = [
        "import io.restassured.http.ContentType;",
        "import io.restassured.response.Response;",
        "import io.restassured.specification.RequestSpecification;",
        "import org.testng.annotations.AfterMethod;",
        "import org.testng.annotations.BeforeClass;",
        "import org.testng.annotations.Test;",
        "",
        "import java.util.HashMap;",
        "import java.util.Map;",
        "",
        "import static io.restassured.RestAssured.given;",
        "import static org.hamcrest.Matchers.anyOf;",
        "import static org.hamcrest.Matchers.is;",
        "import static org.hamcrest.Matchers.notNullValue;",
    ]
    if utilities.token_util_package and utilities.token_method:
        imports.insert(0, f"import {utilities.token_util_package};")

    lines = [f"package {package_name};", "", *imports, "", f"public class {class_name} {{", ""]
    detected = []
    if utilities.token_util_package:
        detected.append(f"TokenUtil={utilities.token_util_package}")
    if utilities.db_util_package:
        detected.append(f"DBUtil={utilities.db_util_package}")
    if utilities.request_builder_package:
        detected.append(f"RequestBuilder={utilities.request_builder_package}")
    if detected:
        lines.extend(["    // Detected framework utilities: " + ", ".join(detected), ""])
    lines.extend(
        [
            "    @BeforeClass(alwaysRun = true)",
            "    public void setUpTestData() {",
            "        // TODO: Prepare deterministic test data with DBUtil or framework SQL helpers.",
            "    }",
            "",
            "    @AfterMethod(alwaysRun = true)",
            "    public void cleanUpTestData() {",
            "        // TODO: Clean up records created by each test to keep tests independent.",
            "    }",
            "",
        ]
    )

    for endpoint in endpoints:
        base = endpoint_test_base_name(endpoint)
        success_groups = '{"regression"}'
        if any(term in requirement.raw_text.lower() for term in ("flow", "onboarding", "cpv", "aadhaar", "end to end", "e2e")):
            success_groups = '{"e2e", "regression"}'
        lines.extend(
            [
                f"    @Test(groups = {success_groups}, description = \"Validate successful {endpoint.http_method} {java_string(endpoint.path)}\")",
                f"    public void {lower_first(base + 'Success')}() {{",
                *request_invocation(endpoint, include_auth=True),
                "",
                "        response.then()",
                "                .statusCode(anyOf(is(200), is(201)))",
                "                .body(notNullValue());",
                "    }",
                "",
                f"    @Test(groups = {{\"regression\"}}, description = \"Validate auth rejection for {endpoint.http_method} {java_string(endpoint.path)}\")",
                f"    public void {lower_first(base + 'Unauthorized')}() {{",
                *request_invocation(endpoint, include_auth=False),
                "",
                "        response.then()",
                "                .statusCode(anyOf(is(401), is(403)))",
                "                .body(notNullValue());",
                "    }",
                "",
            ]
        )
        if endpoint.http_method in {"POST", "PUT", "PATCH"}:
            lines.extend(
                [
                    f"    @Test(groups = {{\"regression\"}}, description = \"Validate payload rules for {endpoint.http_method} {java_string(endpoint.path)}\")",
                    f"    public void {lower_first(base + 'InvalidPayload')}() {{",
                    "        Response response = authorizedRequest()",
                    "                .body(invalidPayload())",
                    "                .when()",
                    f"                .{endpoint.http_method.lower()}(\"{java_string(endpoint.path)}\");",
                    "",
                    "        response.then()",
                    "                .statusCode(anyOf(is(400), is(422)))",
                    "                .body(notNullValue());",
                    "    }",
                    "",
                ]
            )

    lines.extend(
        [
            "    private RequestSpecification authorizedRequest() {",
            "        return given()",
            "                .baseUri(baseUri())",
            "                .contentType(ContentType.JSON)",
            "                .header(\"Authorization\", \"Bearer \" + authToken());",
            "    }",
            "",
            "    private String baseUri() {",
            "        return System.getProperty(\"base.uri\", \"http://localhost:8080\");",
            "    }",
            "",
            "    private String authToken() {",
        ]
    )
    if utilities.token_util_package and utilities.token_method:
        lines.append(f"        return {Path(utilities.token_util_package).name}.{utilities.token_method}();")
    else:
        lines.extend(
            [
                "        String token = System.getProperty(\"auth.token\");",
                "        if (token == null || token.isBlank()) {",
                "            throw new IllegalStateException(\"Set -Dauth.token or wire this test to TokenUtil.\");",
                "        }",
                "        return token;",
            ]
        )
    lines.extend(
        [
            "    }",
            "",
            "    private String testPathValue(String name) {",
            "        return System.getProperty(\"test.path.\" + name, \"1\");",
            "    }",
            "",
            "    private Map<String, Object> validPayload(String scenario) {",
            "        Map<String, Object> payload = new HashMap<>();",
            "        // TODO: Populate request body fields from RequestBuilder or existing payload factories.",
            "        payload.put(\"scenario\", scenario);",
            "        return payload;",
            "    }",
            "",
            "    private Map<String, Object> invalidPayload() {",
            "        return new HashMap<>();",
            "    }",
            "}",
            "",
        ]
    )
    return "\n".join(lines)


def write_java(output_dir: Path, requirement: Requirement, endpoints: list[Endpoint], utilities: UtilityCatalog, package_name: str) -> Path:
    java_dir = output_dir / "java"
    java_dir.mkdir(parents=True, exist_ok=True)
    class_name = camel_case(requirement.title, upper_first=True) + "ApiTest"
    java_path = java_dir / f"{class_name}.java"
    java_path.write_text(build_java_test(requirement, endpoints, utilities, package_name), encoding="utf-8")
    return java_path


def write_coverage(
    output_dir: Path,
    endpoints: list[Endpoint],
    impacted: list[Endpoint],
    covered_endpoints: set[str],
    cases: list[dict[str, object]],
) -> None:
    impacted_paths = {endpoint.path for endpoint in impacted}
    covered_impacted = impacted_paths & covered_endpoints
    coverage = round((len(covered_impacted) / len(impacted_paths)) * 100, 2) if impacted_paths else 0.0
    missing = sorted(impacted_paths - covered_endpoints)
    lma_endpoints = [endpoint for endpoint in endpoints if endpoint.is_lma]
    lines = [
        "# Coverage Insights",
        "",
        f"- Total discovered APIs: {len(endpoints)}",
        f"- Discovered LMA APIs: {len(lma_endpoints)}",
        f"- Impacted APIs: {len(impacted_paths)}",
        f"- Existing impacted API references in automation: {len(covered_impacted)}",
        f"- Approximate impacted API coverage before generated tests: {coverage}%",
        f"- Generated test scenarios: {len(cases)}",
        "",
        "## Impacted APIs",
    ]
    if impacted:
        for endpoint in impacted:
            lines.append(
                f"- {endpoint.http_method} {endpoint.path} "
                f"({endpoint.controller}.{endpoint.handler_method}, score={endpoint.matched_score}, terms={', '.join(endpoint.matched_terms) or 'n/a'})"
            )
    else:
        lines.append("- No impacted API automatically matched. Review requirements and API details manually.")
    lines.extend(["", "## Missing Existing Coverage"])
    lines.extend(f"- {path}" for path in missing) if missing else lines.append("- None among matched impacted APIs.")
    lines.extend(
        [
            "",
            "## Suggested Additions",
            "- Add success, auth failure, validation failure, and boundary tests for each missing impacted API.",
            "- Add SQL setup/cleanup for mutable onboarding, CPV, and Aadhaar data.",
            "- Check response consistency for status, error code, message, and trace/correlation identifiers.",
            "- Review controller validation annotations for missing required-field or format checks.",
        ]
    )
    (output_dir / "coverage-insights.md").write_text("\n".join(lines), encoding="utf-8")


def run_suite(automation_repo: Path, suite_file: str, report_path: str) -> ExecutionResult:
    command = ["mvn", "test", f"-DsuiteXmlFile={suite_file}"]
    process = subprocess.run(
        command,
        cwd=str(automation_repo),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    output_tail = "\n".join(process.stdout.splitlines()[-80:])
    report = automation_repo / report_path
    return ExecutionResult(
        suite=suite_file,
        command=" ".join(command),
        return_code=process.returncode,
        report_path=report_path,
        report_exists=report.exists(),
        output_tail=output_tail,
    )


def write_execution_summary(output_dir: Path, execution_results: list[ExecutionResult], cases: list[dict[str, object]]) -> None:
    lines = [
        "# Execution Summary",
        "",
        f"- Total generated test scenarios: {len(cases)}",
    ]
    if not execution_results:
        lines.extend(
            [
                "- Execution: skipped",
                "- Passed: not available",
                "- Failed: not available",
                "",
                "Run the framework suites after adapting generated Java to the project structure:",
                "",
                "```bash",
                "mvn test -DsuiteXmlFile=testng-e2e.xml",
                "mvn test -DsuiteXmlFile=testng-regression.xml",
                "```",
            ]
        )
    else:
        failed = [result for result in execution_results if result.return_code != 0]
        lines.extend(
            [
                f"- Suites executed: {len(execution_results)}",
                f"- Suites passed: {len(execution_results) - len(failed)}",
                f"- Suites failed: {len(failed)}",
                "",
                "## Suite Details",
            ]
        )
        for result in execution_results:
            lines.extend(
                [
                    f"### {result.suite}",
                    f"- Command: `{result.command}`",
                    f"- Return code: {result.return_code}",
                    f"- Report: `{result.report_path}`",
                    f"- Report exists: {result.report_exists}",
                    "",
                    "```text",
                    result.output_tail,
                    "```",
                    "",
                ]
            )
    (output_dir / "execution-summary.md").write_text("\n".join(lines), encoding="utf-8")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate QA automation artifacts from PRD/Jira input.")
    parser.add_argument("--prd-file", required=True, type=Path, help="Path to PRD/Jira markdown or text file.")
    parser.add_argument("--automation-repo", type=Path, default=Path("."), help="Path to captain-app-automation.")
    parser.add_argument("--dev-repo", type=Path, default=Path("../sales-dashboard-java"), help="Path to sales-dashboard-java.")
    parser.add_argument("--output-dir", type=Path, default=Path("generated/qa"), help="Directory for generated artifacts.")
    parser.add_argument("--package", default="com.captain.qa.generated", help="Package for generated Java skeleton.")
    parser.add_argument("--max-endpoints", type=int, default=8, help="Maximum impacted endpoints to include in generated Java.")
    parser.add_argument("--execute", action="store_true", help="Run E2E and regression suites after artifact generation.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    prd_file = args.prd_file.resolve()
    automation_repo = args.automation_repo.resolve()
    dev_repo = args.dev_repo.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if not prd_file.exists():
        print(f"PRD/Jira input file not found: {prd_file}", file=sys.stderr)
        return 2

    requirement = parse_requirement(prd_file)
    discovered_endpoints = scan_dev_repo(dev_repo)
    requirement_endpoints = endpoints_from_requirement(requirement)
    discovered_keys = {(endpoint.http_method, endpoint.path) for endpoint in discovered_endpoints}
    supplemental_endpoints = [
        endpoint for endpoint in requirement_endpoints if (endpoint.http_method, endpoint.path) not in discovered_keys
    ]
    endpoints = [*discovered_endpoints, *supplemental_endpoints]
    covered_endpoints, existing_test_names = scan_existing_coverage(automation_repo)
    utilities = scan_utility_catalog(automation_repo)
    impacted = rank_endpoints(requirement, endpoints)[: args.max_endpoints]
    cases = build_test_cases(requirement, impacted, covered_endpoints)
    java_path = write_java(output_dir, requirement, impacted, utilities, args.package)
    write_test_cases(output_dir, requirement, cases)
    write_coverage(output_dir, endpoints, impacted, covered_endpoints, cases)

    execution_results: list[ExecutionResult] = []
    if args.execute:
        for suite_file, report_path in (
            ("testng-e2e.xml", "reports/e2e-report.html"),
            ("testng-regression.xml", "reports/regression-report.html"),
        ):
            if (automation_repo / suite_file).exists():
                execution_results.append(run_suite(automation_repo, suite_file, report_path))
            else:
                execution_results.append(
                    ExecutionResult(
                        suite=suite_file,
                        command="not run; suite file not found",
                        return_code=127,
                        report_path=report_path,
                        report_exists=False,
                        output_tail=f"{suite_file} does not exist in {automation_repo}",
                    )
                )
    write_execution_summary(output_dir, execution_results, cases)

    summary = {
        "requirement": asdict(requirement),
        "dev_repo": str(dev_repo),
        "automation_repo": str(automation_repo),
        "generated_java": str(java_path),
        "discovered_endpoint_count": len(endpoints),
        "impacted_endpoint_count": len(impacted),
        "existing_endpoint_reference_count": len(covered_endpoints),
        "existing_test_method_count": len(existing_test_names),
        "generated_test_case_count": len(cases),
        "reports": {
            "e2e": "reports/e2e-report.html",
            "regression": "reports/regression-report.html",
        },
        "execution": [asdict(result) for result in execution_results],
    }
    (output_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"Generated QA artifacts in {output_dir}")
    print(f"Generated Java skeleton: {java_path}")
    print(f"Impacted endpoints: {len(impacted)} / discovered endpoints: {len(endpoints)}")
    return 0 if all(result.return_code == 0 for result in execution_results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
