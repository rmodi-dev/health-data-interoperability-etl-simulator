"""Dagster op-job: send a synthetic batch over the chosen wire protocol.

The trigger side of the pipeline. Host and port come from Settings so the op
follows the same configuration as every other sender; they were hardcoded, which
silently ignored MLLP_HOST and MLLP_PORT.
"""

from __future__ import annotations

from dagster import Field, job, op

from hios.config import Settings
from hios.simulator.astm_client import send_astm_batch
from hios.simulator.client import send_batch
from hios.simulator.generator import generate_astm_batch, generate_batch


@op(
    config_schema={
        "count": Field(int, default_value=10),
        "seed": Field(int, default_value=42),
        "malformed_ratio": Field(float, default_value=0.1),
        "protocol": Field(str, default_value="hl7"),
    }
)
def simulate_feed(context) -> dict[str, int]:
    protocol = context.op_config["protocol"]
    if protocol not in {"hl7", "astm"}:
        raise ValueError(f"protocol must be hl7 or astm, got {protocol!r}")
    count = context.op_config["count"]
    seed = context.op_config["seed"]
    ratio = context.op_config["malformed_ratio"]
    settings = Settings()
    if protocol == "astm":
        astm = generate_astm_batch(count=count, seed=seed, malformed_ratio=ratio)
        return send_astm_batch([m.payload for m in astm], settings.astm_host, settings.astm_port)
    batch = generate_batch(count=count, seed=seed, malformed_ratio=ratio)
    return send_batch([m.payload for m in batch], settings.mllp_host, settings.mllp_port)


@job
def simulate_feed_job():
    simulate_feed()
