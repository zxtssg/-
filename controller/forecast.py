"""BALP forecast adapter (B1 history-only, B3 history+game), dependency-free.

LightGBM models are exported as JSON trees by
experiments/phase3a_export_runtime_models.py; scoring is a plain traversal so the
controller needs no third-party packages on the autoscaling host.
"""
from __future__ import annotations

import json
from pathlib import Path


def _tree_value(node: dict, values: list) -> float:
    while True:
        if "leaf" in node:
            return float(node["leaf"])
        threshold = node["threshold"]
        value = values[node["feature"]]
        if value is None:
            go_left = node.get("default_left", True)
        else:
            go_left = value <= threshold if node.get("decision", "<=") == "<=" else value >= threshold
        node = node["left"] if go_left else node["right"]


class Forecast:
    def __init__(self, directory: str, horizon_seconds: int = 60):
        self.directory = Path(directory)
        self.horizon = horizon_seconds
        self.models = {}
        index_path = self.directory / "forecast_index.json"
        if index_path.is_file():
            index = json.loads(index_path.read_text(encoding="utf-8"))
            for key, spec in index.items():
                path = self.directory / spec["file"]
                if path.is_file():
                    document = json.loads(path.read_text(encoding="utf-8"))
                    document["feature_names"] = spec["features"]
                    self.models[key] = document

    def predict(self, kind: str, name: str, features: dict | None) -> float | None:
        document = self.models.get(f"{kind}:{name}")
        if document is None or features is None:
            return None
        columns = document["feature_names"]
        try:
            values = [float(features[column]) for column in columns]
        except (KeyError, TypeError, ValueError):
            return None
        total = 0.0
        for tree in document["trees"]:
            total += _tree_value(tree, values)
        return max(0.0, total)
