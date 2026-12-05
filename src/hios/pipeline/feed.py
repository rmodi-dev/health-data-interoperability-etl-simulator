"""Dagster op-job: send a synthetic HL7 batch over MLLP (the trigger side of the pipeline)."""

from __future__ import annotations

from dagster import Field, job, op

from hios.simulator.client import send_batch
from hios.simulator.generator import generate_batch


@op(
    config_schema={
        "count": Field(int, default_value=10),
        "seed": Field(int, default_value=42),
        "malformed_ratio": Field(float, default_value=0.1),
    }
)
def simulate_feed(context) -> dict[str, int]:
    batch = generate_batch(
        count=context.op_config["count"],
        seed=context.op_config["seed"],
        malformed_ratio=context.op_config["malformed_ratio"],
    )
    return send_batch([m.payload for m in batch], "127.0.0.1", 2575)


@job(name="simulate_feed")
def simulate_feed_job():
    simulate_feed()
