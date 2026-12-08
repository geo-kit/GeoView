"""Validation helpers for local artifacts published by the pro agent."""

from __future__ import annotations

import hashlib
import json
import os
import pickle
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

SCHEMA_VERSION = 1
RESULT_TYPE = "field_states"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SATURATION_NAMES = frozenset({"SWAT", "SOIL", "SGAS"})


class AgentResultError(RuntimeError):
    pass


class TransientAgentResultError(AgentResultError):
    """The pointer or artifact may still become readable; retry later."""


class InvalidAgentResultError(AgentResultError):
    """The run is readable but violates the production artifact contract."""


class SourceModelMismatchError(InvalidAgentResultError):
    """The result belongs to a model other than the one currently loaded."""


@dataclass(frozen=True)
class ValidatedFieldStates:
    pressure: np.ndarray
    saturations: dict[str, np.ndarray]
    welldata: pd.DataFrame


def source_model_id(path: str | Path) -> str:
    """Return an opaque stable identity without exposing the trusted path."""
    canonical = canonical_model_path(path)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_model_snapshot(
    *,
    loaded_model_path: str | Path,
    grid_dimensions: Sequence[int] | None,
    total_cells: int | None,
    active_cells: int | None,
    phases: Sequence[str],
    start_date: Any,
    end_date: Any,
    time_steps: int | None,
    well_names: Sequence[str],
    available_properties: Sequence[str],
    state_attributes: Sequence[str],
    well_controls: Sequence[Mapping[str, Any]] = (),
    schedule_end_date: Any = None,
) -> dict[str, Any]:
    dimensions = None
    if grid_dimensions is not None:
        values = tuple(int(value) for value in grid_dimensions)
        if len(values) == 3 and all(value > 0 for value in values):
            dimensions = list(values)
    return {
        "schema_version": 1,
        "model_name": Path(loaded_model_path).name,
        "source_model_id": source_model_id(loaded_model_path),
        "grid_dimensions": dimensions,
        "total_cells": _optional_non_negative_int(total_cells),
        "active_cells": _optional_non_negative_int(active_cells),
        "phases": _safe_strings(phases),
        "start_date": str(start_date) if start_date else None,
        "end_date": str(end_date) if end_date else None,
        "schedule_end_date": (
            str(schedule_end_date) if schedule_end_date else None
        ),
        "time_steps": _optional_non_negative_int(time_steps),
        "well_names": _safe_strings(well_names),
        "well_controls": [
            {
                "well": item.get("well"),
                "role": item.get("role"),
                "status": item.get("status"),
                "control": item.get("control"),
                "value": item.get("value"),
                "unit": item.get("unit"),
            }
            for item in well_controls
            if isinstance(item, Mapping)
        ],
        "available_properties": _safe_strings(available_properties),
        "state_attributes": _safe_strings(state_attributes),
    }


def read_latest_run_id(latest_path: Path) -> str:
    """Read an atomic pointer; malformed JSON is treated as transient."""
    try:
        value = json.loads(latest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TransientAgentResultError("latest pointer is not readable") from exc
    if not isinstance(value, Mapping):
        raise InvalidAgentResultError("latest pointer must be an object")
    run_id = value.get("run_id")
    if not isinstance(run_id, str) or _RUN_ID.fullmatch(run_id) is None:
        raise InvalidAgentResultError("latest pointer has an invalid run_id")
    return run_id


def read_run_manifest(results_root: Path, run_id: str) -> dict[str, Any]:
    run_dir = _safe_run_dir(results_root, run_id)
    try:
        value = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise TransientAgentResultError("run manifest is not readable") from exc
    if not isinstance(value, dict):
        raise InvalidAgentResultError("run manifest must be an object")
    if value.get("run_id") != run_id:
        raise InvalidAgentResultError("manifest run_id does not match the pointer")
    return value


def load_field_states(
    results_root: Path,
    manifest: Mapping[str, Any],
    *,
    loaded_model_path: str | Path,
    grid_dimensions: Sequence[int],
    actnum: Any,
    current_well_names: Sequence[str],
) -> ValidatedFieldStates:
    run_id = _validate_manifest(manifest, loaded_model_path)
    run_dir = _safe_run_dir(results_root, run_id)
    artifacts = manifest["artifacts"]
    artifact_path = _safe_artifact_file(run_dir, artifacts["states"])
    try:
        with artifact_path.open("rb") as stream:
            payload = pickle.load(stream)
    except (OSError, EOFError) as exc:
        raise TransientAgentResultError("states artifact is not readable") from exc
    except (pickle.PickleError, AttributeError, ImportError, IndexError) as exc:
        raise InvalidAgentResultError("states artifact is invalid") from exc
    return validate_field_states(
        payload,
        grid_dimensions=grid_dimensions,
        actnum=actnum,
        current_well_names=current_well_names,
    )


def validate_field_states(
    payload: Any,
    *,
    grid_dimensions: Sequence[int],
    actnum: Any,
    current_well_names: Sequence[str],
) -> ValidatedFieldStates:
    """Validate the complete payload without mutating the current GeoView field."""
    if not isinstance(payload, Mapping):
        raise InvalidAgentResultError("states payload must be an object")
    required = {"pressure", "saturations", "welldata", "wellnames", "dates"}
    if not required.issubset(payload):
        raise InvalidAgentResultError("states payload is missing required fields")

    dimensions = tuple(int(value) for value in grid_dimensions)
    if len(dimensions) != 3 or any(value <= 0 for value in dimensions):
        raise InvalidAgentResultError("loaded grid dimensions are invalid")
    active_mask = np.asarray(actnum).ravel(order="F").astype(bool)
    if active_mask.size != int(np.prod(dimensions)):
        raise InvalidAgentResultError("ACTNUM does not match loaded grid dimensions")
    active_cells = int(np.count_nonzero(active_mask))

    pressure = np.asarray(payload["pressure"], dtype=float)
    if pressure.ndim != 2 or pressure.shape[0] < 2:
        raise InvalidAgentResultError("pressure must have shape (time, active_cell)")
    if pressure.shape[1] != active_cells:
        raise InvalidAgentResultError("pressure does not match loaded active cells")

    raw_saturations = payload["saturations"]
    if not isinstance(raw_saturations, Mapping) or not raw_saturations:
        raise InvalidAgentResultError("saturations must be a non-empty object")
    if not set(raw_saturations).issubset(_SATURATION_NAMES):
        raise InvalidAgentResultError("saturations contain an unknown phase")
    saturations: dict[str, np.ndarray] = {}
    for name, values in raw_saturations.items():
        array = np.asarray(values, dtype=float)
        if array.shape != pressure.shape:
            raise InvalidAgentResultError("saturation shape does not match pressure")
        saturations[str(name)] = array

    raw_wellnames = payload["wellnames"]
    if not isinstance(raw_wellnames, (list, tuple)) or not all(
        isinstance(name, str) and name for name in raw_wellnames
    ):
        raise InvalidAgentResultError("wellnames must be a list of names")
    wellnames = tuple(raw_wellnames)
    if len(wellnames) != len(set(wellnames)):
        raise InvalidAgentResultError("wellnames must be unique")
    if set(wellnames) != set(current_well_names):
        raise InvalidAgentResultError("wellnames do not match the loaded model")

    welldata = payload["welldata"]
    if not isinstance(welldata, pd.DataFrame):
        raise InvalidAgentResultError("welldata must be a DataFrame")
    if wellnames:
        if not {"WELL", "DATE"}.issubset(welldata.columns):
            raise InvalidAgentResultError("welldata is missing WELL or DATE")
        if set(welldata["WELL"].unique()) != set(wellnames):
            raise InvalidAgentResultError("welldata names do not match wellnames")
        counts = welldata.groupby("WELL").size()
        if not np.all(counts.to_numpy() == pressure.shape[0]):
            raise InvalidAgentResultError(
                "welldata time dimension does not match states"
            )
    elif not welldata.empty:
        raise InvalidAgentResultError("welldata must be empty when there are no wells")

    raw_dates = payload["dates"]
    if not isinstance(raw_dates, (list, tuple)) or len(raw_dates) != pressure.shape[0]:
        raise InvalidAgentResultError("dates must match the state time dimension")
    return ValidatedFieldStates(
        pressure=pressure,
        saturations=saturations,
        welldata=welldata,
    )


def to_spatial_states(
    states: ValidatedFieldStates,
    *,
    grid_dimensions: Sequence[int],
    actnum: Any,
) -> ValidatedFieldStates:
    """Prepare fully spatial arrays before the first mutation of GeoView state."""
    dimensions = tuple(int(value) for value in grid_dimensions)
    active_mask = np.asarray(actnum).ravel(order="F").astype(bool)

    def spatial(values: np.ndarray) -> np.ndarray:
        padded = np.zeros((values.shape[0], active_mask.size), dtype=float)
        padded[:, active_mask] = values
        return padded.reshape((values.shape[0], *dimensions), order="F")

    return ValidatedFieldStates(
        pressure=spatial(states.pressure),
        saturations={
            name: spatial(values) for name, values in states.saturations.items()
        },
        welldata=states.welldata,
    )


def apply_staged_field_states(
    field: Any,
    states: ValidatedFieldStates,
    update_callback: Callable[[Any], None],
) -> None:
    """Apply prevalidated spatial states and roll back if rendering fails."""
    previous_states = {}
    for key in ("PRESSURE", "SWAT", "SOIL", "SGAS"):
        try:
            previous_states[key] = getattr(field.states, key)
        except AttributeError:
            pass
    previous_welldata = field.wells.results
    try:
        field.states.pressure = states.pressure
        for key in ("SWAT", "SOIL", "SGAS"):
            try:
                setattr(field.states, key, states.saturations.get(key))
            except AttributeError:
                if key in states.saturations:
                    raise
        field.wells.results = states.welldata
        update_callback(field)
    except Exception:
        for key, value in previous_states.items():
            setattr(field.states, key, value)
        field.wells.results = previous_welldata
        raise


def canonical_model_path(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(Path(path).resolve(strict=False))))


def _validate_manifest(
    manifest: Mapping[str, Any], loaded_model_path: str | Path
) -> str:
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise InvalidAgentResultError("unsupported result schema_version")
    if manifest.get("workflow_id") != "reservoir_forecast":
        raise InvalidAgentResultError("unexpected workflow_id")
    if manifest.get("status") != "ok":
        raise InvalidAgentResultError("field states result is not successful")
    if manifest.get("type") != RESULT_TYPE:
        raise InvalidAgentResultError("unexpected result type")
    run_id = manifest.get("run_id")
    if not isinstance(run_id, str):
        raise InvalidAgentResultError("manifest has an invalid run_id")
    source = manifest.get("source_model")
    if not isinstance(source, Mapping) or not isinstance(source.get("path"), str):
        raise InvalidAgentResultError("manifest source_model is invalid")
    for key in ("size", "mtime_ns"):
        if not isinstance(source.get(key), int) or source[key] < 0:
            raise InvalidAgentResultError("manifest source identity is incomplete")
    digest = source.get("sha256")
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise InvalidAgentResultError("manifest source identity is incomplete")
    if canonical_model_path(source["path"]) != canonical_model_path(loaded_model_path):
        raise SourceModelMismatchError("result belongs to a different model")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, Mapping) or not isinstance(
        artifacts.get("states"), str
    ):
        raise InvalidAgentResultError("manifest states artifact is missing")
    return run_id


def _safe_run_dir(results_root: Path, run_id: str) -> Path:
    if _RUN_ID.fullmatch(run_id) is None:
        raise InvalidAgentResultError("invalid run_id")
    root = results_root.resolve(strict=False)
    run_dir = (root / run_id).resolve(strict=False)
    if run_dir.parent != root:
        raise InvalidAgentResultError("run path escapes the results directory")
    return run_dir


def _safe_artifact_file(run_dir: Path, relative_path: Any) -> Path:
    if not isinstance(relative_path, str):
        raise InvalidAgentResultError("artifact path must be a string")
    path = Path(relative_path)
    if path.is_absolute() or len(path.parts) != 1 or path.name != relative_path:
        raise InvalidAgentResultError("artifact path must be one relative file")
    resolved = (run_dir / path).resolve(strict=False)
    if resolved.parent != run_dir:
        raise InvalidAgentResultError("artifact path escapes the run directory")
    return resolved


def _safe_strings(values: Sequence[str]) -> list[str]:
    return sorted(
        {value.strip() for value in values if isinstance(value, str) and value.strip()}
    )


def _optional_non_negative_int(value: Any) -> int | None:
    if value is None:
        return None
    converted = int(value)
    return converted if converted >= 0 else None
