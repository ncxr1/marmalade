# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live readings: the graphics card, memory in use and what the engine holds."""

import subprocess
import sys
from collections.abc import Iterator

import httpx2
import pytest

from tests.engine import ask, change, pretend

REPORT = """<?xml version="1.0" ?>
<!DOCTYPE nvidia_smi_log SYSTEM "nvsmi_device_v12.dtd">
<nvidia_smi_log><gpu>
  <product_name>Some Card</product_name>
  <fb_memory_usage>
    <total>6144 MiB</total><used>973 MiB</used><free>4852 MiB</free>
  </fb_memory_usage>
  <bar1_memory_usage><total>8192 MiB</total><used>5 MiB</used></bar1_memory_usage>
  <utilization><gpu_util>52 %</gpu_util></utilization>
  <processes>
    <process_info><pid>12</pid><type>G</type><used_memory>4 MiB</used_memory></process_info>
    <process_info><pid>34</pid><type>C</type><used_memory>956 MiB</used_memory></process_info>
    <process_info><pid>56</pid><type>C</type><used_memory>N/A</used_memory></process_info>
  </processes>
</gpu></nvidia_smi_log>
"""

# Holds 60 MiB and takes connections, as an engine does.
ENGINE = """
import socket, time
held = b"x" * (60 * 1024 * 1024)
server = socket.create_server(("127.0.0.1", 0))
print(server.getsockname()[1], flush=True)
time.sleep(60)
"""


@pytest.fixture
def engine() -> Iterator[tuple[int, int]]:
    """A stand-in engine's process and port."""
    process = subprocess.Popen([sys.executable, "-c", ENGINE], stdout=subprocess.PIPE, text=True)
    assert process.stdout is not None
    yield process.pid, int(process.stdout.readline())
    process.kill()
    process.wait()


def test_the_graphics_card_report_is_read() -> None:
    assert ask("cards", REPORT) == [
        {"name": "Some Card", "load": 52, "used": 973, "total": 6144, "free": 4852,
         "processes": {"12": 4, "34": 956}}
    ]  # fmt: skip


def test_an_engine_on_this_computer_is_measured(
    client: httpx2.Client, engine: tuple[int, int]
) -> None:
    pid, port = engine
    card = {"name": "Some Card", "load": 10, "used": 800, "total": 6144, "free": 5000}
    pretend(cards=[card | {"processes": {str(pid): 500, "1": 300}}], ram=[6000, 16000])
    change(engine_source="external", engine_url=f"http://127.0.0.1:{port}/v1")
    reading = client.get("/api/hardware").json()
    assert reading["ram"] == {"used": 10000, "free": 6000, "total": 16000}
    assert reading["cards"][0]["free"] == 5000
    assert reading["cards"][0]["engine"] == 500
    assert reading["running"] and reading["engine_ram"] >= 60 and reading["away"] is None


def test_a_model_run_online_holds_nothing_here(client: httpx2.Client) -> None:
    change(engine_source="external", engine_url="https://api.example.com/v1")
    reading = client.get("/api/hardware").json()
    assert (reading["running"], reading["engine_ram"], reading["away"]) == (
        False,
        0,
        "api.example.com",
    )
