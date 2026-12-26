"""JutulDarcy simulation and conversion to GeoView field data."""
import os
from pathlib import Path
import re

import numpy as np
import pandas as pd


_SAT_NAME_TO_ATTR = {"SWAT": "swat", "SOIL": "soil", "SGAS": "sgas"}


def _scatter_to_natural(arr, active_to_natural, n_natural):
    "Expand (n_steps, n_active) to the natural grid with NaN in inactive cells."
    nat = np.full((arr.shape[0], n_natural), np.nan, dtype=arr.dtype)
    nat[:, active_to_natural] = arr
    return nat


def jutul_results_to_field(jr, output):
    "Convert from JutulResults to Field data."
    grid = jr.manifest["grid"]
    n_natural = int(grid["nx"]) * int(grid["ny"]) * int(grid["nz"])

    output["pressure"] = _scatter_to_natural(jr.pressure, jr.active_to_natural, n_natural)

    sats = {}
    for out_name, attr in _SAT_NAME_TO_ATTR.items():
        arr = getattr(jr, attr)
        if arr is not None:
            sats[out_name] = _scatter_to_natural(arr, jr.active_to_natural, n_natural)
    output["saturations"] = sats

    welldata_frames = []
    for name, df in jr.wells.items():
        # Well rows cover the report steps while dates also include the start
        # date (state0), so prepend a zero-rate record to align row s with
        # dates[s].
        wf = df.drop(columns="time_days")
        record0 = pd.DataFrame([{c: 0.0 for c in wf.columns}])
        wf = pd.concat([record0, wf], ignore_index=True)
        wf.insert(0, "WELL", name)
        wf.insert(1, "DATE", pd.to_datetime(jr.dates[: len(wf)]))
        welldata_frames.append(wf)
    output["welldata"] = (
        pd.concat(welldata_frames, ignore_index=True) if welldata_frames
        else pd.DataFrame()
    )
    output["wellnames"] = list(jr.wells.keys())
    output["dates"] = jr.dates


def read_simulation(case_dir):
    from georead.jutul import load as jutul_load

    results = {}
    jutul_results_to_field(jutul_load(case_dir), results)
    return results


def simulation_progress(directory):
    """Read the latest reported step without scanning the whole Julia log."""
    try:
        with (directory / "julia.log").open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 8192))
            tail = log.read()
    except OSError:
        return ""
    steps = re.findall(rb"Solving step (\d+/\d+)", tail)
    if steps:
        return steps[-1].decode()
    # The driver buffers its log while Julia is compiling or solving the first steps.
    return "running" if (directory / "jutul_state").is_dir() or b"Simulating " in tail else ""


def simulate(path, directory):
    from geocode.field.utils.misc import execute_julia_simulate

    timeout = os.environ.get("JUTUL_TIMEOUT_S")
    try:
        case_dir = execute_julia_simulate(path, result_dir=directory, timeout_s=int(timeout) if timeout else None)
    except RuntimeError as err:
        log = (directory or Path(path).parent / "result") / "julia.log"
        if log.is_file():
            with log.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if "ERROR:" in line:
                        raise RuntimeError(f"{line.strip()[:400]} ({log})") from err
        raise
    results = read_simulation(case_dir)
    if directory and not results["welldata"].empty:
        results["welldata"].to_csv(directory / "wells.csv", index=False)
    return str(case_dir), results
