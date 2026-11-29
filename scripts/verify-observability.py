#!/usr/bin/env python3
"""Generate synthetic requests and verify the running observability Compose stack."""

import argparse
import json
import os
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CLIENTS = "http://127.0.0.1:8101"
TICKETS = "http://127.0.0.1:8103"
PROMETHEUS = "http://127.0.0.1:9090"
JAEGER = "http://127.0.0.1:16686"


def call(url, data=None, *, headers=None, expected=200, ndjson=False):
    request = Request(url, headers=headers or {})
    if data is not None:
        request.data = json.dumps(data).encode()
        request.add_header("Content-Type", "application/json")
    try:
        response = urlopen(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        if response.status != expected:
            raise RuntimeError(f"{request.get_method()} {url}: "
                               f"expected {expected}, got {response.status}")
        return [json.loads(line) for line in response if line.strip()] if ndjson else json.load(response)


def traces_since(start):
    params = urlencode({
        "query.serviceName": "tickets", "query.operationName": "POST /tickets",
        "query.startTimeMin": start.isoformat(), "query.startTimeMax": datetime.now(timezone.utc).isoformat(),
        "query.numTraces": 20,
    })
    chunks = call(f"{JAEGER}/api/v3/traces?{params}", ndjson=True)
    services_by_trace = {}
    status_by_trace = {}
    for chunk in chunks:
        for resource in chunk.get("result", {}).get("resourceSpans", []):
            attrs = {item["key"]: item["value"] for item in resource["resource"]["attributes"]}
            service = attrs["service.name"]["stringValue"]
            for scope in resource["scopeSpans"]:
                for span in scope["spans"]:
                    trace_id = span["traceId"]
                    services_by_trace.setdefault(trace_id, set()).add(service)
                    if service == "tickets" and span["name"] == "POST /tickets":
                        tags = {item["key"]: item["value"] for item in span["attributes"]}
                        status = tags.get("http.response.status_code", tags.get("http.status_code", {}))
                        status_by_trace[trace_id] = int(status.get("intValue", 0))
    return {
        status: f"{JAEGER}/trace/{trace_id}"
        for trace_id, status in status_by_trace.items()
        if status in (201, 422) and {"tickets", "clients", "equipment"} <= services_by_trace[trace_id]
    }


def ticket_counters():
    query = urlencode({"query": 'sum by (status) (service_http_request_duration_seconds_count'
                               '{service="tickets",route="/tickets",method="POST",status=~"201|422"})'})
    series = call(f"{PROMETHEUS}/api/v1/query?{query}")["data"]["result"]
    return {int(item["metric"]["status"]): float(item["value"][1]) for item in series}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=40, help="Seconds to send synthetic traffic")
    args = parser.parse_args()
    targets = call(f"{PROMETHEUS}/api/v1/targets")["data"]["activeTargets"]
    healthy = [target for target in targets if target["health"] == "up"]
    if len(healthy) != 10:
        raise RuntimeError(f"Expected 10 healthy Prometheus targets, got {len(healthy)}")
    print("Prometheus targets: 10/10 UP", flush=True)

    headers = {"X-Internal-Key": os.getenv("INTERNAL_API_KEY", "local-study-internal-key-change-before-deploy")}
    demo_id = time.time_ns() // 1_000
    client = call(f"{CLIENTS}/clients", {
        "max_id": demo_id, "phone": "+79" + str(demo_id)[-9:],
        "name": "Демонстрационный клиент №10", "city": "Москва", "consent": True,
    }, headers=headers, expected=201)

    start = datetime.now(timezone.utc)
    baseline = ticket_counters()
    counts = {201: 0, 422: 0}
    elapsed = 0.0
    started = time.monotonic()
    while elapsed < args.duration or min(counts.values()) == 0:
        correct = sum(counts.values()) % (4 if elapsed < args.duration / 2 else 2) != 1
        status = 201 if correct else 422
        result = call(f"{TICKETS}/tickets", {
            "client_id": client["id"], "service_type": "repair",
            "serial_number": "00M123456789012" if correct else "INVALID",
        }, headers=headers, expected=status)
        if correct and result.get("printer_model") != "X1C":
            raise RuntimeError("Ticket did not contain model X1C")
        if not correct and "Serial must contain" not in result.get("detail", ""):
            raise RuntimeError("Expected the serial number validation response from equipment")
        counts[status] += 1
        time.sleep(0.45 if elapsed < args.duration / 2 else 0.25)
        elapsed = time.monotonic() - started
    print(f"POST /tickets: {counts[201]} × HTTP 201 (X1C), {counts[422]} × HTTP 422", flush=True)

    until = time.monotonic() + 30
    while time.monotonic() < until:
        found = traces_since(start)
        observed = ticket_counters()
        if set(found) == {201, 422} and all(
            observed.get(code, 0) - baseline.get(code, 0) >= count for code, count in counts.items()
        ):
            print("Prometheus counters: HTTP 201 and HTTP 422 observed")
            for code in (201, 422):
                print(f"Jaeger {code}: {found[code]}")
            return
        time.sleep(2)
    raise RuntimeError("Prometheus did not scrape both statuses or Jaeger did not receive both complete traces")


if __name__ == "__main__":
    main()
