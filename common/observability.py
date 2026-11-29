from time import perf_counter

from fastapi.responses import Response
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import CollectorRegistry, Histogram
from prometheus_client.openmetrics.exposition import CONTENT_TYPE_LATEST, generate_latest


def make_tracer_provider(settings):
    if not settings.observability_enabled or not settings.otlp_traces_endpoint:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": settings.service_name}))
    exporter = OTLPSpanExporter(endpoint=settings.otlp_traces_endpoint, timeout=3)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


class HttpMetrics:
    def __init__(self, service):
        self.service = service
        self.registry = CollectorRegistry()
        self.duration = Histogram(
            "service_http_request_duration_seconds",
            "Duration of completed HTTP requests in seconds",
            ("service", "method", "route", "status"),
            registry=self.registry,
        )

    async def scrape(self):
        return Response(generate_latest(self.registry), media_type=CONTENT_TYPE_LATEST)

    def middleware(self, app):
        async def observe(scope, receive, send):
            if scope["type"] != "http" or scope["path"] == "/metrics":
                await app(scope, receive, send)
                return

            started = perf_counter()
            status = 500
            method = scope["method"]
            if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
                method = "OTHER"

            async def observe_response(message):
                nonlocal status
                if message["type"] == "http.response.start":
                    status = message["status"]
                await send(message)

            try:
                await app(scope, receive, observe_response)
            finally:
                route = getattr(scope.get("route"), "path_format", "unmatched")
                self.duration.labels(self.service, method, route, str(status)).observe(perf_counter() - started)

        return observe
