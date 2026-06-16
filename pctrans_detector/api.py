"""Dependency-light JSON HTTP API for the streaming detector."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .runtime import AccidentDetector, load_detector


class DetectorRequestHandler(BaseHTTPRequestHandler):
    detector: AccidentDetector

    def _json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _respond(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(body, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._respond(
                200,
                {
                    "status": "ok",
                    "model_version": self.detector.artifact["model_version"],
                    "probability_scope": self.detector.artifact["probability_scope"],
                    "required_sensors": list(self.detector.sensors),
                },
            )
            return
        self._respond(404, {"error": "Not found. Use GET /health or POST /predict."})

    def do_POST(self) -> None:  # noqa: N802
        try:
            body = self._json_body()
            stream_id = str(body.get("stream_id", "default"))
            if self.path == "/reset":
                self._respond(200, self.detector.reset(stream_id))
                return
            if self.path != "/predict":
                self._respond(404, {"error": "Not found. Use POST /predict or POST /reset."})
                return
            if "readings" in body:
                predictions = self.detector.predict_many(body["readings"], stream_id=stream_id)
                self._respond(200, {"stream_id": stream_id, "predictions": predictions})
                return
            reading = body.get("sensors", body.get("reading"))
            if not isinstance(reading, dict):
                raise ValueError("Provide a sensor object as 'sensors' or 'reading'.")
            prediction = self.detector.predict(
                reading,
                timestamp=body.get("timestamp"),
                stream_id=stream_id,
            )
            self._respond(200, prediction)
        except (TypeError, ValueError, json.JSONDecodeError) as error:
            self._respond(400, {"error": str(error)})
        except Exception as error:  # pragma: no cover - last-resort API response
            self._respond(500, {"error": f"Internal server error: {error}"})

    def log_message(self, format: str, *args: Any) -> None:
        print(f"API {self.address_string()} - {format % args}")


def serve(model_path: str | Path, host: str = "127.0.0.1", port: int = 8000) -> None:
    detector = load_detector(model_path)
    handler = type("BoundDetectorRequestHandler", (DetectorRequestHandler,), {"detector": detector})
    server = ThreadingHTTPServer((host, port), handler)
    print(f"PCTRAN detector API listening on http://{host}:{port}")
    print("Endpoints: GET /health, POST /predict, POST /reset")
    server.serve_forever()