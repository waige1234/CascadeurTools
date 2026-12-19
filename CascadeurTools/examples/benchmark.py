"""Compare four read-only CLI queries with one batch on an empty editor tab."""
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from CascadeurTools import Bridge


def main():
    batch = json.loads(Path(__file__).with_name("inspect.json").read_text(encoding="utf8"))
    def measure(grouped):
        start = perf_counter()
        if grouped:
            result = Bridge.run(batch)
            if not result["ok"] or result["completed"] != len(batch["batch"]):
                raise RuntimeError("Incomplete batch")
            values = [entry["result"] for entry in result["results"]]
        else:
            values = [Bridge.run(item) for item in batch["batch"]]
        ms = round((perf_counter() - start) * 1000, 2)
        if values[0]["object_count"] or values[0]["path"]:
            raise RuntimeError("Open an empty, unsaved scene before benchmarking")
        return ms, values

    measure(True)
    individual, grouped = [], []
    for i in range(4):
        a, b = measure(i % 2 == 1), measure(i % 2 == 0)
        if a[1] != b[1]:
            raise RuntimeError("Readbacks differ, keep the scene unchanged")
        if i % 2:
            a, b = b, a
        individual.append(a[0])
        grouped.append(b[0])
    print(json.dumps(dict(individual_ms=individual, batch_ms=grouped,
                          individual_median_ms=median(individual),
                          batch_median_ms=median(grouped)),indent=2))


if __name__ == "__main__":
    main()
